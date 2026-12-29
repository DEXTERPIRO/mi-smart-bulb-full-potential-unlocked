"""Windows Credential Manager storage for the miIO token via keyring."""

from __future__ import annotations

import ipaddress
import re
import secrets
from typing import Any

KEYRING_SERVICE = "MiAmbient"
KEYRING_TOKEN_KEY = "miio_token"
KEYRING_ALARM_SECRET_KEY = "alarm_http_secret"
TOKEN_RE = re.compile(r"^[0-9a-fA-F]{32}$")


def validate_ip(value: str) -> str:
    """Validate and normalize an IPv4 address string."""
    return str(ipaddress.IPv4Address(value.strip()))


def validate_token(value: str) -> bool:
    """Return True if value is a 32-character hexadecimal miIO token."""
    return bool(TOKEN_RE.match(value.strip()))


class CredentialStore:
    """Stores the miIO token in OS credential storage (never in config files or logs)."""

    def __init__(self, backend: Any | None = None, service_name: str = KEYRING_SERVICE) -> None:
        self._backend = backend
        self._service_name = service_name

    def _keyring(self) -> Any:
        if self._backend is not None:
            return self._backend
        import keyring

        return keyring

    def get_token(self) -> str:
        """Return stored miIO token or empty string if absent."""
        value = self._keyring().get_password(self._service_name, KEYRING_TOKEN_KEY)
        return value.strip() if isinstance(value, str) else ""

    def set_token(self, token: str) -> None:
        """Validate and save token in Windows Credential Manager (or delete if blank)."""
        cleaned = token.strip()
        if not cleaned:
            self.delete_token()
            return
        if not validate_token(cleaned):
            raise ValueError("miIO token must be exactly 32 hexadecimal characters.")
        self._keyring().set_password(self._service_name, KEYRING_TOKEN_KEY, cleaned)

    def delete_token(self) -> None:
        """Delete stored token if present."""
        kr = self._keyring()
        try:
            kr.delete_password(self._service_name, KEYRING_TOKEN_KEY)
        except Exception:
            # keyring raises PasswordDeleteError when nothing is stored; treat as already absent.
            pass

    def get_alarm_secret(self) -> str:
        """Return stored LAN alarm HTTP shared secret, or empty string if absent."""
        value = self._keyring().get_password(self._service_name, KEYRING_ALARM_SECRET_KEY)
        return value.strip() if isinstance(value, str) else ""

    def ensure_alarm_secret(self) -> str:
        """Return existing alarm secret or generate and store a new random secret in keyring."""
        existing = self.get_alarm_secret()
        if existing:
            return existing
        return self.regenerate_alarm_secret()

    def regenerate_alarm_secret(self) -> str:
        """Generate a fresh cryptographically random secret and store it in keyring."""
        secret = secrets.token_urlsafe(32)
        self._keyring().set_password(self._service_name, KEYRING_ALARM_SECRET_KEY, secret)
        return secret

    def delete_alarm_secret(self) -> None:
        """Delete stored alarm secret if present."""
        kr = self._keyring()
        try:
            kr.delete_password(self._service_name, KEYRING_ALARM_SECRET_KEY)
        except Exception:
            pass
