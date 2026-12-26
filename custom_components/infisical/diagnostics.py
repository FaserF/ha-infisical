"""Diagnostics support for the Infisical integration (strict redaction)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_SECRET,
    DOMAIN,
)

TO_REDACT: set[str] = {
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_SECRET,
    "token",
    "secret",
    "password",
    "value",
    "secretValue",
    "secret_value",
    "api_key",
    "private_key",
    "authorization",
    "auth_token",
    "refresh_token",
    "service_token",
    "hmac_secret",
    "signing_secret",
    "passphrase",
    "credential",
    "credentials",
    "cookie",
    "email",
    "username",
    "host",
    "ip",
}

# HA 2026.12+ repair issue diagnostics redaction list
ISSUE_KEYS_TO_REDACT: set[str] = {
    "token",
    "secret",
    "password",
    "client_id",
    "client_secret",
    "access_token",
    "webhook_id",
    "webhook_secret",
    "host",
    "ip",
    "email",
    "username",
}


def _scrub_error_text(summary: dict[str, Any], entry: ConfigEntry) -> dict[str, Any]:
    """Ensure credential values never leak inside coordinator last_error strings."""
    last_error = summary.get("last_error")
    if not isinstance(last_error, str) or not last_error:
        return summary
    sensitive = [
        str(val)
        for source in (entry.data, entry.options)
        for key in (
            CONF_ACCESS_TOKEN,
            CONF_CLIENT_ID,
            CONF_CLIENT_SECRET,
            CONF_WEBHOOK_ID,
            CONF_WEBHOOK_SECRET,
        )
        if (val := source.get(key)) and len(str(val)) >= 4
    ]
    cleaned = last_error
    for secret in sensitive:
        cleaned = cleaned.replace(secret, "**REDACTED**")
    if cleaned != last_error:
        return {**summary, "last_error": cleaned}
    return summary


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry (never secret values)."""
    coordinator = getattr(entry, "runtime_data", None) or hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    summary: dict[str, Any] = {}
    if coordinator is not None and coordinator.data is not None:
        summary = _scrub_error_text(coordinator.data.as_diagnostics_dict(), entry)

    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": async_redact_data(dict(entry.options), TO_REDACT),
        "coordinator": async_redact_data(summary, TO_REDACT),
    }
