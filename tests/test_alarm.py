"""MOCK unit tests for AlarmService, AlarmHttpServer, SunriseSchedule, and WakeTaskManager."""

from __future__ import annotations

from datetime import datetime
import http.client
import json
from pathlib import Path

import pytest

from mi_ambient.device.types import ConnectionStatus
from mi_ambient.services.alarm_http_server import AlarmHttpServer
from mi_ambient.services.alarm_service import (
    MIN_ALARM_FLASH_MS,
    AlarmConfig,
    AlarmService,
    compute_next_alarm_datetime,
    compute_sunrise_state,
)
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.credentials import KEYRING_ALARM_SECRET_KEY, KEYRING_SERVICE, CredentialStore
from mi_ambient.services.mode_coordinator import ActiveMode, ModeCoordinator
from mi_ambient.services.settings import AppSettings, SettingsStore
from mi_ambient.services.wake_task import WakeTaskManager, compute_wake_time_hhmm
from tests.test_bulb_controller import MockBulbAdapter, _wait_until
from tests.test_credentials import FakeKeyring


def _http_call(port: int, path: str, method: str = "GET", headers: dict[str, str] | None = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
    try:
        conn.request(method, path, headers=headers or {})
        resp = conn.getresponse()
        body = json.loads(resp.read().decode("utf-8"))
        return resp.status, body
    finally:
        conn.close()


def test_alarm_secret_stored_in_keyring_not_settings(tmp_path: Path):
    kr = FakeKeyring()
    creds = CredentialStore(backend=kr)
    secret = creds.ensure_alarm_secret()
    assert len(secret) >= 32
    assert kr.data[(KEYRING_SERVICE, KEYRING_ALARM_SECRET_KEY)] == secret
    assert creds.ensure_alarm_secret() == secret

    new_secret = creds.regenerate_alarm_secret()
    assert new_secret != secret
    assert creds.get_alarm_secret() == new_secret

    cfg = tmp_path / "settings.json"
    store = SettingsStore(path=cfg)
    store.save(AppSettings(bulb_ip="192.0.2.10", sunrise_enabled=True, sunrise_alarm_time="06:45"))
    raw = cfg.read_text(encoding="utf-8").lower()
    assert "secret" not in raw
    assert "token" not in raw
    assert new_secret.lower() not in raw


def test_alarm_http_auth_and_endpoints():
    state = {"active": False}
    secret = "test-random-secret-value-1234567890"
    server = AlarmHttpServer(
        get_secret=lambda: secret,
        on_start=lambda: (state.update(active=True) or True),
        on_stop=lambda: state.update(active=False),
        is_active=lambda: state["active"],
        host="127.0.0.1",
        port=0,
    )
    port = server.start()
    try:
        # Missing secret -> 401
        code, body = _http_call(port, "/ping", "GET")
        assert code == 401 and body["ok"] is False
        code, _ = _http_call(port, "/alarm/start", "POST")
        assert code == 401

        # Wrong secret -> 401
        code, _ = _http_call(port, "/alarm/start", "POST", {"X-Mi-Ambient-Secret": "wrong"})
        assert code == 401
        assert state["active"] is False

        # Valid X-Mi-Ambient-Secret -> 200
        code, body = _http_call(port, "/ping", "GET", {"X-Mi-Ambient-Secret": secret})
        assert code == 200 and body["ok"] is True

        code, body = _http_call(port, "/alarm/start", "POST", {"X-Mi-Ambient-Secret": secret})
        assert code == 200 and body["alarm_active"] is True
        assert state["active"] is True

        # Valid Authorization: Bearer -> 200
        code, body = _http_call(port, "/alarm/stop", "POST", {"Authorization": f"Bearer {secret}"})
        assert code == 200 and body["alarm_active"] is False
        assert state["active"] is False
    finally:
        server.stop()


def test_alarm_sequence_preempts_and_blocks_lower_priority_mock():
    adapter = MockBulbAdapter()
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)
    coord = ModeCoordinator()
    service = AlarmService(controller=controller, coordinator=coord)

    # Rejects unsafe < 500 ms flash speed by clamping to MIN_ALARM_FLASH_MS
    service.update_alarm_config(AlarmConfig(duration_s=10, flash_speed_ms=100, end_brightness=90))
    assert service.alarm_config.flash_speed_ms == MIN_ALARM_FLASH_MS

    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        assert coord.request_mode(ActiveMode.MUSIC_SYNC) is True
        assert service.start_alarm(source="mock test") is True
        assert coord.active_mode == ActiveMode.ALARM
        assert coord.request_mode(ActiveMode.SCREEN_SYNC) is False
        assert coord.request_mode(ActiveMode.MUSIC_SYNC) is False
        assert _wait_until(lambda: any(k == "rgb" for k, _ in adapter.commands), timeout=2.0)

        service.stop_alarm(settle_warm_white=True)
        assert service.is_active is False
        assert coord.active_mode == ActiveMode.NONE
    finally:
        service.stop_alarm(settle_warm_white=False)
        controller.stop()


def test_sunrise_math_and_wake_task_mock():
    ref = datetime(2026, 12, 29, 22, 0)
    next_dt = compute_next_alarm_datetime("07:00", now=ref)
    assert next_dt == datetime(2026, 12, 30, 7, 0)

    bri_0, ct_0 = compute_sunrise_state(0.0, 100, curve="smooth")
    bri_mid, ct_mid = compute_sunrise_state(0.5, 100, curve="smooth")
    bri_1, ct_1 = compute_sunrise_state(1.0, 100, curve="smooth")
    assert bri_0 == 1 and ct_0 == 1700
    assert 40 <= bri_mid <= 60 and ct_0 < ct_mid < ct_1
    assert bri_1 == 100 and ct_1 == 4500

    assert compute_wake_time_hhmm("07:00", sunrise_minutes=10, lead_minutes=2) == "06:48"

    ran_cmds: list[list[str]] = []

    def fake_runner(cmd: list[str]) -> tuple[int, str]:
        ran_cmds.append(cmd)
        return 0, "ok"

    mgr = WakeTaskManager(runner=fake_runner)
    wake_hhmm = mgr.enable_wake_task("07:00", sunrise_minutes=10, lead_minutes=2)
    assert wake_hhmm == "06:48"
    assert "-WakeToRun" in ran_cmds[0][-1]
    assert "06:48" in ran_cmds[0][-1]

    mgr.disable_wake_task()
    assert "Unregister-ScheduledTask" in ran_cmds[1][-1]
