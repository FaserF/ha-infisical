"""Tests for diagnostics redaction and zero secret leakage."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry

from custom_components.infisical.const import (
    AUTH_METHOD_UNIVERSAL,
    CONF_AUTH_METHOD,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_ENVIRONMENT,
    CONF_HOST,
    CONF_PROJECT_ID,
    CONF_SECRET_PATH,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_SECRET,
    DOMAIN,
)
from custom_components.infisical.diagnostics import (
    ISSUE_KEYS_TO_REDACT,
    async_get_config_entry_diagnostics,
)
from custom_components.infisical.models import InfisicalCoordinatorData


async def test_diagnostics_redacts_all_sensitive_fields(fake_hass):
    entry = ConfigEntry(
        entry_id="e1",
        domain=DOMAIN,
        title="Infisical",
        data={
            CONF_HOST: "https://infisical.example.com",
            CONF_AUTH_METHOD: AUTH_METHOD_UNIVERSAL,
            CONF_CLIENT_ID: "my-client-id-secret",
            CONF_CLIENT_SECRET: "my-client-secret-value",
            CONF_PROJECT_ID: "proj-1",
            CONF_ENVIRONMENT: "prod",
            CONF_SECRET_PATH: "/homeassistant",
        },
        options={
            CONF_WEBHOOK_ID: "wh-secret-id",
            CONF_WEBHOOK_SECRET: "wh-hmac-secret",
        },
    )

    class _DummyCoord:
        data = InfisicalCoordinatorData(connected=True, secrets_count=3)

    fake_hass.data.setdefault(DOMAIN, {})[entry.entry_id] = _DummyCoord()
    diag = await async_get_config_entry_diagnostics(fake_hass, entry)
    blob = str(diag)
    assert "my-client-id-secret" not in blob
    assert "my-client-secret-value" not in blob
    assert "wh-secret-id" not in blob
    assert "wh-hmac-secret" not in blob
    assert diag["entry"][CONF_CLIENT_SECRET] == "**REDACTED**"
    assert diag["options"][CONF_WEBHOOK_SECRET] == "**REDACTED**"
    assert "token" in ISSUE_KEYS_TO_REDACT
    assert "client_secret" in ISSUE_KEYS_TO_REDACT
