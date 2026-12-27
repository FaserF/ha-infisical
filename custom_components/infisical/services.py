"""Service actions for the Infisical Home Assistant integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError

from .const import (
    CONF_BACKUP_RETENTION,
    DEFAULT_BACKUP_RETENTION,
    DOMAIN,
    SERVICE_AUDIT_SECRETS,
    SERVICE_BULK_MAP_CONFIG_ENTRIES,
    SERVICE_DELETE_SECRET,
    SERVICE_GET_SECRET,
    SERVICE_GET_SECRETS,
    SERVICE_IMPORT_SECRETS_YAML,
    SERVICE_LIST_KEYS,
    SERVICE_PREVIEW_MIGRATION,
    SERVICE_SET_SECRET,
    SERVICE_SYNC_FAKE_SECRETS,
    SERVICE_SYNC_FILE,
    SERVICE_SYNC_NOW,
)
from .coordinator import InfisicalDataUpdateCoordinator
from .env_runner import async_sync_fake_secrets
from .services_audit import (
    async_audit_secrets,
    async_bulk_map_config_entries,
    async_preview_migration,
)
from .sync_engine import async_import_secrets_yaml, async_sync_secret_files

_LOGGER = logging.getLogger(__name__)

ATTR_KEY = "key"
ATTR_KEYS = "keys"
ATTR_DEFAULTS = "defaults"
ATTR_FORCE_REFRESH = "force_refresh"
ATTR_VALUE = "value"
ATTR_SECRET_PATH = "secret_path"
ATTR_ENVIRONMENT = "environment"
ATTR_COMMENT = "comment"
ATTR_ENTRY_ID = "entry_id"
ATTR_DRY_RUN = "dry_run"
ATTR_OVERWRITE = "overwrite"
ATTR_TARGET_PATH = "target_path"


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None
) -> InfisicalDataUpdateCoordinator:
    entries: dict[str, InfisicalDataUpdateCoordinator] = hass.data.get(DOMAIN, {})
    if not entries:
        raise ServiceValidationError("No Infisical config entries are loaded")
    if entry_id:
        coord = entries.get(entry_id)
        if coord is None:
            raise ServiceValidationError(f"Infisical entry '{entry_id}' not found")
        return coord
    return next(iter(entries.values()))


def _all_service_names() -> tuple[str, ...]:
    return (
        SERVICE_GET_SECRET,
        SERVICE_GET_SECRETS,
        SERVICE_LIST_KEYS,
        SERVICE_SET_SECRET,
        SERVICE_DELETE_SECRET,
        SERVICE_SYNC_NOW,
        SERVICE_IMPORT_SECRETS_YAML,
        SERVICE_SYNC_FILE,
        SERVICE_SYNC_FAKE_SECRETS,
        SERVICE_AUDIT_SECRETS,
        SERVICE_PREVIEW_MIGRATION,
        SERVICE_BULK_MAP_CONFIG_ENTRIES,
    )


def async_register_services(hass: HomeAssistant) -> None:
    """Register Infisical services once per Home Assistant instance."""
    if hass.services.has_service(DOMAIN, SERVICE_GET_SECRET):
        return

    async def handle_get_secret(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        key = str(call.data[ATTR_KEY])
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        force_refresh = bool(call.data.get(ATTR_FORCE_REFRESH, False))
        item = await coord.async_get_cached_secret(
            key, path, env, force_refresh=force_refresh
        )
        return {
            "key": item.key,
            "value": item.value,
            "path": item.path,
            "environment": item.environment,
            "version": item.version,
        }

    async def handle_get_secrets(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        keys = [str(k) for k in call.data[ATTR_KEYS]]
        defaults = call.data.get(ATTR_DEFAULTS)
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        force_refresh = bool(call.data.get(ATTR_FORCE_REFRESH, False))
        return await coord.async_get_cached_secrets_batch(
            keys,
            path,
            env,
            defaults=defaults if isinstance(defaults, dict) else None,
            force_refresh=force_refresh,
        )

    async def handle_sync_fake_secrets(call: ServiceCall) -> ServiceResponse:
        _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        keys = await async_sync_fake_secrets(hass)
        return {"count": len(keys), "keys": keys}

    async def handle_list_keys(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        items = await coord.api.async_list_secrets(path, env)
        return {
            "count": len(items),
            "path": path,
            "environment": env,
            "keys": [item.metadata() for item in sorted(items, key=lambda i: i.key)],
        }

    async def handle_set_secret(call: ServiceCall) -> None:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        key = str(call.data[ATTR_KEY])
        value = str(call.data[ATTR_VALUE])
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        comment = call.data.get(ATTR_COMMENT)
        item, action = await coord.api.async_upsert_secret(
            key, value, path, env, comment=str(comment) if comment is not None else None
        )
        coord.update_cached_item(item)
        _LOGGER.info("Infisical secret '%s' %s at %s (%s)", key, action, path, env)
        await coord.async_request_refresh()

    async def handle_delete_secret(call: ServiceCall) -> None:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        key = str(call.data[ATTR_KEY])
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        await coord.api.async_delete_secret(key, path, env)
        coord.remove_cached_item(key, path, env)
        _LOGGER.info("Infisical secret '%s' deleted at %s (%s)", key, path, env)
        await coord.async_request_refresh()

    async def handle_sync_now(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        dry_run = bool(call.data.get(ATTR_DRY_RUN, False))
        result = await coord.async_sync_now(dry_run=dry_run)
        return result.as_dict()

    async def handle_import_secrets_yaml(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        overwrite = bool(call.data.get(ATTR_OVERWRITE, False))
        dry_run = bool(call.data.get(ATTR_DRY_RUN, False))
        summary: dict[str, Any] = await async_import_secrets_yaml(
            hass,
            coord.api,
            secret_path=path,
            environment=env,
            overwrite=overwrite,
            dry_run=dry_run,
        )
        if not dry_run:
            await coord.async_check_drift()
        return summary

    async def handle_sync_file(call: ServiceCall) -> None:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        key = str(call.data[ATTR_KEY])
        target_path = str(call.data[ATTR_TARGET_PATH])
        path = str(call.data.get(ATTR_SECRET_PATH) or coord.files_secret_path)
        env = str(call.data.get(ATTR_ENVIRONMENT) or coord.environment)
        dry_run = bool(call.data.get(ATTR_DRY_RUN, False))
        item = await coord.api.async_get_secret(key, path, env)
        retention = int(
            coord.entry.options.get(CONF_BACKUP_RETENTION, DEFAULT_BACKUP_RETENTION)
        )
        await async_sync_secret_files(
            hass,
            {key: item.value},
            {key: target_path},
            backup_retention=retention,
            dry_run=dry_run,
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_SECRET,
        handle_get_secret,
        schema=vol.Schema(
            {
                vol.Required(ATTR_KEY): str,
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_FORCE_REFRESH, default=False): bool,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_SECRETS,
        handle_get_secrets,
        schema=vol.Schema(
            {
                vol.Required(ATTR_KEYS): [str],
                vol.Optional(ATTR_DEFAULTS): dict,
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_FORCE_REFRESH, default=False): bool,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_FAKE_SECRETS,
        handle_sync_fake_secrets,
        schema=vol.Schema({vol.Optional(ATTR_ENTRY_ID): str}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_LIST_KEYS,
        handle_list_keys,
        schema=vol.Schema(
            {
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SECRET,
        handle_set_secret,
        schema=vol.Schema(
            {
                vol.Required(ATTR_KEY): str,
                vol.Required(ATTR_VALUE): str,
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_COMMENT): str,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_SECRET,
        handle_delete_secret,
        schema=vol.Schema(
            {
                vol.Required(ATTR_KEY): str,
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_NOW,
        handle_sync_now,
        schema=vol.Schema(
            {
                vol.Optional(ATTR_DRY_RUN, default=False): bool,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_IMPORT_SECRETS_YAML,
        handle_import_secrets_yaml,
        schema=vol.Schema(
            {
                vol.Optional(ATTR_OVERWRITE, default=False): bool,
                vol.Optional(ATTR_DRY_RUN, default=False): bool,
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async def handle_audit_secrets(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        return await async_audit_secrets(hass, coord)

    async def handle_preview_migration(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        return await async_preview_migration(hass, coord)

    async def handle_bulk_map(call: ServiceCall) -> ServiceResponse:
        coord = _resolve_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
        return await async_bulk_map_config_entries(
            hass,
            coord,
            list(call.data.get("mappings") or []),
            dry_run=bool(call.data.get(ATTR_DRY_RUN, True)),
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_AUDIT_SECRETS,
        handle_audit_secrets,
        schema=vol.Schema({vol.Optional(ATTR_ENTRY_ID): str}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PREVIEW_MIGRATION,
        handle_preview_migration,
        schema=vol.Schema({vol.Optional(ATTR_ENTRY_ID): str}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_BULK_MAP_CONFIG_ENTRIES,
        handle_bulk_map,
        schema=vol.Schema(
            {
                vol.Required("mappings"): [dict],
                vol.Optional(ATTR_DRY_RUN, default=True): bool,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_FILE,
        handle_sync_file,
        schema=vol.Schema(
            {
                vol.Required(ATTR_KEY): str,
                vol.Required(ATTR_TARGET_PATH): str,
                vol.Optional(ATTR_SECRET_PATH): str,
                vol.Optional(ATTR_ENVIRONMENT): str,
                vol.Optional(ATTR_DRY_RUN, default=False): bool,
                vol.Optional(ATTR_ENTRY_ID): str,
            }
        ),
    )


def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove Infisical services when the last config entry is unloaded."""
    for name in _all_service_names():
        if hass.services.has_service(DOMAIN, name):
            hass.services.async_remove(DOMAIN, name)
