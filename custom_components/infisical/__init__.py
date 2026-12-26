"""The Infisical Home Assistant integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .api import InfisicalApiClient
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_AUTH_METHOD,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_HOST,
    CONF_PROJECT_ID,
    CONF_WEBHOOK_MAPPINGS,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import InfisicalDataUpdateCoordinator
from .exceptions import CannotConnect, InfisicalError, InvalidAuth
from .pii_migration import async_sanitize_entry_and_registry
from .services import async_register_services, async_unregister_services
from .webhook import async_register_webhook, async_unregister_webhook
from .webhook_forwarder import (
    async_register_dynamic_webhooks,
    async_unregister_dynamic_webhooks,
    parse_webhook_mappings,
)

type InfisicalConfigEntry = ConfigEntry[InfisicalDataUpdateCoordinator]

_WEBHOOK_STORE = f"{DOMAIN}_webhooks"


async def async_setup_entry(hass: HomeAssistant, entry: InfisicalConfigEntry) -> bool:
    """Set up Infisical from a config entry."""
    await async_sanitize_entry_and_registry(hass, entry, "Infisical")
    api = InfisicalApiClient(
        hass,
        host=entry.data[CONF_HOST],
        project_id=entry.data[CONF_PROJECT_ID],
        auth_method=entry.data[CONF_AUTH_METHOD],
        client_id=entry.data.get(CONF_CLIENT_ID),
        client_secret=entry.data.get(CONF_CLIENT_SECRET),
        access_token=entry.data.get(CONF_ACCESS_TOKEN),
    )
    try:
        await api.async_authenticate()
    except InvalidAuth as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except (CannotConnect, InfisicalError) as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = InfisicalDataUpdateCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.runtime_data = coordinator

    webhook_id = async_register_webhook(hass, entry, coordinator)
    if webhook_id:
        coordinator.webhook_active = True
        hass.data.setdefault(_WEBHOOK_STORE, {})[entry.entry_id] = webhook_id

    dyn_mappings = parse_webhook_mappings(entry.options.get(CONF_WEBHOOK_MAPPINGS))
    if dyn_mappings:
        await async_register_dynamic_webhooks(hass, entry.entry_id, coordinator, dyn_mappings)

    async_register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_reload_entry(hass: HomeAssistant, entry: InfisicalConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: InfisicalConfigEntry) -> bool:
    """Unload a config entry cleanly."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        domain_data: dict[str, InfisicalDataUpdateCoordinator] = hass.data.get(
            DOMAIN, {}
        )
        domain_data.pop(entry.entry_id, None)
        webhook_id = hass.data.get(_WEBHOOK_STORE, {}).pop(entry.entry_id, None)
        async_unregister_webhook(hass, webhook_id)
        async_unregister_dynamic_webhooks(hass, entry.entry_id)
        if not domain_data:
            async_unregister_services(hass)
    return unload_ok
