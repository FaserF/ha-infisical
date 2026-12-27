"""Tests for ha-infisical unmanaged credential auto-detection and interactive RepairsFlow."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

if "infisical_sdk" not in sys.modules:
    _sdk = types.ModuleType("infisical_sdk")
    _sdk.APIError = type("APIError", (Exception,), {})
    _sdk.InfisicalError = type("InfisicalError", (Exception,), {})
    _sdk.InfisicalSDKClient = MagicMock
    sys.modules["infisical_sdk"] = _sdk
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.infisical.const import (
    CONF_AUTO_DETECT_UNMANAGED_SECRETS,
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_IGNORED_UNMANAGED_CREDENTIALS,
    CONF_UNMANAGED_SNOOZED_UNTIL,
    DOMAIN,
    ISSUE_HARDCODED_YAML_PREFIX,
    ISSUE_UNMANAGED_CREDENTIALS_PREFIX,
)
from custom_components.infisical.credential_scanner import (
    async_scan_unmanaged_credentials,
    should_run_auto_detect,
)
from custom_components.infisical.repairs_flow import (
    UnmanagedCredentialsRepairFlow,
    async_sync_unmanaged_credential_repairs,
)


@pytest.mark.asyncio
async def test_scan_detects_all_sources_without_leaking_values(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "secrets.yaml").write_text("MY_UNMANAGED: super-secret-xyz123\nMANAGED_KEY: ok\n", encoding="utf-8")
    (tmp_path / "configuration.yaml").write_text("demo:\n  api_key: hardcodedvalue987654321\n", encoding="utf-8")

    inf_entry = MockConfigEntry(domain=DOMAIN, title="Infisical", data={"secret_path": "/"}, options={})
    inf_entry.add_to_hass(hass)
    other = MockConfigEntry(domain="demo_svc", title="Demo", data={"api_key": "entry-secret-abc999"})
    other.add_to_hass(hass)

    report = await async_scan_unmanaged_credentials(
        hass, infisical_entry=inf_entry, remote_keys={"MANAGED_KEY"}
    )
    assert [i.field for i in report.secrets_yaml_items] == ["MY_UNMANAGED"]
    assert [i.field for i in report.config_entry_items] == ["api_key"]
    assert report.hardcoded_yaml_suspects == ["configuration.yaml:2"]

    await async_sync_unmanaged_credential_repairs(hass, inf_entry, {"MANAGED_KEY"})
    reg = ir.async_get(hass)
    issue = reg.async_get_issue(DOMAIN, f"{ISSUE_UNMANAGED_CREDENTIALS_PREFIX}{inf_entry.entry_id}")
    yaml_issue = reg.async_get_issue(DOMAIN, f"{ISSUE_HARDCODED_YAML_PREFIX}{inf_entry.entry_id}")
    assert issue is not None and issue.is_fixable is True
    assert yaml_issue is not None
    joined = str(issue.translation_placeholders) + str(yaml_issue.translation_placeholders)
    assert "super-secret-xyz123" not in joined
    assert "entry-secret-abc999" not in joined
    assert "hardcodedvalue987654321" not in joined


@pytest.mark.asyncio
async def test_repair_flow_sync_ignore_snooze(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "secrets.yaml").write_text("NEW_KEY: top-secret-val\n", encoding="utf-8")
    inf_entry = MockConfigEntry(domain=DOMAIN, title="Infisical", data={"secret_path": "/"}, options={})
    inf_entry.add_to_hass(hass)
    other = MockConfigEntry(domain="demo_svc", title="Demo", data={"token": "tok-val-12345"})
    other.add_to_hass(hass)

    coord = MagicMock()
    coord.data.remote_keys = set()
    coord.api.async_upsert_secret = AsyncMock()
    coord.async_sync_now = AsyncMock()
    inf_entry.runtime_data = coord
    hass.data.setdefault(DOMAIN, {})[inf_entry.entry_id] = coord

    # 1. sync_and_bind pushes both and maps config entry
    flow = UnmanagedCredentialsRepairFlow(inf_entry.entry_id)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["type"] == "form"
    ids = list(flow._items_by_id.keys())
    res = await flow.async_step_init({"selected_credentials": ids, "action": "sync_and_bind"})
    assert res["type"] == "create_entry"
    assert coord.api.async_upsert_secret.await_count == 2
    assert CONF_CONFIG_ENTRY_MAPPINGS in inf_entry.options

    # 2. ignore persists ID
    flow2 = UnmanagedCredentialsRepairFlow(inf_entry.entry_id)
    flow2.hass = hass
    await flow2.async_step_init()
    await flow2.async_step_init({"selected_credentials": ["secret:NEW_KEY"], "action": "ignore"})
    assert "secret:NEW_KEY" in inf_entry.options[CONF_IGNORED_UNMANAGED_CREDENTIALS]

    # 3. snooze_7d suppresses auto-detect
    flow3 = UnmanagedCredentialsRepairFlow(inf_entry.entry_id)
    flow3.hass = hass
    await flow3.async_step_init()
    await flow3.async_step_init({"selected_credentials": [], "action": "snooze_7d"})
    assert CONF_UNMANAGED_SNOOZED_UNTIL in inf_entry.options
    assert should_run_auto_detect(dict(inf_entry.options)) is False
    assert should_run_auto_detect({CONF_AUTO_DETECT_UNMANAGED_SECRETS: False}) is False
