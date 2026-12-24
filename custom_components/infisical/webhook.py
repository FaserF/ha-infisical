"""Webhook handler for real-time Infisical secret-change notifications."""

from __future__ import annotations

import hashlib
import hmac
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
    CONF_WEBHOOK_SECRET,
    WEBHOOK_SIGNATURE_HEADER,
)

if TYPE_CHECKING:
    from .coordinator import InfisicalDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


def verify_webhook_signature(body: bytes, signature: str | None, secret: str) -> bool:
    """Verify HMAC-SHA256 webhook signature using constant-time comparison."""
    if not secret:
        return True
    if not signature:
        return False
    provided = signature.strip()
    if provided.startswith("sha256="):
        provided = provided.split("=", 1)[1]
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)


def build_webhook_handler(
    entry: ConfigEntry, coordinator: InfisicalDataUpdateCoordinator
) -> Callable[[HomeAssistant, str, web.Request], Awaitable[web.Response]]:
    """Create the aiohttp webhook callback bound to this config entry."""

    async def _handle_webhook(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        body = await request.read()
        webhook_secret = str(entry.options.get(CONF_WEBHOOK_SECRET, "") or "")
        signature = request.headers.get(WEBHOOK_SIGNATURE_HEADER)
        if not verify_webhook_signature(body, signature, webhook_secret):
            _LOGGER.warning("Rejected Infisical webhook with invalid signature")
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
