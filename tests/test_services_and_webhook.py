"""Tests for Infisical services, webhook HMAC verification, and setup/unload."""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml
from homeassistant import config_entries as ha_ce
from homeassistant.core import SupportsResponse

from custom_components.infisical import async_setup_entry, async_unload_entry
from custom_components.infisical.api import InfisicalApiClient
from custom_components.infisical.const import (
    AUTH_METHOD_TOKEN,
    CONF_ACCESS_TOKEN,
    CONF_AUTH_METHOD,
    CONF_AUTO_SYNC,
    CONF_ENVIRONMENT,
    CONF_HOST,
    CONF_PROJECT_ID,
    CONF_SECRET_PATH,
    CONF_WEBHOOK_ENABLED,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_SECRET,
    DOMAIN,
    SERVICE_DELETE_SECRET,
    SERVICE_GET_SECRET,
    SERVICE_IMPORT_SECRETS_YAML,
    SERVICE_LIST_KEYS,
    SERVICE_SET_SECRET,
    SERVICE_SYNC_FILE,
    SERVICE_SYNC_NOW,
    WEBHOOK_SIGNATURE_HEADER,
)
from custom_components.infisical.webhook import (
    build_webhook_handler,
    verify_webhook_signature,
)


def _entry(**options):
    entry = MagicMock()
    entry.entry_id = "e1"
    entry.domain = DOMAIN
    entry.title = "Infisical (prod:/homeassistant)"
    entry.data = {
        CONF_HOST: "https://infisical.example.com",
        CONF_AUTH_METHOD: AUTH_METHOD_TOKEN,
        CONF_ACCESS_TOKEN: "tok",
        CONF_PROJECT_ID: "proj-1",
        CONF_ENVIRONMENT: "prod",
        CONF_SECRET_PATH: "/homeassistant",
    }
    entry.options = dict(options)
    entry.state = ha_ce.ConfigEntryState.SETUP_IN_PROGRESS
    return entry


async def test_setup_services_and_unload(fake_hass, fake_sdk):
    entry = _entry(
        **{
            CONF_AUTO_SYNC: True,
            CONF_WEBHOOK_ENABLED: True,
            CONF_WEBHOOK_ID: "wh-123",
            CONF_WEBHOOK_SECRET: "hmac-key",
        }
    )
    fake_hass.config_entries.add(entry)
    secrets_path = Path(fake_hass.config.config_dir) / "secrets.yaml"
    secrets_path.write_text(yaml.safe_dump({"existing": "local-val"}), encoding="utf-8")

    with patch(
        "custom_components.infisical.InfisicalApiClient",
        side_effect=lambda *a, **kw: InfisicalApiClient(
            *a, **kw, client_factory=lambda **ckw: fake_sdk
        ),
    ):
        assert await async_setup_entry(fake_hass, entry) is True

    # get_secret & list_keys enforce SupportsResponse.ONLY
    assert (
        fake_hass.services.get_registration(DOMAIN, SERVICE_GET_SECRET)[
            "supports_response"
        ]
        == SupportsResponse.ONLY
    )
    assert (
        fake_hass.services.get_registration(DOMAIN, SERVICE_LIST_KEYS)[
            "supports_response"
        ]
        == SupportsResponse.ONLY
    )

    # set_secret -> get_secret -> list_keys (no values!)
    await fake_hass.services.async_call(
        DOMAIN, SERVICE_SET_SECRET, {"key": "TEST_K", "value": "TOP_SECRET"}
    )
    got = await fake_hass.services.async_call(
        DOMAIN, SERVICE_GET_SECRET, {"key": "TEST_K"}, return_response=True
    )
    assert got["value"] == "TOP_SECRET"

    listed = await fake_hass.services.async_call(
        DOMAIN, SERVICE_LIST_KEYS, {}, return_response=True
    )
    assert listed["count"] == 1
    assert "TOP_SECRET" not in str(listed)

    # import_secrets_yaml
    imp = await fake_hass.services.async_call(
        DOMAIN, SERVICE_IMPORT_SECRETS_YAML, {"overwrite": False}, return_response=True
    )
    assert "existing" in imp["created"]

    # sync_now
    sync_res = await fake_hass.services.async_call(
        DOMAIN, SERVICE_SYNC_NOW, {"dry_run": False}, return_response=True
    )
    assert sync_res["dry_run"] is False

    # sync_file
    await fake_hass.services.async_call(
        DOMAIN,
        SERVICE_SET_SECRET,
        {"key": "CERT", "value": "PEM-DATA", "secret_path": "/files"},
    )
    await fake_hass.services.async_call(
        DOMAIN, SERVICE_SYNC_FILE, {"key": "CERT", "target_path": "certs/test.pem"}
    )
    assert (Path(fake_hass.config.config_dir) / "certs" / "test.pem").read_text(
        encoding="utf-8"
    ) == "PEM-DATA"

    # delete_secret
    await fake_hass.services.async_call(
        DOMAIN, SERVICE_DELETE_SECRET, {"key": "TEST_K"}
    )
    listed_after = await fake_hass.services.async_call(
        DOMAIN, SERVICE_LIST_KEYS, {}, return_response=True
    )
    assert listed_after["count"] == 1

    # Webhook registered and cleaned up on unload
    assert "wh-123" in fake_hass.webhooks
    coord = fake_hass.data[DOMAIN][entry.entry_id]
    if hasattr(coord, "_debounced_refresh"):
        coord._debounced_refresh.async_cancel()
    if hasattr(coord, "async_shutdown"):
        await coord.async_shutdown()
    assert await async_unload_entry(fake_hass, entry) is True
    assert "wh-123" not in fake_hass.webhooks
    assert not fake_hass.services.has_service(DOMAIN, SERVICE_GET_SECRET)


async def test_webhook_hmac_verification(fake_hass, fake_sdk):
    body = b'{"event":"secret.updated"}'
    secret = "my-webhook-secret"
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    assert verify_webhook_signature(body, sig, secret) is True
    assert verify_webhook_signature(body, f"sha256={sig}", secret) is True
    assert verify_webhook_signature(body, "bad-sig", secret) is False
    assert verify_webhook_signature(body, None, secret) is False
    assert verify_webhook_signature(body, None, "") is False

    entry = _entry(**{CONF_WEBHOOK_SECRET: secret})

    class _Coord:
        webhook_events_count = 0
        refreshed = 0

        def record_webhook_event(self):
            self.webhook_events_count += 1

        async def async_request_refresh(self):
            self.refreshed += 1

    class _Req:
        def __init__(self, header_sig: str):
            self.headers = {WEBHOOK_SIGNATURE_HEADER: header_sig}

        async def read(self):
            return body

    coord = _Coord()
    handler = build_webhook_handler(entry, coord)
    bad_resp = await handler(fake_hass, "wh-1", _Req("invalid"))
    assert bad_resp.status == 401
    assert coord.webhook_events_count == 0

    ok_resp = await handler(fake_hass, "wh-1", _Req(sig))
    assert ok_resp.status == 200
    assert coord.webhook_events_count == 1
    assert coord.refreshed == 1
