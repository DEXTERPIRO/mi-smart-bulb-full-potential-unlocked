"""MOCK unit tests for MusicSyncService, FFT band analysis, and beat detection."""

from __future__ import annotations

import numpy as np

from mi_ambient.device.types import BulbState, ConnectionStatus
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.music_sync import (
    MUSIC_MODES,
    AudioBands,
    BeatDetector,
    MusicLightMapper,
    MusicSyncConfig,
    MusicSyncService,
    compute_fft_bands,
)
from tests.test_bulb_controller import MockBulbAdapter, _wait_until


def _sine_wave(freq_hz: float, sample_rate: int = 48000, frames: int = 1024, amp: float = 0.5) -> np.ndarray:
    t = np.arange(frames, dtype=np.float32) / float(sample_rate)
    return (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)


def test_fft_separates_bass_mid_treble():
    bass_sig = _sine_wave(80.0)
    mid_sig = _sine_wave(800.0)
    treble_sig = _sine_wave(5000.0)

    b_bands = compute_fft_bands(bass_sig, 48000)
    m_bands = compute_fft_bands(mid_sig, 48000)
    t_bands = compute_fft_bands(treble_sig, 48000)

    assert b_bands.bass > b_bands.mid and b_bands.bass > b_bands.treble
    assert m_bands.mid > m_bands.bass and m_bands.mid > m_bands.treble
    assert t_bands.treble > t_bands.bass and t_bands.treble > t_bands.mid


def test_beat_detector_triggers_on_spike_and_respects_cooldown():
    det = BeatDetector()
    t = 0.0
    for _ in range(10):
        assert det.update(0.10, t) is False
        t += 0.05
    # Strong bass spike triggers a beat
    assert det.update(0.80, t) is True
    # Immediately after, cooldown suppresses duplicate trigger
    assert det.update(0.85, t + 0.05) is False


def test_disco_mode_steps_neon_colours_at_safe_rate():
    mapper = MusicLightMapper()
    loud = AudioBands(bass=0.85, mid=0.7, treble=0.6, rms=0.8, centroid_norm=0.5)
    cfg = MusicSyncConfig(mode="disco", sensitivity=1.5, speed_hz=18)

    f1 = mapper.map_bands(loud, cfg, now_s=0.0)
    f2 = mapper.map_bands(loud, cfg, now_s=0.2)  # within 0.5 s safety cap
    f3 = mapper.map_bands(loud, cfg, now_s=0.75)  # past 0.5 s safety cap -> new neon colour

    assert f1.brightness == 100
    assert f3.rgb != f1.rgb
    assert f3.duration_ms == 35
    assert f2.duration_ms == 75


def test_all_four_modes_and_silence_settle():
    mapper = MusicLightMapper()
    loud = AudioBands(bass=0.8, mid=0.5, treble=0.4, rms=0.7, centroid_norm=0.5)
    for mode in MUSIC_MODES:
        frame = mapper.map_bands(loud, MusicSyncConfig(mode=mode, sensitivity=1.2, speed_hz=12), now_s=1.0)
        assert 1 <= frame.brightness <= 100
        assert all(0 <= c <= 255 for c in frame.rgb)

    # Silence should settle downward toward low ambient brightness
    silent = AudioBands(0.0, 0.0, 0.0, 0.0, 0.0)
    last_bri = 100
    for i in range(40):
        frame = mapper.map_bands(silent, MusicSyncConfig(mode="bass"), now_s=2.0 + i * 0.05)
        last_bri = frame.brightness
    assert last_bri <= 20


class FakeAudioSource:
    def __init__(self, chunk: np.ndarray, sr: int = 48000) -> None:
        self._chunk = chunk
        self._sr = sr
        self.closed = False

    @property
    def sample_rate(self) -> int:
        return self._sr

    def read_chunk(self, num_frames: int) -> np.ndarray:
        return self._chunk

    def close(self) -> None:
        self.closed = True


def test_music_sync_streams_and_restores_state_mock():
    adapter = MockBulbAdapter()
    adapter.state = BulbState(power=True, brightness=70, color_mode=2, rgb=(255, 255, 255), color_temp=4000)
    controller = BulbController(adapter=adapter, poll_interval_s=60.0)
    source = FakeAudioSource(_sine_wave(90.0))
    service = MusicSyncService(controller=controller, source_factory=lambda: source)

    try:
        controller.configure_and_connect("192.0.2.10")
        assert _wait_until(lambda: controller.status == ConnectionStatus.ONLINE)

        service.start(MusicSyncConfig(mode="bass", sensitivity=1.4, speed_hz=15))
        assert _wait_until(lambda: adapter.music_starts >= 1 and len(adapter.stream_calls) >= 1, timeout=2.0)

        service.stop(restore_previous=True)
        assert _wait_until(lambda: not adapter.music_mode, timeout=2.0)
        assert _wait_until(lambda: adapter.state.color_mode == 2 and adapter.state.color_temp == 4000, timeout=2.0)
        assert adapter.state.brightness == 70
        assert source.closed is True
    finally:
        service.stop(restore_previous=False)
        controller.stop()
