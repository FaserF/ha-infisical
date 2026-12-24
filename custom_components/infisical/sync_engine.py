"""Sync engine for Home Assistant secrets.yaml, secret files, and config entries."""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from homeassistant.core import HomeAssistant

from .const import BACKUP_DIR_NAME, RESTART_REQUIRED_KEYS, SECRETS_FILENAME
from .exceptions import SyncError

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class SecretItem:
    """Representation of an Infisical secret entry."""

    key: str
    value: str
    path: str = "/"
    environment: str = "prod"
    version: int | None = None
    updated_at: str | None = None
    comment: str | None = None

    def metadata(self) -> dict[str, Any]:
        """Return safe metadata without the plaintext secret value."""
        return {
            "key": self.key,
            "path": self.path,
            "environment": self.environment,
            "version": self.version,
            "updated_at": self.updated_at,
            "comment": self.comment,
        }


@dataclass(slots=True)
class DriftReport:
    """Value-free diff between remote Infisical secrets and local secrets.yaml."""

    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unmanaged: list[str] = field(default_factory=list)

    @property
    def drifted_keys(self) -> list[str]:
        """All keys that differ between Infisical and local secrets.yaml."""
        return sorted(set(self.added + self.updated + self.removed))

    @property
    def has_drift(self) -> bool:
        """Return True if any managed key is out of sync."""
        return bool(self.added or self.updated or self.removed)


@dataclass(slots=True)
class SyncResult:
    """Outcome summary of a sync run (contains only key names and counts)."""

    changed: bool = False
    dry_run: bool = False
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unmanaged: list[str] = field(default_factory=list)
    restart_required_keys: list[str] = field(default_factory=list)
    safe_reload_needed: bool = False
    backup_path: str | None = None
    synced_files: list[str] = field(default_factory=list)
    synced_entries: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable summary without secret values."""
        return {
            "changed": self.changed,
            "dry_run": self.dry_run,
            "added": self.added,
            "updated": self.updated,
            "removed": self.removed,
            "unmanaged": self.unmanaged,
            "restart_required_keys": self.restart_required_keys,
            "safe_reload_needed": self.safe_reload_needed,
            "backup_created": self.backup_path is not None,
            "synced_files": self.synced_files,
            "synced_entries": self.synced_entries,
        }


def _sha256(value: str) -> str:
    """Compute SHA-256 hex digest for value-free comparison."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_scalar(value: Any) -> str:
    """Normalize a YAML value to string for comparison."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _is_restart_required_key(key: str) -> bool:
    """Return True if changing this key generally requires a Core restart."""
    lower = key.lower()
    return any(
        lower == pattern or (pattern.endswith("_") and lower.startswith(pattern))
        for pattern in RESTART_REQUIRED_KEYS
    )


def _preserve_yaml_type(new_str: str, existing_value: Any) -> Any:
    """Preserve existing YAML scalar type (int/float/bool) when format matches."""
    if isinstance(existing_value, bool):
        if new_str.lower() == "true":
            return True
        if new_str.lower() == "false":
            return False
    if isinstance(existing_value, int) and not isinstance(existing_value, bool):
        if new_str.lstrip("-").isdigit():
            try:
                return int(new_str)
            except ValueError:
                return new_str
    if isinstance(existing_value, float):
        try:
            return float(new_str)
        except ValueError:
            return new_str
    return new_str


def _load_yaml_dict(path: Path) -> dict[str, Any]:
    """Load a YAML mapping from disk safely."""
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}
    loaded = yaml.safe_load(raw)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise SyncError(f"Expected YAML mapping in {path.name}")
    return {str(k): v for k, v in loaded.items()}


def _create_backup(source: Path, backup_dir: Path, retention: int) -> str | None:
    """Copy source to a timestamped backup with 0600 permissions and prune old files."""
    if not source.is_file() or retention <= 0:
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")
    safe_name = source.name.replace(os.sep, "_")
    backup_path = backup_dir / f"{safe_name}.{ts}.bak"
    data = source.read_bytes()
    _atomic_write_bytes(backup_path, data, mode=0o600)

    prefix = f"{safe_name}."
    backups = sorted(
        (p for p in backup_dir.iterdir() if p.is_file() and p.name.startswith(prefix)),
        key=lambda p: p.name,
        reverse=True,
    )
    for old in backups[retention:]:
        old.unlink(missing_ok=True)
    return str(backup_path)


def _atomic_write_bytes(target: Path, content: bytes, *, mode: int = 0o600) -> None:
    """Write bytes atomically in the target directory with restrictive permissions."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, target)
    except OSError as err:
        Path(tmp_name).unlink(missing_ok=True)
        raise SyncError(f"Failed atomic write for {target.name}: {err}") from err


def _compute_drift_sync(
    local: dict[str, Any],
    remote: dict[str, str],
    preserve_unmanaged: bool,
) -> DriftReport:
    """Compute a DriftReport from loaded local and remote dicts."""
    report = DriftReport()
    for key, r_val in sorted(remote.items()):
        if key not in local:
            report.added.append(key)
        elif _sha256(_normalize_scalar(local[key])) != _sha256(r_val):
            report.updated.append(key)

    for key in sorted(local):
        if key not in remote:
            if preserve_unmanaged:
                report.unmanaged.append(key)
            else:
                report.removed.append(key)
    return report


def _render_secrets_yaml(data: dict[str, Any]) -> bytes:
    """Serialize secrets mapping as clean UTF-8 YAML."""
    header = "# Managed by ha-infisical (Infisical Single Source of Truth)\n"
    body = yaml.safe_dump(
        data,
        allow_unicode=True,
        sort_keys=True,
        default_flow_style=False,
        width=4096,
    )
    return (header + body).encode("utf-8")


def _validate_target_path(config_dir: Path, relative_path: str) -> Path:
    """Ensure relative_path resolves strictly inside config_dir (anti-traversal)."""
    if not relative_path or Path(relative_path).is_absolute():
        raise SyncError(f"Target path must be relative to config dir: {relative_path}")
    base = config_dir.resolve()
    resolved = (base / relative_path).resolve()
    if resolved == base or not resolved.is_relative_to(base):
        raise SyncError(f"Path traversal blocked for target: {relative_path}")
    return resolved


async def async_compute_drift(
    hass: HomeAssistant,
    remote_secrets: dict[str, str],
    *,
    preserve_unmanaged: bool = True,
) -> DriftReport:
    """Compute drift between Infisical secrets and /config/secrets.yaml."""
    secrets_path = Path(hass.config.config_dir) / SECRETS_FILENAME
    local = await hass.async_add_executor_job(_load_yaml_dict, secrets_path)
    return _compute_drift_sync(local, remote_secrets, preserve_unmanaged)


async def async_sync_secrets_yaml(
    hass: HomeAssistant,
    remote_secrets: dict[str, str],
    *,
    preserve_unmanaged: bool = True,
    backup_retention: int = 10,
    dry_run: bool = False,
) -> SyncResult:
    """Atomically sync remote Infisical secrets into /config/secrets.yaml."""
    config_dir = Path(hass.config.config_dir)
    secrets_path = config_dir / SECRETS_FILENAME
    backup_dir = config_dir / BACKUP_DIR_NAME

    def _run() -> SyncResult:
        local = _load_yaml_dict(secrets_path)
        report = _compute_drift_sync(local, remote_secrets, preserve_unmanaged)
        changed_keys = report.drifted_keys
        restart_keys = [k for k in changed_keys if _is_restart_required_key(k)]
        result = SyncResult(
            changed=report.has_drift,
            dry_run=dry_run,
            added=report.added,
            updated=report.updated,
            removed=report.removed,
            unmanaged=report.unmanaged,
            restart_required_keys=restart_keys,
            safe_reload_needed=bool(changed_keys)
            and len(restart_keys) < len(changed_keys),
        )
        if not report.has_drift or dry_run:
            return result

        merged: dict[str, Any] = {}
        if preserve_unmanaged:
            for key in report.unmanaged:
                merged[key] = local[key]
        for key, r_val in remote_secrets.items():
            if key in local:
                merged[key] = _preserve_yaml_type(r_val, local[key])
            else:
                merged[key] = r_val

        result.backup_path = _create_backup(secrets_path, backup_dir, backup_retention)
        _atomic_write_bytes(secrets_path, _render_secrets_yaml(merged), mode=0o600)
        _LOGGER.info(
            "Synced secrets.yaml: added=%d updated=%d removed=%d unmanaged=%d",
            len(result.added),
            len(result.updated),
            len(result.removed),
            len(result.unmanaged),
        )
        return result

    return await hass.async_add_executor_job(_run)


async def async_sync_secret_files(
    hass: HomeAssistant,
    file_secrets: dict[str, str],
    file_mappings: dict[str, str],
    *,
    backup_retention: int = 10,
    dry_run: bool = False,
) -> list[str]:
    """Sync mapped Infisical secrets to files strictly inside hass.config.config_dir."""
    config_dir = Path(hass.config.config_dir)
    backup_dir = config_dir / BACKUP_DIR_NAME

    def _run() -> list[str]:
        updated: list[str] = []
        for secret_key, rel_path in file_mappings.items():
            if secret_key not in file_secrets:
                continue
            target = _validate_target_path(config_dir, rel_path)
            desired = file_secrets[secret_key].encode("utf-8")
            current = target.read_bytes() if target.is_file() else None
            if current is not None and _sha256(
                current.decode("utf-8", errors="replace")
            ) == _sha256(file_secrets[secret_key]):
                continue
            if not dry_run:
                _create_backup(target, backup_dir, backup_retention)
                _atomic_write_bytes(target, desired, mode=0o600)
                _LOGGER.info("Synced secret file target: %s", rel_path)
            updated.append(rel_path)
        return updated

    return await hass.async_add_executor_job(_run)


async def async_sync_config_entries(
    hass: HomeAssistant,
    remote_secrets: dict[str, str],
    entry_mappings: list[dict[str, str]],
    *,
    dry_run: bool = False,
) -> list[str]:
    """Update mapped ConfigEntry data fields via official HA APIs only."""
    updated_entries: list[str] = []
    for mapping in entry_mappings:
        secret_key = mapping.get("secret_key", "")
        data_key = mapping.get("data_key", "")
        entry_id = mapping.get("entry_id", "")
        domain = mapping.get("domain", "")
        if not secret_key or not data_key or secret_key not in remote_secrets:
            continue

        targets = []
        if entry_id:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is not None:
                targets.append(entry)
        elif domain:
            targets.extend(hass.config_entries.async_entries(domain))

        new_val = remote_secrets[secret_key]
        for entry in targets:
            old_val = entry.data.get(data_key)
            if old_val is not None and _sha256(str(old_val)) == _sha256(new_val):
                continue
            if not dry_run:
                new_data = {**entry.data, data_key: new_val}
                hass.config_entries.async_update_entry(entry, data=new_data)
                await hass.config_entries.async_reload(entry.entry_id)
                _LOGGER.info(
                    "Updated config entry %s (%s) field '%s' from Infisical",
                    entry.entry_id,
                    entry.domain,
                    data_key,
                )
            updated_entries.append(f"{entry.domain}:{entry.entry_id}:{data_key}")
    return updated_entries


async def async_import_secrets_yaml(
    hass: HomeAssistant,
    api: Any,
    *,
    secret_path: str,
    environment: str,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Bootstrap/import keys from /config/secrets.yaml into Infisical."""
    secrets_path = Path(hass.config.config_dir) / SECRETS_FILENAME
    local = await hass.async_add_executor_job(_load_yaml_dict, secrets_path)
    remote_items = await api.async_list_secrets(secret_path, environment)
    remote_keys = {item.key: item.value for item in remote_items}

    created: list[str] = []
    updated: list[str] = []
    skipped: list[str] = []

    for key, raw_val in sorted(local.items()):
        value = _normalize_scalar(raw_val)
        if not value:
            skipped.append(key)
            continue
        if key not in remote_keys:
            if not dry_run:
                await api.async_create_secret(key, value, secret_path, environment)
            created.append(key)
        elif overwrite and _sha256(remote_keys[key]) != _sha256(value):
            if not dry_run:
                await api.async_update_secret(key, value, secret_path, environment)
            updated.append(key)
        else:
            skipped.append(key)

    return {
        "dry_run": dry_run,
        "total_local": len(local),
        "created_count": len(created),
        "updated_count": len(updated),
        "skipped_count": len(skipped),
        "created": created,
        "updated": updated,
        "skipped": skipped,
    }
