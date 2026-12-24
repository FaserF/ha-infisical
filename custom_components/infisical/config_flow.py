"""Config flow and options flow for the Infisical integration."""

from __future__ import annotations

import json
import logging
import secrets
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import InfisicalApiClient
from .const import (
    AUTH_METHOD_TOKEN,
    AUTH_METHOD_UNIVERSAL,
    AUTH_METHODS,
    CONF_ACCESS_TOKEN,
    CONF_AUTH_METHOD,
    CONF_AUTO_RELOAD_YAML,
    CONF_AUTO_RESTART_CORE,
    CONF_AUTO_SYNC,
    CONF_BACKUP_RETENTION,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_ENVIRONMENT,
    CONF_FILE_MAPPINGS,
    CONF_FILES_SECRET_PATH,
    CONF_HOST,
    CONF_PRESERVE_UNMANAGED,
    CONF_PROJECT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SECRET_PATH,
    CONF_SYNC_SECRETS_YAML,
    CONF_WEBHOOK_ENABLED,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_SECRET,
    DEFAULT_BACKUP_RETENTION,
    DEFAULT_ENVIRONMENT,
    DEFAULT_FILES_SECRET_PATH,
    DEFAULT_HOST,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SECRET_PATH,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import parse_entry_mappings, parse_file_mappings
from .exceptions import CannotConnect, InfisicalError, InvalidAuth

_LOGGER = logging.getLogger(__name__)


async def _validate_connection(hass: HomeAssistant, data: dict[str, Any]) -> None:
    """Validate Infisical credentials and list permission."""
    auth_method = data[CONF_AUTH_METHOD]
    if auth_method == AUTH_METHOD_UNIVERSAL and not (
        data.get(CONF_CLIENT_ID) and data.get(CONF_CLIENT_SECRET)
    ):
        raise InvalidAuth("Missing Universal Auth credentials")
    if auth_method == AUTH_METHOD_TOKEN and not data.get(CONF_ACCESS_TOKEN):
        raise InvalidAuth("Missing access token")

    api = InfisicalApiClient(
        hass,
        host=data[CONF_HOST],
        project_id=data[CONF_PROJECT_ID],
        auth_method=auth_method,
        client_id=data.get(CONF_CLIENT_ID),
        client_secret=data.get(CONF_CLIENT_SECRET),
        access_token=data.get(CONF_ACCESS_TOKEN),
    )
    await api.async_authenticate(force=True)
    await api.async_list_secrets(data[CONF_SECRET_PATH], data[CONF_ENVIRONMENT])


def _normalize_path(path: str) -> str:
    cleaned = "/" + path.strip().strip("/")
    return cleaned if cleaned != "/" else "/"


class InfisicalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Infisical."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial configuration step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                **user_input,
                CONF_HOST: str(user_input[CONF_HOST]).rstrip("/"),
                CONF_SECRET_PATH: _normalize_path(user_input[CONF_SECRET_PATH]),
                CONF_ENVIRONMENT: str(user_input[CONF_ENVIRONMENT]).strip(),
                CONF_PROJECT_ID: str(user_input[CONF_PROJECT_ID]).strip(),
            }
            auth_method = data[CONF_AUTH_METHOD]
            if auth_method == AUTH_METHOD_UNIVERSAL and not (
                data.get(CONF_CLIENT_ID) and data.get(CONF_CLIENT_SECRET)
            ):
                errors["base"] = "missing_credentials"
            elif auth_method == AUTH_METHOD_TOKEN and not data.get(CONF_ACCESS_TOKEN):
                errors["base"] = "missing_credentials"
            else:
                try:
                    await _validate_connection(self.hass, data)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except InfisicalError:
                    errors["base"] = "unknown"
                except Exception:
                    _LOGGER.exception("Unexpected error validating Infisical config")
                    errors["base"] = "unknown"
                else:
                    unique_id = (
                        f"{data[CONF_HOST]}|{data[CONF_PROJECT_ID]}"
                        f"|{data[CONF_ENVIRONMENT]}|{data[CONF_SECRET_PATH]}"
                    )
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                    title = (
                        f"Infisical ({data[CONF_ENVIRONMENT]}:{data[CONF_SECRET_PATH]})"
                    )
                    return self.async_create_entry(title=title, data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=DEFAULT_HOST): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.URL)
                ),
                vol.Required(
                    CONF_AUTH_METHOD, default=AUTH_METHOD_UNIVERSAL
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=AUTH_METHODS, mode=SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Optional(CONF_CLIENT_ID, default=""): str,
                vol.Optional(CONF_CLIENT_SECRET, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_ACCESS_TOKEN, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_PROJECT_ID): str,
                vol.Required(CONF_ENVIRONMENT, default=DEFAULT_ENVIRONMENT): str,
                vol.Required(CONF_SECRET_PATH, default=DEFAULT_SECRET_PATH): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Start re-authentication when credentials become invalid."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm updated credentials for an existing config entry."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            updated = {**entry.data, **user_input}
            try:
                await _validate_connection(self.hass, updated)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Unexpected error during Infisical reauth")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(entry, data=updated)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_AUTH_METHOD,
                    default=entry.data.get(CONF_AUTH_METHOD, AUTH_METHOD_UNIVERSAL),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=AUTH_METHODS, mode=SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Optional(
                    CONF_CLIENT_ID, default=entry.data.get(CONF_CLIENT_ID, "")
                ): str,
                vol.Optional(CONF_CLIENT_SECRET, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_ACCESS_TOKEN, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"host": str(entry.data.get(CONF_HOST, ""))},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return InfisicalOptionsFlow()


class InfisicalOptionsFlow(OptionsFlow):
    """Handle options flow for Infisical."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage Infisical sync options."""
        errors: dict[str, str] = {}
        current = self.config_entry.options

        if user_input is not None:
            try:
                parse_file_mappings(user_input.get(CONF_FILE_MAPPINGS, ""))
            except (ValueError, json.JSONDecodeError):
                errors[CONF_FILE_MAPPINGS] = "invalid_json"
            try:
                parse_entry_mappings(user_input.get(CONF_CONFIG_ENTRY_MAPPINGS, ""))
            except (ValueError, json.JSONDecodeError):
                errors[CONF_CONFIG_ENTRY_MAPPINGS] = "invalid_json"

            if not errors:
                cleaned = dict(user_input)
                cleaned[CONF_FILES_SECRET_PATH] = _normalize_path(
                    str(cleaned.get(CONF_FILES_SECRET_PATH, DEFAULT_FILES_SECRET_PATH))
                )
                if (
                    cleaned.get(CONF_WEBHOOK_ENABLED)
                    and not str(cleaned.get(CONF_WEBHOOK_ID, "")).strip()
                ):
                    cleaned[CONF_WEBHOOK_ID] = secrets.token_urlsafe(24)
                return self.async_create_entry(title="", data=cleaned)

        default_webhook_id = str(current.get(CONF_WEBHOOK_ID, "") or "")
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=int(current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                ),
                vol.Required(
                    CONF_AUTO_SYNC, default=bool(current.get(CONF_AUTO_SYNC, True))
                ): bool,
                vol.Required(
                    CONF_SYNC_SECRETS_YAML,
                    default=bool(current.get(CONF_SYNC_SECRETS_YAML, True)),
                ): bool,
                vol.Required(
                    CONF_PRESERVE_UNMANAGED,
                    default=bool(current.get(CONF_PRESERVE_UNMANAGED, True)),
                ): bool,
                vol.Required(
                    CONF_FILES_SECRET_PATH,
                    default=str(
                        current.get(CONF_FILES_SECRET_PATH, DEFAULT_FILES_SECRET_PATH)
                    ),
                ): str,
                vol.Optional(
                    CONF_FILE_MAPPINGS,
                    default=str(current.get(CONF_FILE_MAPPINGS, "{}") or "{}"),
                ): str,
                vol.Optional(
                    CONF_CONFIG_ENTRY_MAPPINGS,
                    default=str(current.get(CONF_CONFIG_ENTRY_MAPPINGS, "[]") or "[]"),
                ): str,
                vol.Required(
                    CONF_AUTO_RELOAD_YAML,
                    default=bool(current.get(CONF_AUTO_RELOAD_YAML, True)),
                ): bool,
                vol.Required(
                    CONF_AUTO_RESTART_CORE,
                    default=bool(current.get(CONF_AUTO_RESTART_CORE, False)),
                ): bool,
                vol.Required(
                    CONF_WEBHOOK_ENABLED,
                    default=bool(current.get(CONF_WEBHOOK_ENABLED, False)),
                ): bool,
                vol.Optional(CONF_WEBHOOK_ID, default=default_webhook_id): str,
                vol.Optional(
                    CONF_WEBHOOK_SECRET,
                    default=str(current.get(CONF_WEBHOOK_SECRET, "") or ""),
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Required(
                    CONF_BACKUP_RETENTION,
                    default=int(
                        current.get(CONF_BACKUP_RETENTION, DEFAULT_BACKUP_RETENTION)
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
