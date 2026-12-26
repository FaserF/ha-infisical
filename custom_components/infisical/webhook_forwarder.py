"""Dynamic secret webhook forwarder for ha-infisical.

Registers Home Assistant webhooks whose secret IDs are stored in Infisical and
fires clean internal ``infisical_webhook_received`` events so automations.yaml
never holds raw webhook tokens.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web
from homeassistant.components import webhook as ha_webhook
from homeassistant.core import HomeAssistant

from .const import EVENT_WEBHOOK_RECEIVED
from .coordinator import InfisicalDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)
_DYNAMIC_STORE = "infisical_dynamic_webhooks"


def parse_webhook_mappings(raw: Any) -> dict[str, str]:
    """Normalize webhook_mappings option into {alias: infisical_secret_key}."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("webhook_mappings must be a JSON object")
        raw = parsed
    if isinstance(raw, dict):
        return {
            str(alias).strip(): str(key).strip()
            for alias, key in raw.items()
            if str(alias).strip() and str(key).strip()
        }
    return {}


async def async_register_dynamic_webhooks(
    hass: HomeAssistant,
    entry_id: str,
    coordinator: InfisicalDataUpdateCoordinator,
    mappings: dict[str, str],
) -> list[str]:
    """Register secret webhooks resolved from Infisical cache/API."""
    registered: list[str] = []
    if not mappings:
        return registered

    for alias, secret_key in mappings.items():
        try:
            item = await coordinator.async_get_cached_secret(secret_key)
            secret_id = (item.value or "").strip()
        except Exception as err:
            _LOGGER.warning("Skipping webhook alias '%s': %s", alias, err)
            continue
        if not secret_id:
            _LOGGER.warning("Skipping webhook alias '%s': empty secret value", alias)
            continue

        def _make_handler(
            bound_alias: str,
        ) -> Callable[[HomeAssistant, str, web.Request], Awaitable[web.Response]]:
            async def _handler(
                _hass: HomeAssistant, _webhook_id: str, request: web.Request
            ) -> web.Response:
                json_data: Any = None
                body_data: Any = None
                try:
                    raw_body = await request.text()
                except Exception as err:
                    _LOGGER.debug(
                        "Failed reading webhook body for alias '%s': %s",
                        bound_alias,
                        err,
                    )
                    raw_body = ""
                if raw_body:
                    try:
                        json_data = json.loads(raw_body)
                        body_data = json_data
                    except json.JSONDecodeError:
                        body_data = raw_body
                if json_data is None and request.content_type in (
                    "application/x-www-form-urlencoded",
                    "multipart/form-data",
                ):
                    try:
                        form = await request.post()
                        body_data = dict(form)
                    except Exception as err:
                        _LOGGER.debug(
                            "Failed parsing webhook form data for alias '%s': %s",
                            bound_alias,
                            err,
                        )
                        body_data = raw_body

                hass.bus.async_fire(
                    EVENT_WEBHOOK_RECEIVED,
                    {
                        "alias": bound_alias,
                        "method": request.method,
                        "json": json_data,
                        "data": body_data,
                        "query": dict(request.query),
                    },
                )
                return web.json_response({"ok": True, "alias": bound_alias})

            return _handler

        try:
            ha_webhook.async_unregister(hass, secret_id)
        except Exception as err:
            _LOGGER.debug(
                "No existing webhook to unregister for alias '%s': %s", alias, err
            )
        try:
            ha_webhook.async_register(
                hass,
                "infisical",
                f"Infisical Webhook ({alias})",
                secret_id,
                _make_handler(alias),
                allowed_methods=["POST", "PUT", "GET"],
                local_only=False,
            )
            registered.append(secret_id)
            _LOGGER.info("Registered Infisical secret webhook alias '%s'", alias)
        except Exception as err:
            _LOGGER.warning("Failed to register webhook alias '%s': %s", alias, err)

    hass.data.setdefault(_DYNAMIC_STORE, {})[entry_id] = registered
    return registered


def async_unregister_dynamic_webhooks(hass: HomeAssistant, entry_id: str) -> None:
    """Unregister all dynamic Infisical webhooks belonging to entry_id."""
    ids: list[str] = hass.data.get(_DYNAMIC_STORE, {}).pop(entry_id, [])
    for secret_id in ids:
        try:
            ha_webhook.async_unregister(hass, secret_id)
        except Exception as err:
            _LOGGER.debug("Failed unregistering dynamic webhook: %s", err)
