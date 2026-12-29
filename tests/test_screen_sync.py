"""MOCK unit tests for ScreenSyncService and colour extraction (no real bulb/screen)."""

from __future__ import annotations

import time
import numpy as np

from mi_ambient.device.types import BulbState, ConnectionStatus, ProtocolLimits
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.screen_sync import (
    SCREEN_SYNC_PRESETS,
    SYNC_MODES,
    ScreenSyncConfig,
    ScreenSyncService,
    apply_sensitivity,
    compute_target_brightness,
    downsample_bgra_to_rgb,
    extract_average,
    extract_centre,
    extract_dominant,
    extract_multi_region,
    rgb_distance,
    smooth_rgb,
)
from tests.test_bulb_controller import MockBulbAdapter, _wait_until


class FakeCapturer:
    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame
        self.closed = False

    def grab_rgb(self, monitor_index: int) -> np.ndarray:
        return self.frame

    def close(self) -> None:
        self.closed = True


def test_downsample_bgra_to_rgb():
    # BGRA pure blue (B=255, G=0, R=0, A=255)
    bgra = np.zeros((200, 400, 4), dtype=np.uint8)
    bgra[:, :, 0] = 255
    bgra[:, :, 3] = 255
    rgb = downsample_bgra_to_rgb(bgra, max_w=64, max_h=36)
    assert rgb.shape[2] == 3
    assert tuple(rgb[0, 0]) == (0, 0, 255)


def test_all_four_extraction_modes():
    frame = np.zeros((40, 40, 3), dtype=np.uint8)
    # Fill edges red, centre green
    frame[:, :] = (255, 0, 0)
    frame[14:26, 14:26] = (0, 255, 0)

    avg = extract_average(frame)
    dom = extract_dominant(frame)
    ctr = extract_centre(frame)
    multi = extract_multi_region(frame)

    assert avg[0] > avg[1]
    assert dom == (255, 0, 0)
    assert ctr[1] > ctr[0]
    assert multi[0] > 0 and multi[1] > 0


def test_smoothing_sensitivity_brightness_and_threshold():
    boosted = apply_sensitivity((180, 120, 120), 2.0)
    assert boosted[0] == 180 and boosted[1] < 120

    sm = smooth_rgb((0, 0, 0), (100, 100, 100), smoothing=0.5)
    assert sm == (50, 50, 50)

    assert rgb_distance((0, 0, 0), (3, 4, 0)) == 5.0
    assert compute_target_brightness((255, 255, 255), 1.0) == 100
    assert compute_target_brightness((0, 0, 0), 1.0) == 1
    # Saturated blue and red should stay bright instead of collapsing to Rec.709 luma (7% / 21%)
    assert compute_target_brightness((0, 0, 255), 1.0) >= 75
    assert compute_target_brightness((255, 0, 0), 1.0) >= 80


def test_screen_sync_streams_music_mode_and_restores_state_mock():
    adapter = MockBulbAdapter()
    initial = BulbState(power=True, brightness=55, color_mode=2, rgb=(255, 255, 255), color_temp=3200)
    adapter.state = initial
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)

    blue_frame = np.zeros((20, 20, 3), dtype=np.uint8)
    blue_frame[:, :] = (20, 100, 255)
    capturer = FakeCapturer(blue_frame)

    service = ScreenSyncService(
        controller=controller,
        capturer_factory=lambda: capturer,
    )
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        service.start(ScreenSyncConfig(mode="average", update_hz=15, smoothing=0.0, change_threshold=0.0))
        assert _wait_until(lambda: adapter.music_starts >= 1 and len(adapter.stream_calls) >= 1, timeout=2.0)

        service.stop(restore_previous=True)
        assert _wait_until(lambda: not adapter.music_mode, timeout=2.0)
        assert _wait_until(lambda: adapter.state.color_mode == 2 and adapter.state.color_temp == 3200, timeout=2.0)
        assert adapter.state.brightness == 55
        assert adapter.music_exits >= 1
        assert capturer.closed is True
    finally:
        service.stop(restore_previous=False)
        controller.stop()


def test_screen_sync_skips_music_mode_when_not_supported_mock():
    limits = ProtocolLimits(music_mode_supported=False, music_mode_max_hz=1)
    adapter = MockBulbAdapter()
    controller = BulbController(adapter=adapter, limits=limits, poll_interval_s=60.0)
    frame = np.full((16, 16, 3), (255, 80, 0), dtype=np.uint8)
    service = ScreenSyncService(controller=controller, capturer_factory=lambda: FakeCapturer(frame))
    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        service.start(ScreenSyncConfig(mode="average", update_hz=10))
        assert _wait_until(lambda: len(adapter.commands) >= 1, timeout=2.0)
        time.sleep(0.1)
        assert adapter.music_starts == 0
    finally:
        service.stop(restore_previous=False)
        controller.stop()


def test_screen_sync_presets_within_limits():
    assert len(SCREEN_SYNC_PRESETS) == 5
    for p in SCREEN_SYNC_PRESETS:
        assert p.mode in SYNC_MODES
        assert 1 <= p.update_hz <= 20
        assert 0.0 <= p.smoothing <= 0.95
        assert 0.5 <= p.sensitivity <= 2.5
        assert 0.2 <= p.brightness_multiplier <= 2.0
        assert 0.0 <= p.change_threshold <= 40.0
