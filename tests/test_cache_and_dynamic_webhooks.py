# mypy: ignore-errors
"""Tests for O(1) secret cache, batch get_secrets, dynamic webhooks, runtime store & fake secrets sync."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from custom_components.infisical.const import (
    EVENT_WEBHOOK_RECEIVED,
    SERVICE_GET_SECRETS,
    SERVICE_SYNC_FAKE_SECRETS,
)
from custom_components.infisical.coordinator import InfisicalDataUpdateCoordinator
from custom_components.infisical.env_runner import (
    RUNTIME_SECRETS_REL,
    sync_fake_secrets_sync,
    write_runtime_secrets_sync,
)
from custom_components.infisical.services import async_register_services
from custom_components.infisical.sync_engine import SecretItem
from custom_components.infisical.webhook_forwarder import (
    async_register_dynamic_webhooks,
    async_unregister_dynamic_webhooks,
)


class _DummyApi:
    def __init__(self) -> None:
        self.last_latency_ms = 12.0
        self.get_calls = 0
        self.list_calls = 0

    async def async_list_secrets(self, path: str, env: str) -> list[SecretItem]:
        self.list_calls += 1
        return [
            SecretItem(key="K1", value="v1", path=path, environment=env),
            SecretItem(key="WH_VOIP", value="super-secret-wh-id", path=path, environment=env),
        ]

    async def async_get_secret(self, key: str, path: str, env: str) -> SecretItem:
        self.get_calls += 1
        return SecretItem(key=key, value=f"live-{key}", path=path, environment=env)

    async def async_list_folders(self, path: str, env: str) -> list[str]:
        return []


@pytest.mark.asyncio
async def test_cached_secret_and_batch_service(fake_hass) -> None:
    from types import SimpleNamespace

    fake_entry = SimpleNamespace(
        entry_id="e1",
        data={"environment": "prod", "secret_path": "/"},
        options={},
        async_on_unload=lambda _fn: None,
    )
    api = _DummyApi()
    coord = InfisicalDataUpdateCoordinator(fake_hass, fake_entry, api)
    await coord._fetch_remote_state()
    fake_hass.data["infisical"] = {fake_entry.entry_id: coord}
    async_register_services(fake_hass)

    # Cached O(1) read should not call live API
    item = await coord.async_get_cached_secret("K1")
    assert item.value == "v1"
    assert api.get_calls == 0

    # Batch service
    res = await fake_hass.services.async_call(
        "infisical",
        SERVICE_GET_SECRETS,
        {"keys": ["K1", "MISSING"], "defaults": {"MISSING": "fallback"}},
        return_response=True,
    )
    assert res == {"values": {"K1": "v1", "MISSING": "fallback"}, "missing": []}
    assert fake_hass.services.has_service("infisical", SERVICE_SYNC_FAKE_SECRETS)


@pytest.mark.asyncio
async def test_dynamic_webhook_forwarder(fake_hass, monkeypatch) -> None:
    from types import SimpleNamespace

    fake_entry = SimpleNamespace(
        entry_id="e1",
        data={"environment": "prod", "secret_path": "/"},
        options={},
        async_on_unload=lambda _fn: None,
    )
    api = _DummyApi()
    coord = InfisicalDataUpdateCoordinator(fake_hass, fake_entry, api)
    await coord._fetch_remote_state()

    registered: dict[str, object] = {}
    import homeassistant.components.webhook as ha_wh

    monkeypatch.setattr(
        ha_wh,
        "async_register",
        lambda hass, domain, name, wid, handler, **kw: registered.setdefault(wid, handler),
        raising=False,
    )
    monkeypatch.setattr(ha_wh, "async_unregister", lambda hass, wid: registered.pop(wid, None), raising=False)

    ids = await async_register_dynamic_webhooks(
        fake_hass, fake_entry.entry_id, coord, {"voip_incoming_call": "WH_VOIP"}
    )
    assert ids == ["super-secret-wh-id"]
    handler = registered["super-secret-wh-id"]

    class _FakeReq:
        method = "POST"
        content_type = "application/json"
        query = {"src": "sip"}

        async def text(self) -> str:
            return json.dumps({"caller": "test"})

    resp = await handler(fake_hass, "super-secret-wh-id", _FakeReq())
    assert resp.status == 200
    ev_type, ev_data = fake_hass.bus.events[-1]
    assert ev_type == EVENT_WEBHOOK_RECEIVED
    assert ev_data["alias"] == "voip_incoming_call"
    assert ev_data["json"] == {"caller": "test"}
    assert "super-secret-wh-id" not in json.dumps(ev_data)

    async_unregister_dynamic_webhooks(fake_hass, fake_entry.entry_id)
    assert "super-secret-wh-id" not in registered


def test_runtime_secrets_0600_and_fake_secrets_sync(tmp_path: Path) -> None:
    path = write_runtime_secrets_sync(tmp_path, {"B": "2", "A": "1"})
    assert path == tmp_path / RUNTIME_SECRETS_REL
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600
    assert json.loads(path.read_text(encoding="utf-8")) == {"A": "1", "B": "2"}

    (tmp_path / "configuration.yaml").write_text(
        "recorder:\n  db_url: !secret recorder_db_url\napi_url: !secret my_api_url\n",
        encoding="utf-8",
    )
    keys = sync_fake_secrets_sync(tmp_path)
    assert keys == ["my_api_url", "recorder_db_url"]
    fake_txt = (tmp_path / "secrets.fake.yaml").read_text(encoding="utf-8")
    assert "mysql://" in fake_txt
    assert "https://example.invalid" in fake_txt


def test_parse_webhook_mappings_json_and_atomic_cleanup(tmp_path: Path, monkeypatch) -> None:
    from custom_components.infisical.env_runner import _atomic_write_0600
    from custom_components.infisical.webhook_forwarder import parse_webhook_mappings

    assert parse_webhook_mappings('{"alias_a": "KEY_A"}') == {"alias_a": "KEY_A"}
    assert parse_webhook_mappings("") == {}
    with pytest.raises(ValueError, match="JSON object"):
        parse_webhook_mappings('["not", "dict"]')

    def _boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", _boom)
    target = tmp_path / "rt.json"
    with pytest.raises(OSError, match="disk full"):
        _atomic_write_0600(target, b"{}")
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []
