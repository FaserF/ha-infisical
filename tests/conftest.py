"""Shared pytest fixtures for ha-infisical tests."""

from __future__ import annotations

import asyncio
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from tests.ha_stubs import _install_ha_stubs_if_missing

_install_ha_stubs_if_missing()


class FakeServices:
    """Minimal HA services registry mock."""

    def __init__(self) -> None:
        self._handlers: dict[tuple[str, str], tuple[Any, dict[str, Any]]] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def async_register(
        self, domain: str, service: str, handler: Any, **kwargs: Any
    ) -> None:
        self._handlers[(domain, service)] = (handler, kwargs)

    def has_service(self, domain: str, service: str) -> bool:
        return (domain, service) in self._handlers

    def async_remove(self, domain: str, service: str) -> None:
        self._handlers.pop((domain, service), None)

    def get_registration(self, domain: str, service: str) -> dict[str, Any]:
        return self._handlers[(domain, service)][1]

    async def async_call(
        self,
        domain: str,
        service: str,
        data: dict[str, Any] | None = None,
        blocking: bool = False,
        return_response: bool = False,
    ) -> Any:
        payload = data or {}
        self.calls.append((domain, service, payload))
        if (domain, service) not in self._handlers:
            return None
        handler, _ = self._handlers[(domain, service)]

        @dataclass
        class _Call:
            data: dict[str, Any]

        return await handler(_Call(payload))


class FakeBus:
    """Minimal HA event bus mock."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def async_fire(
        self, event_type: str, event_data: dict[str, Any] | None = None
    ) -> None:
        self.events.append((event_type, event_data or {}))


class FakeConfigEntries:
    """Minimal HA config_entries manager mock."""

    def __init__(self) -> None:
        self._entries: dict[str, Any] = {}
        self.reloaded: list[str] = []
        self.forwarded: list[tuple[str, Any]] = []
        self.unloaded: list[str] = []
        self.flow = types.SimpleNamespace(
            async_progress_by_handler=lambda *a, **kw: [],
            _async_progress_by_handler=lambda *a, **kw: [],
        )

    def add(self, entry: Any) -> None:
        self._entries[entry.entry_id] = entry

    def async_get_entry(self, entry_id: str) -> Any:
        return self._entries.get(entry_id)

    def async_get_known_entry(self, entry_id: str) -> Any:
        return self._entries[entry_id]

    def async_entry_for_domain_unique_id(
        self, domain: str, unique_id: str
    ) -> Any | None:
        return None

    def async_entries(self, domain: str | None = None) -> list[Any]:
        if domain is None:
            return list(self._entries.values())
        return [e for e in self._entries.values() if e.domain == domain]

    def async_update_entry(
        self, entry: Any, *, data: Any = None, options: Any = None, **kwargs: Any
    ) -> None:
        if isinstance(data, dict):
            entry.data = dict(data)
        if isinstance(options, dict):
            entry.options = dict(options)
        if "unique_id" in kwargs and (
            kwargs["unique_id"] is None or isinstance(kwargs["unique_id"], str)
        ):
            entry.unique_id = kwargs["unique_id"]
        if "title" in kwargs and isinstance(kwargs["title"], str):
            entry.title = kwargs["title"]

    async def async_reload(self, entry_id: str) -> bool:
        self.reloaded.append(entry_id)
        return True

    def async_schedule_reload(self, entry_id: str) -> None:
        self.reloaded.append(entry_id)

    async def async_forward_entry_setups(self, entry: Any, platforms: Any) -> None:
        self.forwarded.append((entry.entry_id, list(platforms)))

    async def async_unload_platforms(self, entry: Any, platforms: Any) -> bool:
        self.unloaded.append(entry.entry_id)
        return True


@dataclass
class FakeConfig:
    config_dir: str


@dataclass
class FakeHass:
    """Minimal HomeAssistant fixture object for fast unit testing."""

    config: FakeConfig
    data: dict[str, Any] = field(default_factory=dict)
    services: FakeServices = field(default_factory=FakeServices)
    bus: FakeBus = field(default_factory=FakeBus)
    config_entries: FakeConfigEntries = field(default_factory=FakeConfigEntries)
    issues: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    webhooks: dict[str, Any] = field(default_factory=dict)
    _existing_unique_ids: set[str] = field(default_factory=set)

    async def async_add_executor_job(self, target: Any, *args: Any) -> Any:
        return await asyncio.to_thread(target, *args)

    def async_create_task(self, coro: Any, *args: Any, **kwargs: Any) -> Any:
        return asyncio.create_task(coro)

    def async_run_hass_job(self, hassjob: Any, *args: Any, **kwargs: Any) -> Any:
        res = hassjob.target(*args)
        if asyncio.iscoroutine(res):
            return asyncio.create_task(res)
        return None

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return asyncio.get_running_loop()


class FakeSecret:
    """Simple stand-in for infisical_sdk.api_types.BaseSecret."""

    def __init__(
        self,
        key: str,
        value: str,
        *,
        path: str = "/homeassistant",
        environment: str = "prod",
        version: int = 1,
        updated_at: str = "2026-12-24T12:00:00Z",
        comment: str = "",
    ) -> None:
        self.secretKey = key
        self.secretValue = value
        self.secretPath = path
        self.environment = environment
        self.version = version
        self.updatedAt = updated_at
        self.secretComment = comment


class FakeFolder:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeInfisicalSDKClient:
    """In-memory fake of InfisicalSDKClient matching v1.4.1 signatures."""

    def __init__(
        self, host: str, token: str | None = None, cache_ttl: int = 60
    ) -> None:
        self.host = host
        self.token = token
        self.cache_ttl = cache_ttl
        self.store: dict[tuple[str, str], dict[str, FakeSecret]] = {}
        self.folders_store: dict[tuple[str, str], list[str]] = {}
        self.login_calls = 0
        self.fail_next_list: Exception | None = None
        self.fail_login: Exception | None = None
        self.auth = types.SimpleNamespace(
            universal_auth=types.SimpleNamespace(login=self._login)
        )
        self.secrets = types.SimpleNamespace(
            list_secrets=self._list_secrets,
            get_secret_by_name=self._get_secret,
            create_secret_by_name=self._create_secret,
            update_secret_by_name=self._update_secret,
            delete_secret_by_name=self._delete_secret,
        )
        self.folders = types.SimpleNamespace(
            list_folders=self._list_folders,
            create_folder=self._create_folder,
        )

    def _login(self, client_id: str, client_secret: str) -> None:
        self.login_calls += 1
        if self.fail_login:
            raise self.fail_login
        self.token = f"tok_{client_id}"

    def _list_secrets(
        self, environment_slug: str, secret_path: str, **kwargs: Any
    ) -> Any:
        if self.fail_next_list:
            err = self.fail_next_list
            self.fail_next_list = None
            raise err
        items = list(self.store.get((environment_slug, secret_path), {}).values())
        return types.SimpleNamespace(secrets=items, imports=[])

    def _get_secret(
        self, secret_name: str, environment_slug: str, secret_path: str, **kwargs: Any
    ) -> FakeSecret:
        bucket = self.store.get((environment_slug, secret_path), {})
        if secret_name not in bucket:
            from infisical_sdk import APIError

            raise APIError("Secret not found", 404, {"statusCode": 404})
        return bucket[secret_name]

    def _create_secret(
        self,
        secret_name: str,
        secret_path: str,
        environment_slug: str,
        secret_value: str = "",
        secret_comment: str | None = None,
        **kwargs: Any,
    ) -> FakeSecret:
        bucket = self.store.setdefault((environment_slug, secret_path), {})
        item = FakeSecret(
            secret_name,
            secret_value,
            path=secret_path,
            environment=environment_slug,
            comment=secret_comment or "",
        )
        bucket[secret_name] = item
        return item

    def _update_secret(
        self,
        current_secret_name: str,
        secret_path: str,
        environment_slug: str,
        secret_value: str = "",
        secret_comment: str | None = None,
        **kwargs: Any,
    ) -> FakeSecret:
        bucket = self.store.setdefault((environment_slug, secret_path), {})
        item = bucket[current_secret_name]
        item.secretValue = secret_value
        item.version += 1
        if secret_comment is not None:
            item.secretComment = secret_comment
        return item

    def _delete_secret(
        self, secret_name: str, secret_path: str, environment_slug: str, **kwargs: Any
    ) -> FakeSecret:
        bucket = self.store.get((environment_slug, secret_path), {})
        if secret_name not in bucket:
            from infisical_sdk import APIError

            raise APIError("Secret not found", 404, {"statusCode": 404})
        return bucket.pop(secret_name)

    def _list_folders(
        self, project_id: str, environment_slug: str, path: str, **kwargs: Any
    ) -> Any:
        names = self.folders_store.get((environment_slug, path), [])
        return types.SimpleNamespace(folders=[FakeFolder(n) for n in names])

    def _create_folder(
        self,
        name: str,
        environment_slug: str,
        project_id: str,
        path: str = "/",
        **kwargs: Any,
    ) -> None:
        names = self.folders_store.setdefault((environment_slug, path), [])
        if name not in names:
            names.append(name)


@pytest.fixture
def fake_hass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeHass:
    """Return a FakeHass pointing at an isolated temp config dir."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    hass = FakeHass(config=FakeConfig(config_dir=str(config_dir)))
    import custom_components.infisical.coordinator_cache as cache_mod

    monkeypatch.setattr(
        cache_mod.ir,
        "async_create_issue",
        lambda h, domain, issue_id, **kw: h.issues.__setitem__((domain, issue_id), kw),
    )
    monkeypatch.setattr(
        cache_mod.ir,
        "async_delete_issue",
        lambda h, domain, issue_id: h.issues.pop((domain, issue_id), None),
    )
    import custom_components.infisical.webhook as wh_mod

    monkeypatch.setattr(
        wh_mod.webhook,
        "async_register",
        lambda h, domain, name, webhook_id, handler: h.webhooks.__setitem__(
            webhook_id, handler
        ),
    )
    monkeypatch.setattr(
        wh_mod.webhook,
        "async_unregister",
        lambda h, webhook_id: h.webhooks.pop(webhook_id, None),
    )
    return hass


@pytest.fixture
def fake_sdk() -> FakeInfisicalSDKClient:
    """Return a fresh in-memory InfisicalSDKClient fake."""
    return FakeInfisicalSDKClient(host="https://infisical.example.com")
