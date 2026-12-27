"""Webhook handler for real-time Infisical secret-change notifications (fail-closed)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from aiohttp import web
from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_WEBHOOK_ENABLED,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_REQUIRE_TIMESTAMP,
    CONF_WEBHOOK_SECRET,
    WEBHOOK_NONCE_HEADER,
    WEBHOOK_SIGNATURE_HEADER,
    WEBHOOK_TIMESTAMP_HEADER,
)
from .security import WebhookReplayGuard, verify_signed_webhook_payload

if TYPE_CHECKING:
    from .coordinator import InfisicalDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


def verify_webhook_signature(
    body: bytes,
    signature: str | None,
    secret: str,
    *,
    timestamp: str | None = None,
    nonce: str | None = None,
    replay_guard: WebhookReplayGuard | None = None,
    require_timestamp: bool = False,
) -> bool:
    """Fail-closed HMAC-SHA256 webhook verification with optional replay protection."""
    return verify_signed_webhook_payload(
        body,
        signature,
        secret,
        timestamp=timestamp,
        nonce=nonce,
        replay_guard=replay_guard,
        require_timestamp=require_timestamp,
    )


def build_webhook_handler(
    entry: ConfigEntry, coordinator: InfisicalDataUpdateCoordinator
) -> Callable[[HomeAssistant, str, web.Request], Awaitable[web.Response]]:
    """Create the aiohttp webhook callback bound to this config entry."""
    replay_guard = WebhookReplayGuard()

    async def _handle_webhook(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        body = await request.read()
        webhook_secret = str(entry.options.get(CONF_WEBHOOK_SECRET, "") or "")
        if not webhook_secret:
            _LOGGER.warning("Rejected Infisical webhook: webhook_secret is not configured (fail-closed)")
            return web.Response(status=401, text="webhook secret not configured")
        signature = request.headers.get(WEBHOOK_SIGNATURE_HEADER)
        timestamp = request.headers.get(WEBHOOK_TIMESTAMP_HEADER)
        nonce = request.headers.get(WEBHOOK_NONCE_HEADER)
        require_ts = bool(entry.options.get(CONF_WEBHOOK_REQUIRE_TIMESTAMP, False))
        if not verify_webhook_signature(
            body,
            signature,
            webhook_secret,
            timestamp=timestamp,
            nonce=nonce,
            replay_guard=replay_guard,
            require_timestamp=require_ts,
        ):
            _LOGGER.warning("Rejected Infisical webhook with invalid signature or replay header")
            return web.Response(status=401, text="invalid signature")

        coordinator.record_webhook_event()
        await coordinator.async_request_refresh()
        return web.json_response({"status": "ok"})

    return _handle_webhook


def async_register_webhook(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: InfisicalDataUpdateCoordinator,
) -> str | None:
    """Register the HA webhook endpoint if enabled in options."""
    if not entry.options.get(CONF_WEBHOOK_ENABLED, False):
        return None
    webhook_id = str(entry.options.get(CONF_WEBHOOK_ID, "") or "").strip()
    if not webhook_id:
        return None
    if not str(entry.options.get(CONF_WEBHOOK_SECRET, "") or "").strip():
        _LOGGER.warning(
            "Skipping Infisical webhook registration for entry %s: webhook_secret required (fail-closed)",
            entry.entry_id,
        )
        return None
    webhook.async_register(
        hass,
        entry.domain,
        f"Infisical ({entry.title})",
        webhook_id,
        build_webhook_handler(entry, coordinator),
    )
    _LOGGER.info("Registered Infisical webhook listener for entry %s", entry.entry_id)
    return webhook_id


def async_unregister_webhook(hass: HomeAssistant, webhook_id: str | None) -> None:
    """Unregister a previously registered webhook endpoint."""
    if webhook_id:
        webhook.async_unregister(hass, webhook_id)
