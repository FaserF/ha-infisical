"""Repair flows for Home Assistant restart-required and unmanaged credential issues."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .const import ISSUE_UNMANAGED_CREDENTIALS_PREFIX
from .repairs_flow import UnmanagedCredentialsRepairFlow


class ConfirmRepairFlow(RepairsFlow):
    """Confirm restarting Home Assistant after an integration update."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        """Handle the first step of a fix flow."""
        return await self.async_step_confirm(user_input)

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> Any:
        """Confirm restarting Home Assistant."""
        if user_input is not None:
            await self.hass.services.async_call("homeassistant", "restart")
            return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="confirm")


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Dispatch fix flow for restart_required_* and unmanaged_credentials_detected_*."""
    del hass
    if issue_id.startswith(ISSUE_UNMANAGED_CREDENTIALS_PREFIX):
        entry_id = str(
            (data or {}).get("entry_id")
            or issue_id.removeprefix(ISSUE_UNMANAGED_CREDENTIALS_PREFIX)
        )
        return UnmanagedCredentialsRepairFlow(entry_id)
    return ConfirmRepairFlow()
