"""Exceptions for the Infisical Home Assistant integration."""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError


class InfisicalError(HomeAssistantError):
    """Base exception for Infisical integration errors."""


class CannotConnect(InfisicalError):
    """Raised when the Infisical server cannot be reached."""


class InvalidAuth(InfisicalError):
    """Raised when authentication or authorization fails."""


class SecretNotFoundError(InfisicalError):
    """Raised when a requested secret does not exist."""


class SyncError(InfisicalError):
    """Raised when syncing secrets to disk or config entries fails."""
