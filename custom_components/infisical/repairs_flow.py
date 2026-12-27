"""Interactive RepairsFlow for unmanaged credentials detected by ha-infisical."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_IGNORED_UNMANAGED_CREDENTIALS,
    CONF_SECRET_PATH,
    CONF_UNMANAGED_SNOOZED_UNTIL,
    DEFAULT_SECRET_PATH,
    DOMAIN,
    ISSUE_HARDCODED_YAML_PREFIX,
    ISSUE_UNMANAGED_CREDENTIALS_PREFIX,
)
from .credential_scanner import (
    UnmanagedCredentialItem,
    async_scan_unmanaged_credentials,
    resolve_credential_value,
    should_run_auto_detect,
)

_LOGGER = logging.getLogger(__name__)


def _parse_mappings_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [dict(x) for x in raw if isinstance(x, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [dict(x) for x in parsed if isinstance(x, dict)]
        except ValueError:
            pass
    return []


class UnmanagedCredentialsRepairFlow(RepairsFlow):
    """Multi-choice repair flow: sync_and_bind, sync_only, ignore, or snooze_7d."""

    def __init__(self, entry_id: str) -> None:
        super().__init__()
        self._entry_id = entry_id
        self._items_by_id: dict[str, UnmanagedCredentialItem] = {}

    def _get_entry_and_coord(self) -> tuple[Any | None, Any | None]:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return None, None
        coord = getattr(entry, "runtime_data", None) or self.hass.data.get(DOMAIN, {}).get(
            entry.entry_id
        )
        return entry, coord

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        entry, coord = self._get_entry_and_coord()
        if entry is None or coord is None:
            return self.async_abort(reason="entry_not_found")

        if user_input is not None:
            return await self._async_apply_action(entry, coord, user_input)

        remote_keys = set(getattr(coord.data, "remote_keys", set()) or ())
        report = await async_scan_unmanaged_credentials(
            self.hass, infisical_entry=entry, remote_keys=remote_keys
        )
        self._items_by_id = {item.item_id: item for item in report.all_items}
        if not self._items_by_id:
            ir.async_delete_issue(
                self.hass, DOMAIN, f"{ISSUE_UNMANAGED_CREDENTIALS_PREFIX}{entry.entry_id}"
            )
            return self.async_create_entry(title="", data={})

        cred_options = [
            SelectOptionDict(value=item.item_id, label=item.label)
            for item in report.all_items
        ]
        schema = vol.Schema(
            {
                vol.Required(
                    "selected_credentials",
                    default=[item.item_id for item in report.all_items],
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=cred_options,
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Required("action", default="sync_and_bind"): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value="sync_and_bind",
                                label="Sync to Infisical & bind config entry mappings",
                            ),
                            SelectOptionDict(
                                value="sync_only",
                                label="Sync to Infisical only (keep local unmanaged)",
                            ),
                            SelectOptionDict(
                                value="ignore",
                                label="Ignore selected credentials permanently",
                            ),
                            SelectOptionDict(
                                value="snooze_7d",
                                label="Snooze alert for 7 days",
                            ),
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={"count": str(len(report.all_items))},
        )

    async def _async_apply_action(
        self, entry: Any, coord: Any, user_input: dict[str, Any]
    ) -> Any:
        action = str(user_input.get("action") or "snooze_7d")
        selected_ids = [str(x) for x in (user_input.get("selected_credentials") or [])]
        new_opts = dict(entry.options or {})

        if action == "snooze_7d":
            new_opts[CONF_UNMANAGED_SNOOZED_UNTIL] = (
                datetime.now(UTC) + timedelta(days=7)
            ).isoformat()
            self.hass.config_entries.async_update_entry(entry, options=new_opts)
            ir.async_delete_issue(
                self.hass, DOMAIN, f"{ISSUE_UNMANAGED_CREDENTIALS_PREFIX}{entry.entry_id}"
            )
            return self.async_create_entry(title="", data={})

        if action == "ignore":
            ignored = list(new_opts.get(CONF_IGNORED_UNMANAGED_CREDENTIALS) or [])
            for item_id in selected_ids:
                if item_id not in ignored:
                    ignored.append(item_id)
            new_opts[CONF_IGNORED_UNMANAGED_CREDENTIALS] = ignored
            self.hass.config_entries.async_update_entry(entry, options=new_opts)
            ir.async_delete_issue(
                self.hass, DOMAIN, f"{ISSUE_UNMANAGED_CREDENTIALS_PREFIX}{entry.entry_id}"
            )
            return self.async_create_entry(title="", data={})

        secret_path = str(entry.data.get(CONF_SECRET_PATH) or DEFAULT_SECRET_PATH)
        mappings = _parse_mappings_list(new_opts.get(CONF_CONFIG_ENTRY_MAPPINGS))
        existing_pairs = {
            (str(m.get("entry_id") or ""), str(m.get("field") or "")) for m in mappings
        }
        pushed = 0
        for item_id in selected_ids:
            item = self._items_by_id.get(item_id)
            if item is None:
                continue
            val = await self.hass.async_add_executor_job(
                resolve_credential_value, self.hass, item
            )
            if not val:
                continue
            try:
                await coord.api.async_upsert_secret(
                    key=item.secret_key,
                    value=val,
                    path=secret_path,
                )
                pushed += 1
            except Exception as err:
                _LOGGER.warning("Failed pushing key %s to Infisical: %s", item.secret_key, type(err).__name__)
                continue
            if action == "sync_and_bind" and item.source == "config_entry":
                pair = (item.entry_id, item.field)
                if pair not in existing_pairs:
                    mappings.append(
                        {
                            "entry_id": item.entry_id,
                            "domain": item.entry_domain,
                            "field": item.field,
                            "secret_key": item.secret_key,
                        }
                    )
                    existing_pairs.add(pair)

        if action == "sync_and_bind":
            new_opts[CONF_CONFIG_ENTRY_MAPPINGS] = json.dumps(mappings)
            self.hass.config_entries.async_update_entry(entry, options=new_opts)
        if pushed > 0 and hasattr(coord, "async_sync_now"):
            await coord.async_sync_now(dry_run=False)
        ir.async_delete_issue(
            self.hass, DOMAIN, f"{ISSUE_UNMANAGED_CREDENTIALS_PREFIX}{entry.entry_id}"
        )
        return self.async_create_entry(title="", data={})


async def async_sync_unmanaged_credential_repairs(
    hass: HomeAssistant, entry: Any, remote_keys: set[str]
) -> None:
    """Create or clear value-free Repairs for unmanaged credentials & YAML suspects."""
    opts = dict(entry.options or {})
    unmanaged_id = f"{ISSUE_UNMANAGED_CREDENTIALS_PREFIX}{entry.entry_id}"
    yaml_id = f"{ISSUE_HARDCODED_YAML_PREFIX}{entry.entry_id}"
    if not should_run_auto_detect(opts):
        ir.async_delete_issue(hass, DOMAIN, unmanaged_id)
        ir.async_delete_issue(hass, DOMAIN, yaml_id)
        return
    report = await async_scan_unmanaged_credentials(
        hass, infisical_entry=entry, remote_keys=remote_keys
    )
    if report.has_unmanaged:
        ir.async_create_issue(
            hass,
            DOMAIN,
            unmanaged_id,
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unmanaged_credentials_detected",
            data={"entry_id": entry.entry_id},
            translation_placeholders={
                "count": str(len(report.all_items)),
                "labels": ", ".join(i.label for i in report.all_items[:10]),
            },
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, unmanaged_id)

    if report.hardcoded_yaml_suspects:
        ir.async_create_issue(
            hass,
            DOMAIN,
            yaml_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="hardcoded_yaml_credentials",
            translation_placeholders={
                "count": str(len(report.hardcoded_yaml_suspects)),
                "locations": ", ".join(report.hardcoded_yaml_suspects[:10]),
            },
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, yaml_id)
