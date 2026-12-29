# mypy: ignore-errors
"""Tests for Infisical config flow, reauth flow, and options flow."""

from __future__ import annotations

import contextlib
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.infisical.config_flow import (
    InfisicalConfigFlow,
    InfisicalOptionsFlow,
)
from custom_components.infisical.const import (
    AUTH_METHOD_TOKEN,
    AUTH_METHOD_UNIVERSAL,
    CONF_ACCESS_TOKEN,
    CONF_AUTH_METHOD,
    CONF_AUTO_RELOAD_YAML,
    CONF_AUTO_RESTART_CORE,
    CONF_AUTO_SYNC,
    CONF_BACKUP_RETENTION,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_ENVIRONMENT,
    CONF_FILE_MAPPINGS,
    CONF_FILES_SECRET_PATH,
    CONF_HOST,
    CONF_PRESERVE_UNMANAGED,
    CONF_PROJECT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SECRET_PATH,
    CONF_SYNC_SECRETS_YAML,
    CONF_WEBHOOK_ENABLED,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_MAPPINGS,
    CONF_WEBHOOK_SECRET,
    DOMAIN,
)
from custom_components.infisical.exceptions import CannotConnect, InvalidAuth


def _base_user_input(**overrides):
    data = {
        CONF_HOST: "https://infisical.example.com/",
        CONF_AUTH_METHOD: AUTH_METHOD_UNIVERSAL,
        CONF_CLIENT_ID: "cid",
        CONF_CLIENT_SECRET: "csec",
        CONF_ACCESS_TOKEN: "",
        CONF_PROJECT_ID: "proj-1",
        CONF_ENVIRONMENT: "prod",
        CONF_SECRET_PATH: "homeassistant/",
    }
    data.update(overrides)
    return data


async def test_config_flow_user_success(fake_hass):
    flow = InfisicalConfigFlow()
    flow.hass = fake_hass
    flow.context = {}
    form = await flow.async_step_user(None)
    assert form["type"] == "form"

    with patch(
        "custom_components.infisical.config_flow._validate_connection",
        new=AsyncMock(),
    ):
        res = await flow.async_step_user(_base_user_input())
    assert res["type"] == "create_entry"
    assert res["data"][CONF_HOST] == "https://infisical.example.com"
    assert res["data"][CONF_SECRET_PATH] == "/homeassistant"


async def test_config_flow_errors_and_token_mode(fake_hass):
    flow = InfisicalConfigFlow()
    flow.hass = fake_hass
    flow.context = {}

    res = await flow.async_step_user(_base_user_input(client_secret=""))
    assert res["errors"]["base"] == "missing_credentials"

    res = await flow.async_step_user(
        _base_user_input(auth_method=AUTH_METHOD_TOKEN, access_token="")
    )
    assert res["errors"]["base"] == "missing_credentials"

    with patch(
        "custom_components.infisical.config_flow._validate_connection",
        side_effect=CannotConnect("offline"),
    ):
        res = await flow.async_step_user(_base_user_input())
    assert res["errors"]["base"] == "cannot_connect"

    with patch(
        "custom_components.infisical.config_flow._validate_connection",
        side_effect=InvalidAuth("bad creds"),
    ):
        res = await flow.async_step_user(_base_user_input())
    assert res["errors"]["base"] == "invalid_auth"


def _make_entry(**kwargs):
    entry = MagicMock()
    entry.entry_id = kwargs.get("entry_id", "e1")
    entry.domain = kwargs.get("domain", DOMAIN)
    entry.title = kwargs.get("title", "Infisical")
    entry.data = dict(kwargs.get("data", {}))
    entry.options = dict(kwargs.get("options", {}))
    return entry


async def test_reauth_flow(fake_hass):
    entry = _make_entry(
        entry_id="e1",
        domain=DOMAIN,
        title="Infisical",
        data=_base_user_input(),
    )
    flow = InfisicalConfigFlow()
    flow.hass = fake_hass
    flow.context = {"source": "reauth", "entry_id": entry.entry_id}
    flow._get_reauth_entry = lambda: entry  # type: ignore[method-assign]
    flow.async_update_reload_and_abort = lambda e, data=None, **kw: (  # type: ignore[method-assign]
        fake_hass.config_entries.async_update_entry(e, data=data)
        or {"type": "abort", "reason": "reauth_successful", "data": data}
    )
    entry.unique_id = None
    entry.subentries = {}
    fake_hass.config_entries.add(entry)

    form = await flow.async_step_reauth(entry.data)
    assert form["step_id"] == "reauth_confirm"

    with patch(
        "custom_components.infisical.config_flow._validate_connection",
        new=AsyncMock(),
    ):
        res = await flow.async_step_reauth_confirm(
            {
                CONF_AUTH_METHOD: AUTH_METHOD_UNIVERSAL,
                CONF_CLIENT_ID: "new-cid",
                CONF_CLIENT_SECRET: "new-csec",
                CONF_ACCESS_TOKEN: "",
            }
        )
    assert res["type"] == "abort"
    assert res["reason"] == "reauth_successful"
    assert entry.data[CONF_CLIENT_ID] == "new-cid"


async def test_options_flow_validation_and_webhook_id_generation(fake_hass):
    entry = _make_entry(entry_id="e1", domain=DOMAIN, data=_base_user_input())
    fake_hass.config_entries.add(entry)
    opt = InfisicalOptionsFlow()
    opt.hass = fake_hass
    opt.handler = entry.entry_id  # type: ignore[attr-defined]
    opt._config_entry = entry  # type: ignore[attr-defined]
    with contextlib.suppress(AttributeError):
        opt.config_entry = entry

    form = await opt.async_step_init(None)
    assert form["type"] == "form"

    bad = await opt.async_step_init(
        {
            CONF_SCAN_INTERVAL: 300,
            CONF_AUTO_SYNC: True,
            CONF_SYNC_SECRETS_YAML: True,
            CONF_PRESERVE_UNMANAGED: True,
            CONF_FILES_SECRET_PATH: "/files",
            CONF_FILE_MAPPINGS: "not-json",
            CONF_CONFIG_ENTRY_MAPPINGS: "{}",
            CONF_AUTO_RELOAD_YAML: True,
            CONF_AUTO_RESTART_CORE: False,
            CONF_WEBHOOK_ENABLED: False,
            CONF_WEBHOOK_ID: "",
            CONF_WEBHOOK_SECRET: "",
            CONF_BACKUP_RETENTION: 10,
        }
    )
    assert bad["errors"][CONF_FILE_MAPPINGS] == "invalid_json"
    assert bad["errors"][CONF_CONFIG_ENTRY_MAPPINGS] == "invalid_json"

    ok = await opt.async_step_init(
        {
            CONF_SCAN_INTERVAL: 120,
            CONF_AUTO_SYNC: True,
            CONF_SYNC_SECRETS_YAML: True,
            CONF_PRESERVE_UNMANAGED: True,
            CONF_FILES_SECRET_PATH: "homeassistant/files",
            CONF_FILE_MAPPINGS: '{"SA": "sa.json"}',
            CONF_CONFIG_ENTRY_MAPPINGS: "[]",
            CONF_AUTO_RELOAD_YAML: True,
            CONF_AUTO_RESTART_CORE: False,
            CONF_WEBHOOK_ENABLED: True,
            CONF_WEBHOOK_ID: "",
            CONF_WEBHOOK_SECRET: "hmac-sec",
            CONF_BACKUP_RETENTION: 5,
        }
    )
    assert ok["type"] == "create_entry"
    assert ok["data"][CONF_FILES_SECRET_PATH] == "/homeassistant/files"
    assert ok["data"][CONF_WEBHOOK_ID]  # auto-generated


async def test_reconfigure_flow_preserves_blank_secret(fake_hass):
    entry = _make_entry(
        entry_id="e1",
        domain=DOMAIN,
        title="Infisical",
        data=_base_user_input(client_secret="keep-me"),
    )
    entry.unique_id = (
        "https://infisical.example.com|proj-1|prod|/homeassistant"
    )
    fake_hass.config_entries.add(entry)
    flow = InfisicalConfigFlow()
    flow.hass = fake_hass
    flow.context = {"source": "reconfigure", "entry_id": entry.entry_id}
    flow._reconfigure_entry = entry  # type: ignore[attr-defined]

    form = await flow.async_step_reconfigure(None)
    assert form["type"] == "form"
    assert form["step_id"] == "reconfigure"

    captured: list[dict] = []

    async def _fake_validate(_hass, data):
        captured.append(dict(data))

    with (
        patch(
            "custom_components.infisical.config_flow._validate_connection",
            side_effect=_fake_validate,
        ),
        patch("homeassistant.config_entries.report_usage"),
    ):
        res = await flow.async_step_reconfigure(
            _base_user_input(
                host="https://infisical-new.example.com/",
                client_secret="",
                secret_path="ha/",
            )
        )
    assert res["type"] == "abort"
    assert res["reason"] == "reconfigure_successful"
    assert captured[0][CONF_CLIENT_SECRET] == "keep-me"
    assert entry.data[CONF_HOST] == "https://infisical-new.example.com"
    assert entry.data[CONF_SECRET_PATH] == "/ha"


async def test_options_flow_webhook_mappings_validation(fake_hass):
    entry = _make_entry(entry_id="e1", domain=DOMAIN, data=_base_user_input())
    fake_hass.config_entries.add(entry)
    opt = InfisicalOptionsFlow()
    opt.hass = fake_hass
    opt._config_entry = entry  # type: ignore[attr-defined]
    base_opts = {
        CONF_SCAN_INTERVAL: 300,
        CONF_AUTO_SYNC: True,
        CONF_SYNC_SECRETS_YAML: True,
        CONF_PRESERVE_UNMANAGED: True,
        CONF_FILES_SECRET_PATH: "/files",
        CONF_FILE_MAPPINGS: "{}",
        CONF_CONFIG_ENTRY_MAPPINGS: "[]",
        CONF_AUTO_RELOAD_YAML: True,
        CONF_AUTO_RESTART_CORE: False,
        CONF_WEBHOOK_ENABLED: False,
        CONF_WEBHOOK_ID: "",
        CONF_WEBHOOK_SECRET: "",
        CONF_BACKUP_RETENTION: 10,
    }
    with patch.object(
        type(opt), "config_entry", new_callable=lambda: property(lambda _self: entry)
    ):
        bad = await opt.async_step_init({**base_opts, CONF_WEBHOOK_MAPPINGS: "[]"})
        assert bad["errors"][CONF_WEBHOOK_MAPPINGS] == "invalid_json"

        ok = await opt.async_step_init(
            {**base_opts, CONF_WEBHOOK_MAPPINGS: '{"voip": "WH_VOIP"}'}
        )
    assert ok["type"] == "create_entry"
    assert ok["data"][CONF_WEBHOOK_MAPPINGS] == '{"voip": "WH_VOIP"}'
