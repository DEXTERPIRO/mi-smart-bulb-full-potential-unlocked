"""Application entry point for Mi Ambient (Phase 3)."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from mi_ambient.device.types import TESTED_LIMITS
from mi_ambient.device.yeelight_adapter import YeelightLanAdapter
from mi_ambient.services.autostart import AutoStartManager
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.credentials import CredentialStore
from mi_ambient.services.presets import PresetStore
from mi_ambient.services.settings import SettingsStore
from mi_ambient.ui.main_window import MainWindow
from mi_ambient.ui.single_instance import SingleInstanceGuard


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Mi Ambient")
    app.setQuitOnLastWindowClosed(False)

    guard = SingleInstanceGuard()
    if not guard.try_acquire():
        return 0

    settings_store = SettingsStore()
    credential_store = CredentialStore()
    preset_store = PresetStore()
    autostart_manager = AutoStartManager()
    adapter = YeelightLanAdapter(limits=TESTED_LIMITS)

    window: MainWindow | None = None

    def on_status(status, message):
        if window is not None:
            window.bridge.status_changed.emit(status, message)

    def on_state(state):
        if window is not None:
            window.bridge.state_changed.emit(state)

    controller = BulbController(
        adapter=adapter,
        limits=TESTED_LIMITS,
        on_status=on_status,
        on_state=on_state,
    )
    window = MainWindow(
        controller=controller,
        settings_store=settings_store,
        credential_store=credential_store,
        preset_store=preset_store,
        autostart_manager=autostart_manager,
        enable_tray=True,
    )
    guard.activate_requested.connect(window.show_and_raise)
    window.show()

    try:
        return app.exec()
    finally:
        controller.stop(timeout=3.0)
        guard.close()


if __name__ == "__main__":
    raise SystemExit(main())
