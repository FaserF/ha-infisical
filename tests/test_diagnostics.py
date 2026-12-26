"""Tests for diagnostics redaction and zero secret leakage."""

from __future__ import annotations

from unittest.mock import MagicMock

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
    entry = MagicMock()
    entry.entry_id = "e1"
    entry.domain = DOMAIN
    entry.title = "Infisical"
    entry.data = {
        CONF_HOST: "https://infisical.example.com",
        CONF_AUTH_METHOD: AUTH_METHOD_UNIVERSAL,
        CONF_CLIENT_ID: "my-client-id-secret",
        CONF_CLIENT_SECRET: "my-client-secret-value",
        CONF_PROJECT_ID: "proj-1",
        CONF_ENVIRONMENT: "prod",
        CONF_SECRET_PATH: "/homeassistant",
    }
    entry.options = {
        CONF_WEBHOOK_ID: "wh-secret-id",
        CONF_WEBHOOK_SECRET: "wh-hmac-secret",
    }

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


async def test_diagnostics_scrubs_last_error_and_prefers_runtime_data(fake_hass):
    entry = MagicMock()
    entry.entry_id = "e2"
    entry.domain = DOMAIN
    entry.title = "Infisical"
    entry.data = {
        CONF_HOST: "https://private.example.org",
        CONF_AUTH_METHOD: AUTH_METHOD_UNIVERSAL,
        CONF_CLIENT_ID: "cid-super-secret",
        CONF_CLIENT_SECRET: "csec-super-secret",
        CONF_PROJECT_ID: "proj-2",
        CONF_ENVIRONMENT: "prod",
        CONF_SECRET_PATH: "/",
    }
    entry.options = {CONF_WEBHOOK_SECRET: "wh-super-hmac"}

    class _DummyCoord:
        data = InfisicalCoordinatorData(
            connected=False,
            last_error="Failed auth with csec-super-secret and wh-super-hmac",
        )

    entry.runtime_data = _DummyCoord()
    diag = await async_get_config_entry_diagnostics(fake_hass, entry)
    blob = str(diag)
    assert "private.example.org" not in blob
    assert "csec-super-secret" not in blob
    assert "wh-super-hmac" not in blob
    assert "**REDACTED**" in diag["coordinator"]["last_error"]


def test_translations_parity_and_data_descriptions():
    import json
    from pathlib import Path

    base = Path("custom_components/infisical")
    strings = json.loads((base / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((base / "translations/en.json").read_text(encoding="utf-8"))
    de = json.loads((base / "translations/de.json").read_text(encoding="utf-8"))

    assert strings == en

    def _keys(obj, prefix=""):
        out = set()
        for k, v in obj.items():
            np = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                out |= _keys(v, np)
            else:
                out.add(np)
        return out

    assert _keys(en) == _keys(de)

    for section in ("config", "options"):
        for step_name, step in en[section]["step"].items():
            data_keys = set(step.get("data", {}))
            desc_keys = set(step.get("data_description", {}))
            assert data_keys == desc_keys, f"{section}.{step_name} mismatch"
            de_step = de[section]["step"][step_name]
            assert set(de_step.get("data_description", {})) == data_keys
