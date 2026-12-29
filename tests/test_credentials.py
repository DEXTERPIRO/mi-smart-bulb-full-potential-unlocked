"""Mock unit tests for CredentialStore (in-memory keyring) and SettingsStore."""

from pathlib import Path
import json
import pytest

from mi_ambient.services.credentials import (
    KEYRING_SERVICE,
    KEYRING_TOKEN_KEY,
    CredentialStore,
    validate_ip,
    validate_token,
)
from mi_ambient.services.settings import AppSettings, SettingsStore


class FakeKeyring:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, key: str) -> str | None:
        return self.data.get((service, key))

    def set_password(self, service: str, key: str, value: str) -> None:
        self.data[(service, key)] = value

    def delete_password(self, service: str, key: str) -> None:
        self.data.pop((service, key), None)


def test_validate_ip():
    assert validate_ip(" 192.168.0.55 ") == "192.168.0.55"
    with pytest.raises(ValueError):
        validate_ip("999.0.0.1")
    with pytest.raises(ValueError):
        validate_ip("not-an-ip")


def test_validate_token():
    assert validate_token("a1b2c3d4" * 4) is True
    assert validate_token("A1B2C3D4" * 4) is True
    assert validate_token("short") is False
    assert validate_token("g" * 32) is False


def test_credential_store_uses_fake_keyring():
    kr = FakeKeyring()
    store = CredentialStore(backend=kr)
    tok = "0123456789abcdef" * 2

    assert store.get_token() == ""
    store.set_token(tok)
    assert kr.data[(KEYRING_SERVICE, KEYRING_TOKEN_KEY)] == tok
    assert store.get_token() == tok

    with pytest.raises(ValueError):
        store.set_token("bad-token")

    store.delete_token()
    assert store.get_token() == ""


def test_settings_store_saves_only_non_secret_ip(tmp_path: Path):
    cfg_path = tmp_path / "settings.json"
    store = SettingsStore(path=cfg_path)
    store.save(AppSettings(bulb_ip="192.168.0.55"))

    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert raw["bulb_ip"] == "192.168.0.55"
    for key in raw:
        assert "token" not in key.lower()
        assert "secret" not in key.lower()
        assert "password" not in key.lower()
    assert store.load().bulb_ip == "192.168.0.55"
