"""Secret memory cache and repair issue helpers for Infisical coordinator."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import (
    DOMAIN,
    ISSUE_DRIFT_DETECTED,
    ISSUE_RESTART_REQUIRED,
    ISSUE_SYNC_ERROR,
)
from .exceptions import CannotConnect, InfisicalError
from .sync_engine import SecretItem

if TYPE_CHECKING:
    from .api import InfisicalApiClient

_LOGGER = logging.getLogger(__name__)


def manage_repair_issues(
    hass: HomeAssistant,
    entry_id: str,
    *,
    auto_sync_enabled: bool,
    drifted_keys: list[str],
    restart_keys: list[str],
    sync_error: str | None,
) -> None:
    """Create or clear Infisical Home Assistant repair issues."""
    restart_id = f"{ISSUE_RESTART_REQUIRED}_{entry_id}"
    if restart_keys:
        ir.async_create_issue(
            hass,
            DOMAIN,
            restart_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_RESTART_REQUIRED,
            translation_placeholders={"keys": ", ".join(sorted(restart_keys))},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, restart_id)

    drift_id = f"{ISSUE_DRIFT_DETECTED}_{entry_id}"
    if drifted_keys and not auto_sync_enabled:
        ir.async_create_issue(
            hass,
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
        ir.async_delete_issue(hass, DOMAIN, drift_id)

    error_id = f"{ISSUE_SYNC_ERROR}_{entry_id}"
    if sync_error:
        ir.async_create_issue(
            hass,
            DOMAIN,
            error_id,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=ISSUE_SYNC_ERROR,
            translation_placeholders={"error": sync_error},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, error_id)


async def fetch_cached_secret(
    cache: dict[tuple[str, str], dict[str, SecretItem]],
    api: InfisicalApiClient,
    key: str,
    path: str,
    environment: str,
    *,
    force_refresh: bool = False,
) -> SecretItem:
    """Return secret from O(1) memory cache, falling back to live API or stale cache."""
    bucket = cache.get((path, environment))
    if not force_refresh and bucket and key in bucket:
        return bucket[key]
    try:
        item = await api.async_get_secret(key, path, environment)
        cache.setdefault((item.path, item.environment), {})[item.key] = item
        return item
    except (CannotConnect, InfisicalError) as err:
        if bucket and key in bucket:
            _LOGGER.debug(
                "Using stale cached secret for key '%s' at %s (%s): %s",
                key,
                path,
                environment,
                err,
            )
            return bucket[key]
        raise


async def fetch_cached_secrets_batch(
    cache: dict[tuple[str, str], dict[str, SecretItem]],
    api: InfisicalApiClient,
    keys: list[str],
    path: str,
    environment: str,
    *,
    defaults: dict[str, str] | None = None,
    force_refresh: bool = False,
) -> dict[str, object]:
    """Batch-resolve multiple secrets from memory cache with zero Recorder persistence."""
    if force_refresh or (path, environment) not in cache:
        try:
            items = await api.async_list_secrets(path, environment)
            cache[(path, environment)] = {i.key: i for i in items if i.key}
        except (CannotConnect, InfisicalError) as err:
            _LOGGER.debug(
                "Failed refreshing secret batch at %s (%s); using cached values: %s",
                path,
                environment,
                err,
            )
    bucket = cache.get((path, environment), {})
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
