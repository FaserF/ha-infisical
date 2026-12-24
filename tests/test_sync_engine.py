"""Tests for sync_engine (secrets.yaml, backups, files, config entries, bootstrap)."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
import yaml
from homeassistant.config_entries import ConfigEntry

from custom_components.infisical.api import InfisicalApiClient
from custom_components.infisical.const import AUTH_METHOD_TOKEN
from custom_components.infisical.exceptions import SyncError
from custom_components.infisical.sync_engine import (
    async_compute_drift,
    async_import_secrets_yaml,
    async_sync_config_entries,
    async_sync_secret_files,
    async_sync_secrets_yaml,
)


async def test_sync_secrets_yaml_atomic_backup_and_types(fake_hass):
    secrets_path = Path(fake_hass.config.config_dir) / "secrets.yaml"
    secrets_path.write_text(
        yaml.safe_dump({"chat_id": 12345, "local_only": "keep-me", "old_key": "v1"}),
        encoding="utf-8",
    )
    remote = {"chat_id": "67890", "old_key": "v2", "recorder_db_url": "postgres://db"}

    # Dry run does not write
    dry = await async_sync_secrets_yaml(
        fake_hass, remote, preserve_unmanaged=True, dry_run=True
    )
    assert dry.changed is True
    assert dry.dry_run is True
    assert "recorder_db_url" in dry.restart_required_keys
    assert "old_key" in dry.updated
    assert "local_only" in dry.unmanaged

    # Live sync writes atomically with 0600 + backup
    result = await async_sync_secrets_yaml(
        fake_hass, remote, preserve_unmanaged=True, backup_retention=2
    )
    assert result.changed is True
    assert result.backup_path is not None
    assert Path(result.backup_path).is_file()
    mode = stat.S_IMODE(secrets_path.stat().st_mode)
    assert mode == 0o600

    loaded = yaml.safe_load(secrets_path.read_text(encoding="utf-8"))
    assert loaded["chat_id"] == 67890  # preserves int scalar type!
    assert loaded["local_only"] == "keep-me"
    assert loaded["old_key"] == "v2"
    assert loaded["recorder_db_url"] == "postgres://db"

    # Re-running reports no drift
    drift = await async_compute_drift(fake_hass, remote, preserve_unmanaged=True)
    assert drift.has_drift is False
    assert drift.unmanaged == ["local_only"]

    # Strict mode removes unmanaged key
    strict_drift = await async_compute_drift(
        fake_hass, remote, preserve_unmanaged=False
    )
    assert strict_drift.removed == ["local_only"]
    await async_sync_secrets_yaml(fake_hass, remote, preserve_unmanaged=False)
    loaded_after = yaml.safe_load(secrets_path.read_text(encoding="utf-8"))
    assert "local_only" not in loaded_after


async def test_sync_secret_files_and_path_traversal_guard(fake_hass):
    updated = await async_sync_secret_files(
        fake_hass,
        {"SA_JSON": '{"ok": true}'},
        {"SA_JSON": "SERVICE_ACCOUNT.json"},
    )
    assert updated == ["SERVICE_ACCOUNT.json"]
    target = Path(fake_hass.config.config_dir) / "SERVICE_ACCOUNT.json"
    assert target.read_text(encoding="utf-8") == '{"ok": true}'
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

    # No change second time
    updated2 = await async_sync_secret_files(
        fake_hass,
        {"SA_JSON": '{"ok": true}'},
        {"SA_JSON": "SERVICE_ACCOUNT.json"},
    )
    assert updated2 == []

    # Path traversal blocked
    with pytest.raises(SyncError):
        await async_sync_secret_files(
            fake_hass, {"EVIL": "bad"}, {"EVIL": "../outside.txt"}
        )
    with pytest.raises(SyncError):
        await async_sync_secret_files(
            fake_hass, {"EVIL": "bad"}, {"EVIL": "/etc/passwd"}
        )


async def test_sync_config_entries_uses_official_api(fake_hass):
    other = ConfigEntry(
        entry_id="mqtt_1",
        domain="mqtt",
        title="MQTT",
        data={"password": "old", "host": "h"},
    )
    fake_hass.config_entries.add(other)
    changed = await async_sync_config_entries(
        fake_hass,
        {"mqtt_pass": "new-secret"},
        [{"entry_id": "mqtt_1", "data_key": "password", "secret_key": "mqtt_pass"}],
    )
    assert changed == ["mqtt:mqtt_1:password"]
    assert other.data["password"] == "new-secret"
    assert other.data["host"] == "h"
    assert fake_hass.config_entries.reloaded == ["mqtt_1"]

    # Second run is a no-op
    changed2 = await async_sync_config_entries(
        fake_hass,
        {"mqtt_pass": "new-secret"},
        [{"entry_id": "mqtt_1", "data_key": "password", "secret_key": "mqtt_pass"}],
    )
    assert changed2 == []


async def test_import_secrets_yaml_bootstrap(fake_hass, fake_sdk):
    secrets_path = Path(fake_hass.config.config_dir) / "secrets.yaml"
    secrets_path.write_text(
        yaml.safe_dump({"a": "val_a", "b": "val_b", "empty": ""}),
        encoding="utf-8",
    )
    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_TOKEN,
        access_token="tok",
        client_factory=lambda **kw: fake_sdk,
    )
    await api.async_create_secret("a", "remote_a", "/homeassistant", "prod")

    summary = await async_import_secrets_yaml(
        fake_hass,
        api,
        secret_path="/homeassistant",
        environment="prod",
        overwrite=False,
    )
    assert summary["created"] == ["b"]
    assert summary["updated"] == []
    assert set(summary["skipped"]) == {"a", "empty"}

    summary2 = await async_import_secrets_yaml(
        fake_hass, api, secret_path="/homeassistant", environment="prod", overwrite=True
    )
    assert summary2["updated"] == ["a"]
    assert (await api.async_get_secret("a", "/homeassistant", "prod")).value == "val_a"
