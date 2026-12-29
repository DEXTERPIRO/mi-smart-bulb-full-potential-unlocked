"""MOCK unit tests for BulbController using MockBulbAdapter.

These tests verify controller logic in isolation against a mock bulb — they do
NOT test the physical Mi LED Smart Color Bulb.
"""

from __future__ import annotations

import threading
import time
import pytest

from mi_ambient.device.types import (
    TESTED_LIMITS,
    BulbConnectionError,
    BulbState,
    ColorFlowSpec,
    ConnectionStatus,
    hex_to_rgb,
    rgb_to_hex,
)
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.effects import get_effect_by_name
from mi_ambient.services.presets import Preset
from mi_ambient.services.rate_limiter import TokenBucketRateLimiter


class MockBulbAdapter:
    """In-memory mock bulb adapter for unit tests (MOCK ONLY)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.connected = False
        self.music_mode = False
        self.fail_connect_times = 0
        self.fail_next_cmd = False
        self.state = BulbState(power=True, brightness=80, color_mode=2, rgb=(255, 255, 255), color_temp=4000)
        self.commands: list[tuple[str, object]] = []
        self.music_exits = 0
        self.music_starts = 0
        self.stream_calls: list[tuple[tuple[int, int, int], int, int]] = []
        self.flow_starts: list[str] = []
        self.flow_stops = 0
        self.disconnects = 0
        self.connect_calls = 0

    @property
    def is_connected(self) -> bool:
        with self.lock:
            return self.connected

    @property
    def in_music_mode(self) -> bool:
        with self.lock:
            return self.music_mode

    def connect(self, ip: str, token: str | None = None) -> BulbState:
        with self.lock:
            self.connect_calls += 1
            if self.fail_connect_times > 0:
                self.fail_connect_times -= 1
                self.connected = False
                raise BulbConnectionError("Mock bulb offline")
            self.connected = True
            return self.state

    def disconnect(self) -> None:
        with self.lock:
            self.disconnects += 1
            self.connected = False

    def exit_music_mode(self) -> None:
        with self.lock:
            self.music_exits += 1
            self.music_mode = False

    def start_music_mode(self) -> None:
        with self.lock:
            self._maybe_fail()
            self.music_starts += 1
            self.music_mode = True

    def stream_rgb_brightness(self, rgb: tuple[int, int, int], brightness: int, duration_ms: int) -> None:
        with self.lock:
            self._maybe_fail()
            self.stream_calls.append((rgb, brightness, duration_ms))
            s = self.state
            self.state = BulbState(True, brightness, 1, rgb, s.color_temp, self.music_mode)

    def get_state(self) -> BulbState:
        with self.lock:
            if not self.connected:
                raise BulbConnectionError("Mock disconnected")
            return self.state

    def _maybe_fail(self) -> None:
        if self.fail_next_cmd:
            self.fail_next_cmd = False
            self.connected = False
            raise BulbConnectionError("Mock connection dropped")

    def set_power(self, on: bool) -> None:
        with self.lock:
            self._maybe_fail()
            self.commands.append(("power", on))
            s = self.state
            self.state = BulbState(on, s.brightness, s.color_mode, s.rgb, s.color_temp, s.music_mode)

    def set_rgb(self, rgb: tuple[int, int, int]) -> None:
        with self.lock:
            self._maybe_fail()
            self.commands.append(("rgb", rgb))
            s = self.state
            self.state = BulbState(s.power, s.brightness, 1, rgb, s.color_temp, s.music_mode)

    def set_brightness(self, level: int) -> None:
        with self.lock:
            self._maybe_fail()
            self.commands.append(("brightness", level))
            s = self.state
            self.state = BulbState(s.power, level, s.color_mode, s.rgb, s.color_temp, s.music_mode)

    def set_color_temp(self, kelvin: int) -> None:
        with self.lock:
            self._maybe_fail()
            self.commands.append(("color_temp", kelvin))
            s = self.state
            self.state = BulbState(s.power, s.brightness, 2, s.rgb, kelvin, s.music_mode)

    def start_flow(self, flow: ColorFlowSpec) -> None:
        with self.lock:
            self._maybe_fail()
            self.flow_starts.append(flow.name)
            s = self.state
            self.state = BulbState(True, s.brightness, s.color_mode, s.rgb, s.color_temp, s.music_mode, True, flow.name)

    def stop_flow(self) -> None:
        with self.lock:
            self._maybe_fail()
            self.flow_stops += 1
            s = self.state
            self.state = BulbState(s.power, s.brightness, s.color_mode, s.rgb, s.color_temp, s.music_mode, False, "")


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_color_hex_helpers():
    assert rgb_to_hex((255, 102, 0)) == "#FF6600"
    assert hex_to_rgb("#ff6600") == (255, 102, 0)
    assert hex_to_rgb("00FFAA") == (0, 255, 170)
    with pytest.raises(ValueError):
        hex_to_rgb("#123")


def test_connect_clamping_and_controls_mock():
    adapter = MockBulbAdapter()
    statuses: list[ConnectionStatus] = []
    states: list[BulbState] = []

    controller = BulbController(
        adapter=adapter,
        limits=TESTED_LIMITS,
        poll_interval_s=60.0,
        on_status=lambda st, _msg: statuses.append(st),
        on_state=lambda s: states.append(s),
    )
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        controller.set_power(False)
        controller.set_rgb((300, -5, 128))
        controller.set_brightness(0)  # clamped to 1
        controller.set_color_temp(1000)  # clamped to 1700
        assert _wait_until(lambda: len(adapter.commands) == 4)

        assert ("power", False) in adapter.commands
        assert ("rgb", (255, 0, 128)) in adapter.commands
        assert ("brightness", TESTED_LIMITS.min_brightness) in adapter.commands
        assert ("color_temp", TESTED_LIMITS.min_color_temp) in adapter.commands

        controller.set_color_temp(9000)  # clamped to 6500
        controller.set_brightness(150)  # clamped to 100
        assert _wait_until(lambda: len(adapter.commands) == 6)
        assert ("color_temp", TESTED_LIMITS.max_color_temp) in adapter.commands
        assert ("brightness", TESTED_LIMITS.max_brightness) in adapter.commands
        assert ConnectionStatus.ONLINE in statuses
        assert len(states) >= 1
    finally:
        controller.stop()


def test_latest_value_wins_coalescing_mock():
    adapter = MockBulbAdapter()
    # Very slow rate limiter so rapid updates coalesce in _pending before worker pulls them
    limiter = TokenBucketRateLimiter(max_per_minute=30, burst=1)
    controller = BulbController(adapter=adapter, rate_limiter=limiter, poll_interval_s=60.0)
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        # Drain burst token with first brightness command
        controller.set_brightness(10)
        assert _wait_until(lambda: len(adapter.commands) == 1)

        # Enqueue many updates while limiter is waiting; only latest (95) should survive
        for val in (20, 30, 40, 50, 95):
            controller.set_brightness(val)

        assert _wait_until(lambda: len(adapter.commands) == 2, timeout=3.0)
        assert adapter.commands == [("brightness", 10), ("brightness", 95)]
    finally:
        controller.stop()


def test_auto_reconnect_after_drop_mock():
    adapter = MockBulbAdapter()
    controller = BulbController(
        adapter=adapter,
        poll_interval_s=60.0,
        reconnect_initial_s=0.05,
        reconnect_max_s=0.2,
    )
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        # Simulate Wi-Fi drop on next command, then bulb unavailable for 1 reconnect attempt
        adapter.fail_next_cmd = True
        adapter.fail_connect_times = 1
        controller.set_power(True)

        assert _wait_until(lambda: adapter.connect_calls >= 3, timeout=3.0)
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE, timeout=3.0)
    finally:
        controller.stop()


def test_release_exits_music_mode_and_blocks_commands_mock():
    adapter = MockBulbAdapter()
    adapter.music_mode = True
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        controller.release()
        assert _wait_until(lambda: controller.status == ConnectionStatus.RELEASED)
        assert adapter.music_exits >= 1
        assert not adapter.is_connected

        # Commands sent while released must be ignored
        controller.set_power(False)
        controller.set_rgb((255, 0, 0))
        controller.set_brightness(50)
        time.sleep(0.15)
        assert adapter.commands == []

        # Resume reconnects and accepts commands again
        controller.resume()
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)
        controller.set_power(False)
        assert _wait_until(lambda: ("power", False) in adapter.commands)
    finally:
        controller.stop()


def test_stop_exits_music_mode_mock():
    adapter = MockBulbAdapter()
    adapter.music_mode = True
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)
    controller.configure_and_connect("192.0.2.10")
    assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

    controller.stop()
    assert adapter.music_exits >= 1
    assert not adapter.is_connected


def test_effects_and_release_stops_flow_mock():
    adapter = MockBulbAdapter()
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        controller.start_effect(get_effect_by_name("Breathing"))
        assert _wait_until(lambda: adapter.flow_starts == ["Breathing"])
        assert controller.state.flowing is True

        controller.release()
        assert _wait_until(lambda: controller.status == ConnectionStatus.RELEASED)
        assert adapter.flow_stops >= 1
    finally:
        controller.stop()


def test_apply_preset_mock():
    adapter = MockBulbAdapter()
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        preset = Preset(id=1, name="Sunset", mode="rgb", brightness=65, color_temp=2700, rgb=(255, 107, 53))
        controller.apply_preset(preset)
        assert _wait_until(lambda: len(adapter.commands) == 3)
        assert ("power", True) in adapter.commands
        assert ("brightness", 65) in adapter.commands
        assert ("rgb", (255, 107, 53)) in adapter.commands
    finally:
        controller.stop()
