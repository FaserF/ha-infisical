"""Lightweight Home Assistant module stubs for local unit tests without HA Core."""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass
from typing import Any


def _install_ha_stubs_if_missing() -> None:
    if "homeassistant" in sys.modules:
        return
    try:
        import homeassistant  # noqa: F401

        return
    except ImportError:
        pass

    def _mod(name: str) -> types.ModuleType:
        m = types.ModuleType(name)
        sys.modules[name] = m
        return m

    ha = _mod("homeassistant")
    ha_const = _mod("homeassistant.const")
    ha_core = _mod("homeassistant.core")
    ha_exc = _mod("homeassistant.exceptions")
    ha_ce = _mod("homeassistant.config_entries")
    ha_helpers = _mod("homeassistant.helpers")
    ha_uc = _mod("homeassistant.helpers.update_coordinator")
    ha_ir = _mod("homeassistant.helpers.issue_registry")
    ha_dr = _mod("homeassistant.helpers.device_registry")
    ha_ep = _mod("homeassistant.helpers.entity_platform")
    ha_sel = _mod("homeassistant.helpers.selector")
    ha_comp = _mod("homeassistant.components")
    ha_sensor = _mod("homeassistant.components.sensor")
    ha_bs = _mod("homeassistant.components.binary_sensor")
    ha_btn = _mod("homeassistant.components.button")
    ha_sw = _mod("homeassistant.components.switch")
    ha_diag = _mod("homeassistant.components.diagnostics")
    ha_wh = _mod("homeassistant.components.webhook")

    # const
    class Platform:
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"
        BUTTON = "button"
        SWITCH = "switch"
        UPDATE = "update"

    class EntityCategory:
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfTime:
        MILLISECONDS = "ms"

    ha_const.Platform = Platform
    ha_const.EntityCategory = EntityCategory
    ha_const.UnitOfTime = UnitOfTime

    # exceptions
    class HomeAssistantError(Exception):
        pass

    class ConfigEntryAuthFailed(HomeAssistantError):
        pass

    class ConfigEntryNotReady(HomeAssistantError):
        pass

    class ServiceValidationError(HomeAssistantError):
        pass

    ha_exc.HomeAssistantError = HomeAssistantError
    ha_exc.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    ha_exc.ConfigEntryNotReady = ConfigEntryNotReady
    ha_exc.ServiceValidationError = ServiceValidationError

    # core
    class SupportsResponse:
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    ha_core.HomeAssistant = object
    ha_core.ServiceCall = object
    ha_core.ServiceResponse = dict
    ha_core.SupportsResponse = SupportsResponse
    ha_core.callback = lambda fn: fn

    # config_entries
    class ConfigEntry:
        def __init__(self, **kwargs: Any) -> None:
            self.entry_id = kwargs.get("entry_id", "entry_1")
            self.domain = kwargs.get("domain", "infisical")
            self.title = kwargs.get("title", "Infisical (prod:/)")
            self.data = dict(kwargs.get("data", {}))
            self.options = dict(kwargs.get("options", {}))
            self.runtime_data: Any = None
            self._unload_cbs: list[Any] = []
            self._update_listeners: list[Any] = []

        def async_on_unload(self, cb: Any) -> None:
            self._unload_cbs.append(cb)

        def add_update_listener(self, cb: Any) -> Any:
            self._update_listeners.append(cb)
            return cb

    class ConfigFlow:
        VERSION = 1

        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.domain = domain

        def __init__(self) -> None:
            self.hass: Any = None
            self._unique_id: str | None = None
            self._reauth_entry: Any = None

        async def async_set_unique_id(self, uid: str) -> None:
            self._unique_id = uid

        def _abort_if_unique_id_configured(self) -> None:
            existing = getattr(self.hass, "_existing_unique_ids", set())
            if self._unique_id in existing:
                raise AbortFlow("already_configured")

        def async_show_form(self, **kwargs: Any) -> dict[str, Any]:
            return {"type": "form", **kwargs}

        def async_create_entry(self, **kwargs: Any) -> dict[str, Any]:
            return {"type": "create_entry", **kwargs}

        def _get_reauth_entry(self) -> Any:
            return self._reauth_entry

        def _get_reconfigure_entry(self) -> Any:
            return getattr(self, "_reconfigure_entry", self._reauth_entry)

        def async_update_reload_and_abort(
            self, entry: Any, data: Any = None, reason: str = "reauth_successful"
        ) -> dict[str, Any]:
            if data is not None:
                entry.data = dict(data)
            return {"type": "abort", "reason": reason, "data": data}

    class AbortFlow(Exception):
        def __init__(self, reason: str) -> None:
            super().__init__(reason)
            self.reason = reason

    class OptionsFlow:
        def __init__(self) -> None:
            self.config_entry: Any = None

        def async_show_form(self, **kwargs: Any) -> dict[str, Any]:
            return {"type": "form", **kwargs}

        def async_create_entry(self, **kwargs: Any) -> dict[str, Any]:
            return {"type": "create_entry", **kwargs}

    class ConfigEntryState:
        SETUP_IN_PROGRESS = "setup_in_progress"
        LOADED = "loaded"

    ha_ce.ConfigEntry = ConfigEntry
    ha_ce.ConfigEntryState = ConfigEntryState
    ha_ce.ConfigFlow = ConfigFlow
    ha_ce.ConfigFlowResult = dict
    ha_ce.OptionsFlow = OptionsFlow

    # update_coordinator
    class UpdateFailed(HomeAssistantError):
        pass

    class UpdateFailedUnreachable(UpdateFailed):
        pass

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item: Any) -> Any:
            return cls

        def __init__(
            self,
            hass: Any,
            logger: Any,
            name: str,
            update_interval: Any = None,
            config_entry: Any = None,
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.name = name
            self.update_interval = update_interval
            self.data: Any = None
            self.refresh_count = 0

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

        async def async_request_refresh(self) -> None:
            self.refresh_count += 1
            self.data = await self._async_update_data()

        def async_set_updated_data(self, data: Any) -> None:
            self.data = data

        async def _async_update_data(self) -> Any:
            raise NotImplementedError

    class CoordinatorEntity:
        def __class_getitem__(cls, item: Any) -> Any:
            return cls

        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator
            self.hass = coordinator.hass

        def async_write_ha_state(self) -> None:
            return None

    ha_uc.DataUpdateCoordinator = DataUpdateCoordinator
    ha_uc.CoordinatorEntity = CoordinatorEntity
    ha_uc.UpdateFailed = UpdateFailed
    ha_uc.UpdateFailedUnreachable = UpdateFailedUnreachable

    # issue_registry
    class IssueSeverity:
        WARNING = "warning"
        ERROR = "error"

    def async_create_issue(
        hass: Any, domain: str, issue_id: str, **kwargs: Any
    ) -> None:
        hass.issues[(domain, issue_id)] = kwargs

    def async_delete_issue(hass: Any, domain: str, issue_id: str) -> None:
        hass.issues.pop((domain, issue_id), None)

    ha_ir.IssueSeverity = IssueSeverity
    ha_ir.async_create_issue = async_create_issue
    ha_ir.async_delete_issue = async_delete_issue

    # device_registry
    class DeviceEntryType:
        SERVICE = "service"

    class DeviceInfo(dict):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)

    ha_dr.DeviceEntryType = DeviceEntryType
    ha_dr.DeviceInfo = DeviceInfo
    ha_ep.AddEntitiesCallback = Any

    # selector
    class _Selector:
        def __init__(self, config: Any = None) -> None:
            self.config = config

        def __call__(self, value: Any) -> Any:
            return value

    @dataclass
    class _Cfg:
        type: Any = None
        options: Any = None
        mode: Any = None

    class TextSelectorType:
        URL = "url"
        PASSWORD = "password"

    class SelectSelectorMode:
        DROPDOWN = "dropdown"

    ha_sel.TextSelector = _Selector
    ha_sel.TextSelectorConfig = _Cfg
    ha_sel.TextSelectorType = TextSelectorType
    ha_sel.SelectSelector = _Selector
    ha_sel.SelectSelectorConfig = _Cfg
    ha_sel.SelectSelectorMode = SelectSelectorMode

    # entity platforms
    @dataclass(frozen=True, kw_only=True)
    class _EntityDesc:
        key: str
        translation_key: str | None = None
        icon: str | None = None
        device_class: Any = None
        state_class: Any = None
        native_unit_of_measurement: str | None = None
        suggested_display_precision: int | None = None
        entity_category: Any = None
        options: list[str] | None = None

    class SensorDeviceClass:
        TIMESTAMP = "timestamp"
        ENUM = "enum"
        DURATION = "duration"

    class SensorStateClass:
        MEASUREMENT = "measurement"
        TOTAL_INCREASING = "total_increasing"

    class BinarySensorDeviceClass:
        CONNECTIVITY = "connectivity"
        PROBLEM = "problem"

    ha_sensor.SensorDeviceClass = SensorDeviceClass
    ha_sensor.SensorStateClass = SensorStateClass
    ha_sensor.SensorEntityDescription = _EntityDesc
    ha_sensor.SensorEntity = type("SensorEntity", (), {})

    ha_bs.BinarySensorDeviceClass = BinarySensorDeviceClass
    ha_bs.BinarySensorEntityDescription = _EntityDesc
    ha_bs.BinarySensorEntity = type("BinarySensorEntity", (), {})

    ha_btn.ButtonEntityDescription = _EntityDesc
    ha_btn.ButtonEntity = type("ButtonEntity", (), {})

    ha_sw.SwitchEntityDescription = _EntityDesc
    ha_sw.SwitchEntity = type("SwitchEntity", (), {})

    # diagnostics
    def async_redact_data(data: Any, to_redact: set[str]) -> Any:
        if isinstance(data, dict):
            return {
                k: (
                    "**REDACTED**"
                    if k in to_redact
                    else async_redact_data(v, to_redact)
                )
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [async_redact_data(v, to_redact) for v in data]
        return data

    ha_diag.async_redact_data = async_redact_data

    # webhook
    def async_register(
        hass: Any, domain: str, name: str, webhook_id: str, handler: Any
    ) -> None:
        hass.webhooks[webhook_id] = handler

    def async_unregister(hass: Any, webhook_id: str) -> None:
        hass.webhooks.pop(webhook_id, None)

    ha_wh.async_register = async_register
    ha_wh.async_unregister = async_unregister

    ha.const = ha_const
    ha.core = ha_core
    ha.exceptions = ha_exc
    ha.config_entries = ha_ce
    ha.helpers = ha_helpers
    ha.components = ha_comp
