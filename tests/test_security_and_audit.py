"""Tests for ha-infisical security hardening (allowlists, fail-closed HMAC, replay guard)."""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import sys
import types
from pathlib import Path

import pytest


def _load_security_module():
    # Minimal HA exception stub when running standalone
    if "homeassistant.exceptions" not in sys.modules:
        ha = types.ModuleType("homeassistant")
        ha_exc = types.ModuleType("homeassistant.exceptions")

        class ServiceValidationError(Exception):
            """Stub."""

        ha_exc.ServiceValidationError = ServiceValidationError
        sys.modules.setdefault("homeassistant", ha)
        sys.modules["homeassistant.exceptions"] = ha_exc

    path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "infisical"
        / "security.py"
    )
    spec = importlib.util.spec_from_file_location("infisical_security", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


sec = _load_security_module()


def test_webhook_fail_closed_and_replay_guard():
    body = b'{"event":"secret.updated"}'
    assert sec.verify_signed_webhook_payload(body, None, "") is False
    assert sec.verify_signed_webhook_payload(body, "abc", "") is False
    assert sec.verify_signed_webhook_payload(body, None, "topsecret") is False

    ts = "1700000000"
    sig = hmac.new(b"topsecret", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    guard = sec.WebhookReplayGuard(max_skew_seconds=300)
    assert sec.verify_signed_webhook_payload(
        body, f"sha256={sig}", "topsecret", timestamp=ts, nonce="n1", replay_guard=guard, require_timestamp=True
    ) is False  # skewed relative to real now

    import time

    now_ts = str(int(time.time()))
    now_sig = hmac.new(b"topsecret", f"{now_ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert sec.verify_signed_webhook_payload(
        body, f"sha256={now_sig}", "topsecret", timestamp=now_ts, nonce="n1", replay_guard=guard, require_timestamp=True
    ) is True
    # Replay with same nonce rejected
    assert sec.verify_signed_webhook_payload(
        body, f"sha256={now_sig}", "topsecret", timestamp=now_ts, nonce="n1", replay_guard=guard, require_timestamp=True
    ) is False


def test_allowlists_and_traversal_guard():
    sec.validate_secret_key_allowed("api_key", "api_key,db_url")
    with pytest.raises(Exception):
        sec.validate_secret_key_allowed("forbidden", "api_key,db_url")

    sec.validate_entry_mapping_allowed("mcphub", "api_key", "mcphub,aegisbot", "api_key")
    with pytest.raises(Exception):
        sec.validate_entry_mapping_allowed("other", "api_key", "mcphub", "api_key")

    assert sec.validate_file_path_allowed("certs/client.pem", "certs/client.pem") == "certs/client.pem"
    with pytest.raises(Exception):
        sec.validate_file_path_allowed("../secrets.yaml", "")
    with pytest.raises(Exception):
        sec.validate_file_path_allowed("/etc/passwd", "")


def test_plaintext_leak_check():
    assert sec.contains_known_secret_value("log with supersecret123", ["supersecret123"]) is True
    assert sec.contains_known_secret_value("clean log line", ["supersecret123"]) is False
