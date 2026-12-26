"""Tests for InfisicalApiClient wrapper around infisicalsdk."""

from __future__ import annotations

import pytest
from infisical_sdk import APIError
from requests.exceptions import ConnectionError as RequestsConnectionError

from custom_components.infisical.api import InfisicalApiClient
from custom_components.infisical.const import AUTH_METHOD_TOKEN, AUTH_METHOD_UNIVERSAL
from custom_components.infisical.exceptions import (
    CannotConnect,
    InfisicalError,
    InvalidAuth,
    SecretNotFoundError,
)


async def test_universal_auth_crud_and_latency(fake_hass, fake_sdk):
    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com/",
        project_id="proj-1",
        auth_method=AUTH_METHOD_UNIVERSAL,
        client_id="cid",
        client_secret="csec",
        client_factory=lambda **kw: fake_sdk,
    )
    created, action = await api.async_upsert_secret(
        "API_KEY", "super-secret-value-1", "/homeassistant", "prod", comment="initial"
    )
    assert action == "created"
    assert created.key == "API_KEY"
    assert api.last_latency_ms is not None
    assert fake_sdk.login_calls == 1

    # Unchanged upsert skips update
    _, action = await api.async_upsert_secret(
        "API_KEY", "super-secret-value-1", "/homeassistant", "prod"
    )
    assert action == "unchanged"

    # Changed upsert updates
    updated, action = await api.async_upsert_secret(
        "API_KEY", "super-secret-value-2", "/homeassistant", "prod"
    )
    assert action == "updated"
    assert updated.version == 2

    items = await api.async_list_secrets("/homeassistant", "prod")
    assert [i.key for i in items] == ["API_KEY"]
    assert "value" not in items[0].metadata()

    await api.async_delete_secret("API_KEY", "/homeassistant", "prod")
    with pytest.raises(SecretNotFoundError):
        await api.async_get_secret("API_KEY", "/homeassistant", "prod")


async def test_reauth_on_401_for_universal_auth(fake_hass, fake_sdk):
    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_UNIVERSAL,
        client_id="cid",
        client_secret="csec",
        client_factory=lambda **kw: fake_sdk,
    )
    await api.async_authenticate()
    assert fake_sdk.login_calls == 1
    fake_sdk.fail_next_list = APIError("Expired JWT", 401, {"statusCode": 401})
    items = await api.async_list_secrets("/homeassistant", "prod")
    assert items == []
    assert fake_sdk.login_calls == 2


async def test_token_auth_and_error_mapping(fake_hass, fake_sdk):
    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_TOKEN,
        access_token="tok-123",
        client_factory=lambda **kw: fake_sdk,
    )
    await api.async_authenticate()
    assert fake_sdk.login_calls == 0

    fake_sdk.fail_next_list = RequestsConnectionError("offline")
    with pytest.raises(CannotConnect):
        await api.async_list_secrets("/homeassistant", "prod")

    fake_sdk.fail_next_list = APIError("Forbidden", 403, {"statusCode": 403})
    with pytest.raises(InvalidAuth):
        await api.async_list_secrets("/homeassistant", "prod")

    fake_sdk.fail_next_list = APIError("Boom", 500, {"statusCode": 500})
    with pytest.raises(InfisicalError):
        await api.async_list_secrets("/homeassistant", "prod")


async def test_missing_credentials_and_folders(fake_hass, fake_sdk):
    bad = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_UNIVERSAL,
        client_factory=lambda **kw: fake_sdk,
    )
    with pytest.raises(InvalidAuth):
        await bad.async_authenticate()

    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_TOKEN,
        access_token="tok-123",
        client_factory=lambda **kw: fake_sdk,
    )
    await api.async_ensure_folder("/homeassistant/files", "prod")
    assert await api.async_list_folders("/", "prod") == ["homeassistant"]
    assert await api.async_list_folders("/homeassistant", "prod") == ["files"]


async def test_api_scrubs_credentials_from_error_messages(fake_hass, fake_sdk):
    api = InfisicalApiClient(
        fake_hass,
        host="https://infisical.example.com",
        project_id="proj-1",
        auth_method=AUTH_METHOD_TOKEN,
        access_token="super-secret-token-xyz",
        client_factory=lambda **kw: fake_sdk,
    )
    fake_sdk.fail_next_list = APIError(
        "Failed using super-secret-token-xyz", 500, {"statusCode": 500}
    )
    with pytest.raises(InfisicalError) as exc_info:
        await api.async_list_secrets("/homeassistant", "prod")
    assert "super-secret-token-xyz" not in str(exc_info.value)
    assert "**REDACTED**" in str(exc_info.value)
