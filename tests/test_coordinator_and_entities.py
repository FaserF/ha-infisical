"""Tests for coordinator, repair issues, platforms, and zero plaintext leakage."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from homeassistant import config_entries as ha_ce
from homeassistant.exceptions import ConfigEntryAuthFailed
from infisical_sdk import APIError
from requests.exceptions import ConnectionError as RequestsConnectionError

from custom_components.infisical.api import InfisicalApiClient
from custom_components.infisical.binary_sensor import (
    BINARY_SENSORS,
    InfisicalBinarySensorEntity,
)
from custom_components.infisical.button import BUTTONS, InfisicalButtonEntity
from custom_components.infisical.const import (
    AUTH_METHOD_TOKEN,
    CONF_AUTH_METHOD,
    CONF_AUTO_RELOAD_YAML,
    CONF_AUTO_SYNC,
    CONF_ENVIRONMENT,
    CONF_HOST,
    CONF_PROJECT_ID,
    CONF_SECRET_PATH,
    DOMAIN,
    ISSUE_DRIFT_DETECTED,
    ISSUE_RESTART_REQUIRED,
    STATUS_DRIFT,
    STATUS_OK,
    STATUS_RESTART_REQUIRED,
)
from custom_components.infisical.coordinator import (
    _UPDATE_FAILED_UNREACHABLE,
    InfisicalDataUpdateCoordinator,
)
from custom_components.infisical.sensor import SENSORS, InfisicalSensorEntity
from custom_components.infisical.switch import InfisicalAutoSyncSwitch


def _make_entry(**options):
    entry = MagicMock()
    entry.entry_id = "entry_test"
    entry.domain = DOMAIN
    entry.title = "Infisical (prod:/homeassistant)"
    entry.data = {
        CONF_HOST: "https://infisical.example.com",
        CONF_AUTH_METHOD: AUTH_METHOD_TOKEN,
        CONF_PROJECT_ID: "proj-1",
        CONF_ENVIRONMENT: "prod",
        CONF_SECRET_PATH: "/homeassistant",
    }
    entry.options = dict(options)
    entry.state = ha_ce.ConfigEntryState.SETUP_IN_PROGRESS
    return entry


async def test_coordinator_sync_entities_and_no_secret_leakage(fake_hass, fake_sdk):
    secret_val = "ULTRA_SENSITIVE_PLAINTEXT_98765"
    entry = _make_entry(**{CONF_AUTO_SYNC: True, CONF_AUTO_RELOAD_YAML: True})
    fake_hass.config_entries.add(entry)
    fake_hass.services.async_register("script", "reload", _noop_async)

    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_TOKEN,
        access_token="tok",
        client_factory=lambda **kw: fake_sdk,
    )
    await api.async_create_secret("MY_TOKEN", secret_val, "/homeassistant", "prod")
    await api.async_ensure_folder("/homeassistant/files", "prod")

    coord = InfisicalDataUpdateCoordinator(fake_hass, entry, api)
    await coord.async_config_entry_first_refresh()

    assert coord.data.connected is True
    assert coord.data.secrets_count == 1
    assert coord.data.synced_keys_count == 1
    assert coord.data.drifted_keys == []
    assert coord.data.folders_count == 1
    assert coord.data.last_sync_status == STATUS_OK
    assert any(c[:2] == ("script", "reload") for c in fake_hass.services.calls)

    # Verify zero secret leakage across ALL sensors & binary sensors
    for desc in SENSORS:
        ent = InfisicalSensorEntity(coord, entry, desc)
        assert secret_val not in str(ent.native_value)
        assert secret_val not in str(ent.extra_state_attributes)
    for desc in BINARY_SENSORS:
        ent = InfisicalBinarySensorEntity(coord, entry, desc)
        assert ent.is_on is not None
        assert secret_val not in str(ent.extra_state_attributes)

    # Verify switch toggles auto_sync
    sw = InfisicalAutoSyncSwitch(coord, entry)
    sw.hass = fake_hass
    sw.async_write_ha_state = lambda: None  # type: ignore[method-assign]
    assert sw.is_on is True
    await sw.async_turn_off()
    assert sw.is_on is False
    assert coord.auto_sync_enabled is False

    # Add remote secret while auto_sync is off -> drift + repair issue
    await api.async_create_secret(
        "recorder_db_url", "sqlite:///x", "/homeassistant", "prod"
    )
    drifted = await coord.async_check_drift()
    assert drifted == ["recorder_db_url"]
    assert coord.data.last_sync_status == STATUS_DRIFT
    assert (DOMAIN, f"{ISSUE_DRIFT_DETECTED}_{entry.entry_id}") in fake_hass.issues

    # Press sync_now button -> syncs and flags restart_required
    btn = InfisicalButtonEntity(coord, entry, BUTTONS[0])
    await btn.async_press()
    assert coord.data.restart_required is True
    assert coord.data.last_sync_status == STATUS_RESTART_REQUIRED
    assert (DOMAIN, f"{ISSUE_RESTART_REQUIRED}_{entry.entry_id}") in fake_hass.issues

    loaded = yaml.safe_load(
        (Path(fake_hass.config.config_dir) / "secrets.yaml").read_text(encoding="utf-8")
    )
    assert loaded["MY_TOKEN"] == secret_val
    assert loaded["recorder_db_url"] == "sqlite:///x"


async def test_coordinator_error_translation(fake_hass, fake_sdk):
    entry = _make_entry()
    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_TOKEN,
        access_token="tok",
        client_factory=lambda **kw: fake_sdk,
    )
    coord = InfisicalDataUpdateCoordinator(fake_hass, entry, api)

    fake_sdk.fail_next_list = RequestsConnectionError("network down")
    with pytest.raises(_UPDATE_FAILED_UNREACHABLE):
        await coord._async_update_data()

    fake_sdk.fail_next_list = APIError("Unauthorized", 401, {"statusCode": 401})
    with pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()


async def _noop_async(call):
    return None
