"""Windows 'Start with Windows' helper using HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""

from __future__ import annotations

import sys
from typing import Protocol

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "MiAmbient"


class RegistryBackend(Protocol):
    def get_value(self, name: str) -> str | None: ...
    def set_value(self, name: str, value: str) -> None: ...
    def delete_value(self, name: str) -> None: ...


class WinRegBackend:
    """Real Windows per-user Run key backend."""

    def get_value(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, name)
                return str(value)
        except OSError:
            return None

    def set_value(self, name: str, value: str) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete_value(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except OSError:
            pass


def default_launch_command() -> str:
    """Build the command string used when Windows starts the app at sign-in."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{sys.executable}" -m mi_ambient.app'


class AutoStartManager:
    """Manages per-user Start with Windows registration."""

    def __init__(self, backend: RegistryBackend | None = None, value_name: str = APP_VALUE_NAME) -> None:
        self._backend = backend if backend is not None else (WinRegBackend() if sys.platform == "win32" else None)
        self._value_name = value_name

    @property
    def is_supported(self) -> bool:
        return self._backend is not None

    def is_enabled(self) -> bool:
        if self._backend is None:
            return False
        return bool(self._backend.get_value(self._value_name))

    def set_enabled(self, enabled: bool, command: str | None = None) -> None:
        if self._backend is None:
            raise RuntimeError("Start with Windows is only supported on Windows.")
        if enabled:
            self._backend.set_value(self._value_name, command or default_launch_command())
        else:
            self._backend.delete_value(self._value_name)
