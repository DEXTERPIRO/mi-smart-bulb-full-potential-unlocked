"""Real-time music synchronization using WASAPI loopback (PyAudioWPatch) and NumPy FFT.

Modes:
- bass: warm bass-reactive intensity & hue shift
- beat: vibrant colour step on detected beat onset with gentle decay
- frequency: maps bass -> R, mid -> G, treble -> B
- ambience: smooth ambient colour blend driven by overall energy & spectral balance

Settles smoothly to a calm low glow when audio stops. Exits music mode and restores
the previous bulb state when stopped.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import colorsys
import logging
import math
import threading
import time
from typing import Callable, Protocol

import numpy as np

from mi_ambient.device.types import TESTED_LIMITS, clamp_rgb
from mi_ambient.services.bulb_controller import BulbController

logger = logging.getLogger(__name__)

MUSIC_MODES: tuple[str, ...] = ("disco", "bass", "beat", "frequency", "ambience")

DISCO_PALETTE: tuple[tuple[int, int, int], ...] = (
    (255, 0, 128),    # hot magenta
    (0, 220, 255),    # electric cyan
    (255, 190, 0),    # gold
    (128, 0, 255),    # neon purple
    (0, 255, 90),     # acid lime
    (255, 40, 20),    # fiery red-orange
    (30, 80, 255),    # royal blue
)

BEAT_PALETTE: tuple[tuple[int, int, int], ...] = (
    (255, 20, 90),
    (20, 140, 255),
    (255, 180, 0),
    (160, 40, 255),
    (0, 240, 130),
    (255, 40, 210),
)


@dataclass(frozen=True)
class AudioBands:
    """Normalized FFT band energies in [0.0, 1.0]."""

    bass: float
    mid: float
    treble: float
    rms: float
    centroid_norm: float  # 0.0 (dark/bass-heavy) .. 1.0 (bright/treble-heavy)


@dataclass
class MusicSyncConfig:
    mode: str = "disco"
    sensitivity: float = 1.45  # 0.5 .. 2.5
    speed_hz: int = 15  # 2 .. 20 Hz (capped by COMPATIBILITY.md music_mode_max_hz)


@dataclass(frozen=True)
class MusicFrame:
    rgb: tuple[int, int, int]
    brightness: int
    bands: AudioBands
    beat: bool
    duration_ms: int = 60


def compute_fft_bands(samples: np.ndarray, sample_rate: int) -> AudioBands:
    """Compute normalized bass/mid/treble energies and spectral centroid from mono float32 audio."""
    if samples.size == 0 or sample_rate <= 0:
        return AudioBands(0.0, 0.0, 0.0, 0.0, 0.0)

    mono = np.asarray(samples, dtype=np.float32).reshape(-1)
    rms = float(np.sqrt(np.mean(mono * mono)))
    if rms < 1e-4:
        return AudioBands(0.0, 0.0, 0.0, 0.0, 0.0)

    window = np.hanning(len(mono))
    spectrum = np.abs(np.fft.rfft(mono * window))
    freqs = np.fft.rfftfreq(len(mono), d=1.0 / float(sample_rate))
    # Normalize magnitude relative to window length
    norm = max(1.0, float(np.sum(window)) * 0.5)
    mag = spectrum / norm

    def band_energy(low_hz: float, high_hz: float, gain: float) -> float:
        mask = (freqs >= low_hz) & (freqs < high_hz)
        if not np.any(mask):
            return 0.0
        raw = float(np.mean(mag[mask])) * gain
        return max(0.0, min(1.0, math.sqrt(max(0.0, raw))))

    bass = band_energy(20.0, 250.0, 14.0)
    mid = band_energy(250.0, 2000.0, 28.0)
    treble = band_energy(2000.0, 12000.0, 60.0)

    total_mag = float(np.sum(mag))
    if total_mag > 1e-6:
        centroid = float(np.sum(freqs * mag) / total_mag)
        centroid_norm = max(0.0, min(1.0, centroid / 4500.0))
    else:
        centroid_norm = 0.0

    return AudioBands(bass=bass, mid=mid, treble=treble, rms=min(1.0, rms * 6.0), centroid_norm=centroid_norm)


class BeatDetector:
    """Lightweight bass-onset beat detector with moving baseline and cooldown."""

    def __init__(self, history_len: int = 20, threshold_ratio: float = 1.25, cooldown_s: float = 0.50) -> None:
        self._history: deque[float] = deque(maxlen=history_len)
        self._threshold_ratio = threshold_ratio
        self._cooldown_s = cooldown_s
        self._last_beat_t = -10.0

    def update(self, bass_energy: float, now_s: float) -> bool:
        avg = (sum(self._history) / len(self._history)) if self._history else 0.0
        is_beat = (
            len(self._history) >= 5
            and bass_energy > 0.14
            and bass_energy > avg * self._threshold_ratio
            and (now_s - self._last_beat_t) >= self._cooldown_s
        )
        self._history.append(bass_energy)
        if is_beat:
            self._last_beat_t = now_s
        return is_beat


class MusicLightMapper:
    """Stateful mapper turning FFT audio bands into RGB + brightness frames."""

    def __init__(self) -> None:
        self._detector = BeatDetector(cooldown_s=0.50)  # <= 2 big flashes/sec safety cap
        self._beat_index = 0
        self._beat_flash = 0.0
        self._disco_index = 0
        self._disco_last_step_t = -10.0
        self._ambience_hue = 0.58
        self._prev_rgb: tuple[float, float, float] | None = None
        self._prev_bri: float = 20.0
        self._silent_since: float | None = None

    def map_bands(self, bands: AudioBands, cfg: MusicSyncConfig, now_s: float) -> MusicFrame:
        sens = max(0.5, min(2.5, cfg.sensitivity))
        scaled_bass = min(1.0, bands.bass * sens)
        scaled_mid = min(1.0, bands.mid * sens)
        scaled_treble = min(1.0, bands.treble * sens)
        scaled_rms = min(1.0, bands.rms * sens)

        # Silence handling: settle gently to a calm warm low glow
        if scaled_rms < 0.03 and scaled_bass < 0.05:
            if self._silent_since is None:
                self._silent_since = now_s
            settle_rgb = (180, 140, 100)
            settle_bri = 12.0
            rgb = self._lerp_rgb(settle_rgb, 0.10)
            self._prev_bri += (settle_bri - self._prev_bri) * 0.10
            return MusicFrame(
                rgb=rgb,
                brightness=max(TESTED_LIMITS.min_brightness, int(round(self._prev_bri))),
                bands=bands,
                beat=False,
                duration_ms=220,
            )

        self._silent_since = None
        beat = self._detector.update(scaled_bass, now_s)
        duration_ms = 60

        if cfg.mode == "disco":
            # Step boldly through high-contrast neon colours on beats or steady energetic rhythm
            # Capped at >= 0.50 s per big flash jump (<= 2 flashes/sec)
            step_interval = max(0.50, 1.0 - 0.02 * cfg.speed_hz)
            rhythm_step = (scaled_rms > 0.22) and ((now_s - self._disco_last_step_t) >= step_interval)
            if beat or rhythm_step:
                self._disco_index = (self._disco_index + 1) % len(DISCO_PALETTE)
                self._disco_last_step_t = now_s
                self._beat_flash = 1.0
            else:
                self._beat_flash = max(0.0, self._beat_flash * 0.68)

            target_rgb = DISCO_PALETTE[self._disco_index]
            # Crisp club contrast: drops low between beats, punches to 100% on hits
            energy = max(scaled_bass, scaled_mid * 0.85, scaled_treble * 0.75)
            target_bri = 100.0 if (beat or rhythm_step) else (10.0 + 68.0 * max(self._beat_flash * 0.75, energy * 0.65))
            alpha = 1.0 if (beat or rhythm_step) else 0.42
            duration_ms = 35 if (beat or rhythm_step) else 75
        elif cfg.mode == "beat":
            if beat:
                self._beat_index = (self._beat_index + 1) % len(BEAT_PALETTE)
                self._beat_flash = 1.0
            else:
                self._beat_flash = max(0.0, self._beat_flash * 0.72)
            target_rgb = BEAT_PALETTE[self._beat_index]
            target_bri = 10.0 + 90.0 * max(self._beat_flash, scaled_rms * 0.45)
            alpha = 0.95 if beat else 0.35
            duration_ms = 40 if beat else 80
        elif cfg.mode == "frequency":
            r = int(round(min(1.0, scaled_bass * 1.25) * 255))
            g = int(round(min(1.0, scaled_mid * 1.25) * 255))
            b = int(round(min(1.0, scaled_treble * 1.25) * 255))
            if r + g + b < 24:
                r, g, b = (40, 60, 120)
            target_rgb = (r, g, b)
            target_bri = 14.0 + 86.0 * max(scaled_rms, max(scaled_bass, scaled_mid, scaled_treble) * 0.90)
            alpha = 0.60
            duration_ms = 55
        elif cfg.mode == "ambience":
            # Gently drift hue toward spectral balance
            target_hue = 0.62 - 0.52 * bands.centroid_norm  # cool blue (bass) -> warm amber (bright)
            self._ambience_hue += (target_hue - self._ambience_hue) * 0.08
            r_f, g_f, b_f = colorsys.hsv_to_rgb(self._ambience_hue % 1.0, 0.78, 1.0)
            target_rgb = (int(round(r_f * 255)), int(round(g_f * 255)), int(round(b_f * 255)))
            target_bri = 20.0 + 75.0 * scaled_rms
            alpha = 0.14
            duration_ms = 240
        else:  # "bass"
            # Wide energetic sweep: deep purple/blue -> magenta -> fiery red -> bright gold
            hue = (0.72 + 0.38 * scaled_bass + 0.12 * scaled_treble) % 1.0
            r_f, g_f, b_f = colorsys.hsv_to_rgb(hue, 0.96, 1.0)
            target_rgb = (int(round(r_f * 255)), int(round(g_f * 255)), int(round(b_f * 255)))
            target_bri = 10.0 + 90.0 * (scaled_bass ** 0.75)
            alpha = 0.68
            duration_ms = 45

        speed_scale = max(0.35, min(1.0, cfg.speed_hz / 15.0))
        eff_alpha = 1.0 if alpha >= 0.99 else min(0.95, max(0.08, alpha * (0.55 + 0.6 * speed_scale)))
        rgb = self._lerp_rgb(target_rgb, eff_alpha)
        self._prev_bri += (target_bri - self._prev_bri) * eff_alpha
        bri = max(TESTED_LIMITS.min_brightness, min(TESTED_LIMITS.max_brightness, int(round(self._prev_bri))))
        return MusicFrame(rgb=rgb, brightness=bri, bands=bands, beat=beat, duration_ms=duration_ms)

    def _lerp_rgb(self, target: tuple[int, int, int], alpha: float) -> tuple[int, int, int]:
        if self._prev_rgb is None:
            self._prev_rgb = (float(target[0]), float(target[1]), float(target[2]))
        else:
            pr, pg, pb = self._prev_rgb
            self._prev_rgb = (
                pr + (target[0] - pr) * alpha,
                pg + (target[1] - pg) * alpha,
                pb + (target[2] - pb) * alpha,
            )
        return clamp_rgb(
            (int(round(self._prev_rgb[0])), int(round(self._prev_rgb[1])), int(round(self._prev_rgb[2])))
        )


class AudioCaptureSource(Protocol):
    @property
    def sample_rate(self) -> int: ...
    def read_chunk(self, num_frames: int) -> np.ndarray: ...
    def close(self) -> None: ...


class WasapiLoopbackSource:
    """Windows system audio capture via PyAudioWPatch WASAPI loopback."""

    def __init__(self, chunk_frames: int = 1024) -> None:
        import pyaudiowpatch as pyaudio  # type: ignore[import-untyped]

        self._pa = pyaudio.PyAudio()
        try:
            wasapi_info = self._pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_speakers = self._pa.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
            loopback = None
            if default_speakers.get("isLoopbackDevice"):
                loopback = default_speakers
            else:
                for dev in self._pa.get_loopback_device_info_generator():
                    if default_speakers["name"] in dev["name"]:
                        loopback = dev
                        break
            if loopback is None:
                # Fallback to first available loopback device
                for dev in self._pa.get_loopback_device_info_generator():
                    loopback = dev
                    break
            if loopback is None:
                raise RuntimeError("No WASAPI loopback audio device found on this PC.")

            self._channels = max(1, int(loopback["maxInputChannels"]))
            self._sample_rate = int(loopback["defaultSampleRate"])
            self._stream = self._pa.open(
                format=pyaudio.paFloat32,
                channels=self._channels,
                rate=self._sample_rate,
                input=True,
                input_device_index=int(loopback["index"]),
                frames_per_buffer=chunk_frames,
            )
        except Exception:
            self._pa.terminate()
            raise

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    def read_chunk(self, num_frames: int) -> np.ndarray:
        raw = self._stream.read(num_frames, exception_on_overflow=False)
        data = np.frombuffer(raw, dtype=np.float32)
        if self._channels > 1 and data.size >= self._channels:
            data = data.reshape(-1, self._channels).mean(axis=1)
        return data

    def close(self) -> None:
        try:
            if hasattr(self, "_stream") and self._stream is not None:
                self._stream.stop_stream()
                self._stream.close()
        except Exception:
            pass
        try:
            self._pa.terminate()
        except Exception:
            pass


MusicFrameCallback = Callable[[MusicFrame], None]
MusicStatusCallback = Callable[[bool, str], None]


class MusicSyncService:
    """Background WASAPI loopback + FFT analyser streaming updates through BulbController."""

    def __init__(
        self,
        controller: BulbController,
        source_factory: Callable[[], AudioCaptureSource] = WasapiLoopbackSource,
        on_frame: MusicFrameCallback | None = None,
        on_status: MusicStatusCallback | None = None,
    ) -> None:
        self._controller = controller
        self._source_factory = source_factory
        self._on_frame = on_frame
        self._on_status = on_status

        self._lock = threading.Lock()
        self._config = MusicSyncConfig()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def config(self) -> MusicSyncConfig:
        with self._lock:
            return MusicSyncConfig(**self._config.__dict__)

    def update_config(self, config: MusicSyncConfig) -> None:
        max_hz = (
            self._controller.limits.music_mode_max_hz
            if self._controller.limits.music_mode_supported
            else 1
        )
        safe_mode = config.mode if config.mode in MUSIC_MODES else "bass"
        clamped_hz = max(1, min(max_hz, int(config.speed_hz)))
        with self._lock:
            self._config = MusicSyncConfig(
                mode=safe_mode,
                sensitivity=max(0.5, min(2.5, float(config.sensitivity))),
                speed_hz=clamped_hz,
            )
            running = self._running
        if running:
            self._controller.set_stream_rate(clamped_hz)

    def start(self, config: MusicSyncConfig | None = None) -> None:
        if config is not None:
            self.update_config(config)
        with self._lock:
            if self._running:
                return
            self._running = True
            self._stop_event.clear()
            cfg = MusicSyncConfig(**self._config.__dict__)
            self._thread = threading.Thread(
                target=self._run_loop,
                name="MusicSyncWorker",
                daemon=True,
            )
            self._thread.start()

        self._controller.begin_stream(max_hz=cfg.speed_hz)
        self._emit_status(True, f"Music sync running ({cfg.mode}, {cfg.speed_hz} Hz).")

    def stop(self, restore_previous: bool = True, timeout: float = 2.0) -> None:
        with self._lock:
            if not self._running and self._thread is None:
                return
            self._stop_event.set()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            self._running = False
            self._thread = None
        self._controller.end_stream(restore_previous=restore_previous)
        self._emit_status(False, "Music sync stopped.")

    def _emit_status(self, running: bool, message: str) -> None:
        cb = self._on_status
        if cb is not None:
            try:
                cb(running, message)
            except Exception as exc:
                logger.exception("MusicSync on_status failed: %s", exc)

    def _emit_frame(self, frame: MusicFrame) -> None:
        cb = self._on_frame
        if cb is not None:
            try:
                cb(frame)
            except Exception as exc:
                logger.exception("MusicSync on_frame failed: %s", exc)

    def _run_loop(self) -> None:
        source: AudioCaptureSource | None = None
        mapper = MusicLightMapper()
        last_ui_emit = 0.0

        try:
            source = self._source_factory()
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                cfg = self.config
                interval_s = 1.0 / max(1, cfg.speed_hz)
                duration_ms = max(40, int(interval_s * 850))

                if self._controller.is_released:
                    break

                samples = source.read_chunk(1024)
                bands = compute_fft_bands(samples, source.sample_rate)
                frame = mapper.map_bands(bands, cfg, t0)
                self._controller.stream_frame(frame.rgb, frame.brightness, duration_ms=frame.duration_ms)

                if (t0 - last_ui_emit) >= 0.06:
                    self._emit_frame(frame)
                    last_ui_emit = t0

                elapsed = time.perf_counter() - t0
                sleep_for = max(0.0, interval_s - elapsed)
                if sleep_for > 0:
                    self._stop_event.wait(timeout=sleep_for)
        except Exception as exc:
            logger.exception("Music sync loop failed: %s", exc)
            self._emit_status(False, f"Music sync error: {exc}")
        finally:
            if source is not None:
                source.close()
            with self._lock:
                self._running = False
                self._thread = None
