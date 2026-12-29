"""Mock unit tests for AutoStartManager using an in-memory registry backend."""

from mi_ambient.services.autostart import APP_VALUE_NAME, AutoStartManager


class FakeRegistry:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get_value(self, name: str) -> str | None:
        return self.values.get(name)

    def set_value(self, name: str, value: str) -> None:
        self.values[name] = value

    def delete_value(self, name: str) -> None:
        self.values.pop(name, None)


def test_autostart_enable_disable_mock():
    reg = FakeRegistry()
    mgr = AutoStartManager(backend=reg)

    assert mgr.is_supported is True
    assert mgr.is_enabled() is False

    mgr.set_enabled(True, command='"C:\\Python\\python.exe" -m mi_ambient.app')
    assert mgr.is_enabled() is True
    assert APP_VALUE_NAME in reg.values

    mgr.set_enabled(False)
    assert mgr.is_enabled() is False
    assert APP_VALUE_NAME not in reg.values
