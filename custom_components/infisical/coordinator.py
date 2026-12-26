"""DataUpdateCoordinator for the Infisical Home Assistant integration."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import update_coordinator as _uc
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import InfisicalApiClient
from .const import (
    CONF_AUTO_RELOAD_YAML,
    CONF_AUTO_RESTART_CORE,
    CONF_AUTO_SYNC,
    CONF_BACKUP_RETENTION,
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_ENVIRONMENT,
    CONF_FILE_MAPPINGS,
    CONF_FILES_SECRET_PATH,
    CONF_PRESERVE_UNMANAGED,
    CONF_SCAN_INTERVAL,
    CONF_SECRET_PATH,
    CONF_SYNC_SECRETS_YAML,
    DEFAULT_BACKUP_RETENTION,
    DEFAULT_ENVIRONMENT,
    DEFAULT_FILES_SECRET_PATH,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SECRET_PATH,
    DOMAIN,
    EVENT_DRIFT_DETECTED,
    EVENT_SECRETS_SYNCED,
    ISSUE_DRIFT_DETECTED,
    ISSUE_RESTART_REQUIRED,
    ISSUE_SYNC_ERROR,
    SAFE_RELOAD_SERVICES,
    STATUS_DRIFT,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_RESTART_REQUIRED,
)
from .env_runner import async_write_runtime_secrets
from .exceptions import (
    CannotConnect,
    InfisicalError,
    InvalidAuth,
    SecretNotFoundError,
    SyncError,
)
from .models import InfisicalCoordinatorData, parse_entry_mappings, parse_file_mappings
from .sync_engine import (
    DriftReport,
    SecretItem,
    SyncResult,
    async_compute_drift,
    async_sync_config_entries,
    async_sync_secret_files,
    async_sync_secrets_yaml,
)

__all__ = [
    "InfisicalCoordinatorData",
    "InfisicalDataUpdateCoordinator",
    "parse_entry_mappings",
    "parse_file_mappings",
]

_LOGGER = logging.getLogger(__name__)
_UPDATE_FAILED_UNREACHABLE: type[UpdateFailed] = getattr(
    _uc, "UpdateFailedUnreachable", UpdateFailed
)


class InfisicalDataUpdateCoordinator(DataUpdateCoordinator[InfisicalCoordinatorData]):
    """Coordinates polling, drift detection, syncing, reloads, and repair issues."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: InfisicalApiClient,
    ) -> None:
        """Initialize the coordinator."""
        self.entry = entry
        self.api = api
        self.webhook_events_count = 0
        self.webhook_active = False
        self._auto_sync_override: bool | None = None
        self._restart_required_keys: set[str] = set()
        self._last_sync: datetime | None = None
        self._secret_cache: dict[tuple[str, str], dict[str, SecretItem]] = {}

        interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=max(interval, 30)),
            config_entry=entry,
        )

    @property
    def environment(self) -> str:
        """Configured Infisical environment slug."""
        return str(self.entry.data.get(CONF_ENVIRONMENT, DEFAULT_ENVIRONMENT))

    @property
    def secret_path(self) -> str:
        """Configured Infisical secret folder path."""
        return str(self.entry.data.get(CONF_SECRET_PATH, DEFAULT_SECRET_PATH))

    @property
    def files_secret_path(self) -> str:
        """Configured Infisical folder path for secret files."""
        return str(
            self.entry.options.get(CONF_FILES_SECRET_PATH, DEFAULT_FILES_SECRET_PATH)
        )

    @property
    def auto_sync_enabled(self) -> bool:
        """Return whether automatic syncing is currently enabled."""
        if self._auto_sync_override is not None:
            return self._auto_sync_override
        return bool(self.entry.options.get(CONF_AUTO_SYNC, True))

    def set_auto_sync(self, enabled: bool) -> None:
        """Update cached auto-sync state immediately."""
        self._auto_sync_override = enabled

    def record_webhook_event(self) -> None:
        """Increment received webhook trigger counter."""
        self.webhook_events_count += 1

    def _safe_file_mappings(self) -> dict[str, str]:
        try:
            return parse_file_mappings(self.entry.options.get(CONF_FILE_MAPPINGS, ""))
        except (ValueError, json.JSONDecodeError) as err:
            _LOGGER.warning("Invalid file_mappings option: %s", err)
            return {}

    def _safe_entry_mappings(self) -> list[dict[str, str]]:
        try:
            return parse_entry_mappings(
                self.entry.options.get(CONF_CONFIG_ENTRY_MAPPINGS, "")
            )
        except (ValueError, json.JSONDecodeError) as err:
            _LOGGER.warning("Invalid config_entry_mappings option: %s", err)
            return []

    def _build_snapshot(
        self,
        *,
        remote_count: int,
        folders_count: int,
        drift: DriftReport,
        sync_error: str | None = None,
    ) -> InfisicalCoordinatorData:
        """Build a metadata-only coordinator snapshot and reconcile repair issues."""
        status = (
            STATUS_ERROR
            if sync_error
            else (
                STATUS_RESTART_REQUIRED
                if self._restart_required_keys
                else (STATUS_DRIFT if drift.has_drift else STATUS_OK)
            )
        )
        self._manage_repair_issues(
            drifted_keys=drift.drifted_keys,
            restart_keys=sorted(self._restart_required_keys),
            sync_error=sync_error,
        )
        return InfisicalCoordinatorData(
            connected=True,
            secrets_count=remote_count,
            synced_keys_count=max(
                0, remote_count - len(drift.added) - len(drift.updated)
            ),
            drifted_keys=drift.drifted_keys,
            unmanaged_keys=drift.unmanaged,
            managed_files_count=len(self._safe_file_mappings()),
            managed_entries_count=len(self._safe_entry_mappings()),
            folders_count=folders_count,
            last_sync=self._last_sync,
            last_sync_status=status,
            restart_required=bool(self._restart_required_keys),
            restart_required_keys=sorted(self._restart_required_keys),
            api_latency_ms=self.api.last_latency_ms,
            webhook_events_count=self.webhook_events_count,
            webhook_active=self.webhook_active,
            auto_sync_enabled=self.auto_sync_enabled,
            last_error=sync_error,
        )

    async def _fetch_remote_state(self) -> tuple[dict[str, str], int]:
        """Fetch secrets and child folder count from Infisical, refreshing memory cache."""
        items = await self.api.async_list_secrets(self.secret_path, self.environment)
        cache_bucket = {item.key: item for item in items if item.key}
        self._secret_cache[(self.secret_path, self.environment)] = cache_bucket
        remote = {key: item.value for key, item in cache_bucket.items()}
        try:
            folders = await self.api.async_list_folders(
                self.secret_path, self.environment
            )
            folders_count = len(folders)
        except (SecretNotFoundError, InfisicalError) as err:
            _LOGGER.debug("Could not list folders under %s: %s", self.secret_path, err)
            folders_count = 0
        return remote, folders_count

    def update_cached_item(self, item: SecretItem) -> None:
        """Update one entry inside the in-memory secret cache."""
        bucket = self._secret_cache.setdefault((item.path, item.environment), {})
        bucket[item.key] = item

    def remove_cached_item(self, key: str, path: str, environment: str) -> None:
        """Evict one entry from the in-memory secret cache."""
        bucket = self._secret_cache.get((path, environment))
        if bucket:
            bucket.pop(key, None)

    async def async_get_cached_secret(
        self,
        key: str,
        path: str | None = None,
        environment: str | None = None,
        *,
        force_refresh: bool = False,
    ) -> SecretItem:
        """Return secret from O(1) memory cache, falling back to live API or stale cache."""
        t_path = path or self.secret_path
        t_env = environment or self.environment
        bucket = self._secret_cache.get((t_path, t_env))
        if not force_refresh and bucket and key in bucket:
            return bucket[key]
        try:
            item = await self.api.async_get_secret(key, t_path, t_env)
            self.update_cached_item(item)
            return item
        except (CannotConnect, InfisicalError):
            if bucket and key in bucket:
                return bucket[key]
            raise

    async def async_get_cached_secrets_batch(
        self,
        keys: list[str],
        path: str | None = None,
        environment: str | None = None,
        *,
        defaults: dict[str, str] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, object]:
        """Batch-resolve multiple secrets from memory cache with zero Recorder persistence."""
        t_path = path or self.secret_path
        t_env = environment or self.environment
        if force_refresh or (t_path, t_env) not in self._secret_cache:
            try:
                items = await self.api.async_list_secrets(t_path, t_env)
                self._secret_cache[(t_path, t_env)] = {i.key: i for i in items if i.key}
            except (CannotConnect, InfisicalError):
                pass
        bucket = self._secret_cache.get((t_path, t_env), {})
        default_map = defaults or {}
        values: dict[str, str] = {}
        missing: list[str] = []
        for k in keys:
            if k in bucket:
                values[k] = bucket[k].value
            elif k in default_map:
                values[k] = str(default_map[k])
            else:
                missing.append(k)
        return {"values": values, "missing": missing}

    async def _fetch_file_secrets(
        self, file_mappings: dict[str, str]
    ) -> dict[str, str]:
        if not file_mappings:
            return {}
        try:
            items = await self.api.async_list_secrets(
                self.files_secret_path, self.environment
            )
        except SecretNotFoundError:
            return {}
        return {item.key: item.value for item in items if item.key}

    async def async_reload_safe_yaml(self) -> list[str]:
        """Trigger safe Home Assistant YAML domain reloads when available."""
        reloaded: list[str] = []
        for domain, service in SAFE_RELOAD_SERVICES:
            if self.hass.services.has_service(domain, service):
                try:
                    await self.hass.services.async_call(domain, service, blocking=True)
                    reloaded.append(f"{domain}.{service}")
                except Exception as err:
                    _LOGGER.warning("Failed reload %s.%s: %s", domain, service, err)
        return reloaded

    def _manage_repair_issues(
        self,
        *,
        drifted_keys: list[str],
        restart_keys: list[str],
        sync_error: str | None,
    ) -> None:
        restart_id = f"{ISSUE_RESTART_REQUIRED}_{self.entry.entry_id}"
        if restart_keys:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                restart_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_RESTART_REQUIRED,
                translation_placeholders={"keys": ", ".join(sorted(restart_keys))},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, restart_id)

        drift_id = f"{ISSUE_DRIFT_DETECTED}_{self.entry.entry_id}"
        if drifted_keys and not self.auto_sync_enabled:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                drift_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_DRIFT_DETECTED,
                translation_placeholders={
                    "count": str(len(drifted_keys)),
                    "keys": ", ".join(drifted_keys[:20]),
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, drift_id)

        error_id = f"{ISSUE_SYNC_ERROR}_{self.entry.entry_id}"
        if sync_error:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                error_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE_SYNC_ERROR,
                translation_placeholders={"error": sync_error},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, error_id)

    async def _run_sync(
        self, remote: dict[str, str], *, dry_run: bool = False
    ) -> SyncResult:
        preserve_unmanaged = bool(self.entry.options.get(CONF_PRESERVE_UNMANAGED, True))
        sync_yaml = bool(self.entry.options.get(CONF_SYNC_SECRETS_YAML, True))
        retention = int(
            self.entry.options.get(CONF_BACKUP_RETENTION, DEFAULT_BACKUP_RETENTION)
        )
        file_mappings = self._safe_file_mappings()
        entry_mappings = self._safe_entry_mappings()

        result = SyncResult(dry_run=dry_run)
        if sync_yaml:
            result = await async_sync_secrets_yaml(
                self.hass,
                remote,
                preserve_unmanaged=preserve_unmanaged,
                backup_retention=retention,
                dry_run=dry_run,
            )

        if file_mappings:
            file_secrets = await self._fetch_file_secrets(file_mappings)
            result.synced_files = await async_sync_secret_files(
                self.hass,
                file_secrets,
                file_mappings,
                backup_retention=retention,
                dry_run=dry_run,
            )

        if entry_mappings:
            result.synced_entries = await async_sync_config_entries(
                self.hass, remote, entry_mappings, dry_run=dry_run
            )

        if result.synced_files or result.synced_entries:
            result.changed = True

        if not dry_run:
            await async_write_runtime_secrets(self.hass, remote)

        if not dry_run and result.changed:
            if result.restart_required_keys:
                self._restart_required_keys.update(result.restart_required_keys)
            if result.safe_reload_needed and self.entry.options.get(
                CONF_AUTO_RELOAD_YAML, True
            ):
                await self.async_reload_safe_yaml()
            self.hass.bus.async_fire(
                EVENT_SECRETS_SYNCED,
                {"entry_id": self.entry.entry_id, **result.as_dict()},
            )
            if (
                result.restart_required_keys
                and self.entry.options.get(CONF_AUTO_RESTART_CORE, False)
                and self.hass.services.has_service("homeassistant", "restart")
            ):
                _LOGGER.warning(
                    "Auto-restart enabled; restarting Core for keys: %s",
                    ", ".join(result.restart_required_keys),
                )
                await self.hass.services.async_call("homeassistant", "restart")

        return result

    async def async_sync_now(self, *, dry_run: bool = False) -> SyncResult:
        """Perform an immediate sync against Infisical and refresh state."""
        remote, folders_count = await self._fetch_remote_state()
        result = await self._run_sync(remote, dry_run=dry_run)
        if not dry_run:
            self._last_sync = datetime.now(UTC)
        preserve_unmanaged = bool(self.entry.options.get(CONF_PRESERVE_UNMANAGED, True))
        drift = await async_compute_drift(
            self.hass, remote, preserve_unmanaged=preserve_unmanaged
        )
        self.async_set_updated_data(
            self._build_snapshot(
                remote_count=len(remote), folders_count=folders_count, drift=drift
            )
        )
        return result

    async def async_check_drift(self) -> list[str]:
        """Refresh drift detection without modifying local files."""
        remote, folders_count = await self._fetch_remote_state()
        preserve_unmanaged = bool(self.entry.options.get(CONF_PRESERVE_UNMANAGED, True))
        drift = await async_compute_drift(
            self.hass, remote, preserve_unmanaged=preserve_unmanaged
        )
        if drift.has_drift:
            self.hass.bus.async_fire(
                EVENT_DRIFT_DETECTED,
                {
                    "entry_id": self.entry.entry_id,
                    "drifted_keys": drift.drifted_keys,
                    "count": len(drift.drifted_keys),
                },
            )
        self.async_set_updated_data(
            self._build_snapshot(
                remote_count=len(remote), folders_count=folders_count, drift=drift
            )
        )
        return drift.drifted_keys

    async def _async_update_data(self) -> InfisicalCoordinatorData:
        """Fetch state from Infisical, check drift, and sync when enabled."""
        try:
            remote, folders_count = await self._fetch_remote_state()
        except InvalidAuth as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CannotConnect as err:
            raise _UPDATE_FAILED_UNREACHABLE(str(err)) from err
        except InfisicalError as err:
            raise UpdateFailed(str(err)) from err

        sync_error: str | None = None
        preserve_unmanaged = bool(self.entry.options.get(CONF_PRESERVE_UNMANAGED, True))
        try:
            if self.auto_sync_enabled:
                await self._run_sync(remote, dry_run=False)
                self._last_sync = datetime.now(UTC)
            drift = await async_compute_drift(
                self.hass, remote, preserve_unmanaged=preserve_unmanaged
            )
            if drift.has_drift and not self.auto_sync_enabled:
                self.hass.bus.async_fire(
                    EVENT_DRIFT_DETECTED,
                    {
                        "entry_id": self.entry.entry_id,
                        "drifted_keys": drift.drifted_keys,
                        "count": len(drift.drifted_keys),
                    },
                )
        except (SyncError, InfisicalError) as err:
            sync_error = str(err)
            _LOGGER.warning("Infisical sync error: %s", sync_error)
            drift = await async_compute_drift(
                self.hass, remote, preserve_unmanaged=preserve_unmanaged
            )

        return self._build_snapshot(
            remote_count=len(remote),
            folders_count=folders_count,
            drift=drift,
            sync_error=sync_error,
        )
