"""Real-time PC screen colour synchronization service.

Uses low-resolution capture (mss + NumPy downsampling) and routes every update
through BulbController (music mode verified up to 20 Hz in COMPATIBILITY.md).
Stopping sync exits music mode and restores the previous light state.
"""

from __future__ import annotations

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

SYNC_MODES: tuple[str, ...] = ("average", "dominant", "centre", "multi-region")


@dataclass(frozen=True)
class MonitorInfo:
    index: int  # mss monitor index (1-based for physical monitors)
    name: str
    width: int
    height: int
    left: int
    top: int


@dataclass
class ScreenSyncConfig:
    monitor_index: int = 1
    mode: str = "average"
    update_hz: int = 10  # Default 10 Hz; COMPATIBILITY.md confirmed 2–20 Hz in music mode
    smoothing: float = 0.45  # 0.0 (instant) .. 0.95 (very smooth)
    sensitivity: float = 1.2  # saturation boost factor (0.5 .. 2.5)
    brightness_multiplier: float = 1.0  # 0.2 .. 2.0
    change_threshold: float = 6.0  # minimum RGB Euclidean delta to send an update


@dataclass(frozen=True)
class ScreenSyncPreset:
    name: str
    description: str
    mode: str
    update_hz: int
    smoothing: float
    sensitivity: float
    brightness_multiplier: float
    change_threshold: float


SCREEN_SYNC_PRESETS: tuple[ScreenSyncPreset, ...] = (
    ScreenSyncPreset(
        name="Balanced",
        description="Multi-region, smooth and natural for everyday use.",
        mode="multi-region",
        update_hz=10,
        smoothing=0.45,
        sensitivity=1.20,
        brightness_multiplier=1.00,
        change_threshold=6.0,
    ),
    ScreenSyncPreset(
        name="Cinema",
        description="Dominant colour, softer brightness, gentle transitions.",
        mode="dominant",
        update_hz=8,
        smoothing=0.65,
        sensitivity=1.15,
        brightness_multiplier=0.75,
        change_threshold=8.0,
    ),
    ScreenSyncPreset(
        name="Gaming",
        description="Fast centre-screen response with punchy colour.",
        mode="centre",
        update_hz=18,
        smoothing=0.20,
        sensitivity=1.45,
        brightness_multiplier=1.15,
        change_threshold=4.0,
    ),
    ScreenSyncPreset(
        name="Vivid",
        description="High saturation and brighter output for music videos.",
        mode="dominant",
        update_hz=12,
        smoothing=0.35,
        sensitivity=1.65,
        brightness_multiplier=1.25,
        change_threshold=5.0,
    ),
    ScreenSyncPreset(
        name="Subtle",
        description="Calm, dimmer average glow (closest to the softer feel).",
        mode="average",
        update_hz=6,
        smoothing=0.80,
        sensitivity=0.95,
        brightness_multiplier=0.60,
        change_threshold=10.0,
    ),
)


def list_monitors() -> list[MonitorInfo]:
    """Return available physical monitors using mss."""
    import mss

    result: list[MonitorInfo] = []
    with mss.mss() as sct:
        for idx in range(1, len(sct.monitors)):
            mon = sct.monitors[idx]
            primary = " (Primary)" if idx == 1 else ""
            result.append(
                MonitorInfo(
                    index=idx,
                    name=f"Monitor {idx} — {mon['width']}×{mon['height']}{primary}",
                    width=int(mon["width"]),
                    height=int(mon["height"]),
                    left=int(mon["left"]),
                    top=int(mon["top"]),
                )
            )
    return result


def downsample_bgra_to_rgb(bgra: np.ndarray, max_w: int = 64, max_h: int = 36) -> np.ndarray:
    """Fast strided downsample of a BGRA uint8 image to small RGB uint8 array."""
    h, w = bgra.shape[:2]
    step_y = max(1, h // max_h)
    step_x = max(1, w // max_w)
    small = bgra[::step_y, ::step_x, :3]
    return small[:, :, ::-1].copy()  # BGR -> RGB


def extract_average(rgb_frame: np.ndarray) -> tuple[int, int, int]:
    """Mean RGB across the entire frame."""
    mean = rgb_frame.reshape(-1, 3).mean(axis=0)
    return clamp_rgb((int(round(mean[0])), int(round(mean[1])), int(round(mean[2]))))


def extract_dominant(rgb_frame: np.ndarray) -> tuple[int, int, int]:
    """Quantized histogram peak ignoring near-black letterbox pixels when possible."""
    pixels = rgb_frame.reshape(-1, 3)
    # Ignore very dark pixels if enough bright pixels exist.
    luma = pixels.max(axis=1)
    lit = pixels[luma > 18]
    sample = lit if len(lit) >= max(8, len(pixels) // 10) else pixels

    # Quantize to 16 bins per channel (4096 buckets).
    bins = (sample >> 4).astype(np.int32)
    keys = (bins[:, 0] << 8) | (bins[:, 1] << 4) | bins[:, 2]
    unique, counts = np.unique(keys, return_counts=True)
    peak_key = int(unique[int(np.argmax(counts))])
    mask = keys == peak_key
    mean = sample[mask].mean(axis=0)
    return clamp_rgb((int(round(mean[0])), int(round(mean[1])), int(round(mean[2]))))


def extract_centre(rgb_frame: np.ndarray) -> tuple[int, int, int]:
    """Average RGB of the central 35% region."""
    h, w = rgb_frame.shape[:2]
    y0, y1 = int(h * 0.325), max(int(h * 0.325) + 1, int(h * 0.675))
    x0, x1 = int(w * 0.325), max(int(w * 0.325) + 1, int(w * 0.675))
    return extract_average(rgb_frame[y0:y1, x0:x1])


def extract_multi_region(rgb_frame: np.ndarray) -> tuple[int, int, int]:
    """Weighted average of centre + 4 edge regions (reduces letterbox bias)."""
    h, w = rgb_frame.shape[:2]
    rh = max(1, h // 4)
    rw = max(1, w // 4)
    regions = (
        (rgb_frame[rh : h - rh, rw : w - rw] if h > 2 * rh and w > 2 * rw else rgb_frame, 2.0),  # centre
        (rgb_frame[:rh, :], 1.0),  # top
        (rgb_frame[h - rh :, :], 1.0),  # bottom
        (rgb_frame[:, :rw], 1.2),  # left
        (rgb_frame[:, w - rw :], 1.2),  # right
    )
    acc = np.zeros(3, dtype=np.float64)
    total_w = 0.0
    for region, weight in regions:
        if region.size == 0:
            continue
        acc += region.reshape(-1, 3).mean(axis=0) * weight
        total_w += weight
    mean = acc / max(1e-6, total_w)
    return clamp_rgb((int(round(mean[0])), int(round(mean[1])), int(round(mean[2]))))


def extract_color(rgb_frame: np.ndarray, mode: str) -> tuple[int, int, int]:
    if mode == "dominant":
        return extract_dominant(rgb_frame)
    if mode == "centre":
        return extract_centre(rgb_frame)
    if mode == "multi-region":
        return extract_multi_region(rgb_frame)
    return extract_average(rgb_frame)


def apply_sensitivity(rgb: tuple[int, int, int], sensitivity: float) -> tuple[int, int, int]:
    """Boost or soften colour saturation using HSV space."""
    r, g, b = clamp_rgb(rgb)
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    s_adj = max(0.0, min(1.0, s * max(0.1, float(sensitivity))))
    nr, ng, nb = colorsys.hsv_to_rgb(h, s_adj, v)
    return clamp_rgb((int(round(nr * 255.0)), int(round(ng * 255.0)), int(round(nb * 255.0))))


def smooth_rgb(
    prev_rgb: tuple[int, int, int] | None,
    target_rgb: tuple[int, int, int],
    smoothing: float,
) -> tuple[int, int, int]:
    """Exponential moving average between previous and target RGB."""
    if prev_rgb is None:
        return clamp_rgb(target_rgb)
    alpha = max(0.05, 1.0 - max(0.0, min(0.95, float(smoothing))))
    return clamp_rgb(
        (
            int(round(prev_rgb[0] + (target_rgb[0] - prev_rgb[0]) * alpha)),
            int(round(prev_rgb[1] + (target_rgb[1] - prev_rgb[1]) * alpha)),
            int(round(prev_rgb[2] + (target_rgb[2] - prev_rgb[2]) * alpha)),
        )
    )


def rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def compute_target_brightness(rgb: tuple[int, int, int], multiplier: float) -> int:
    """Map colour energy * multiplier to bulb brightness (1..100%).

    Uses mostly HSV value (max channel) rather than pure Rec.709 luma so saturated
    blue/red scenes stay vivid instead of collapsing to 7–21% brightness.
    """
    r, g, b = clamp_rgb(rgb)
    if (r, g, b) == (0, 0, 0):
        return TESTED_LIMITS.min_brightness
    luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    value = max(r, g, b) / 255.0
    energy = 0.75 * value + 0.25 * luma
    lifted = energy ** 0.7
    scaled = lifted * 100.0 * max(0.1, float(multiplier))
    return max(TESTED_LIMITS.min_brightness, min(TESTED_LIMITS.max_brightness, int(round(scaled))))


class FrameCapturer(Protocol):
    def grab_rgb(self, monitor_index: int) -> np.ndarray: ...
    def close(self) -> None: ...


class MssFrameCapturer:
    """Low-resolution screen capturer backed by mss (thread-local handle)."""

    def __init__(self) -> None:
        import mss

        self._sct = mss.mss()

    def grab_rgb(self, monitor_index: int) -> np.ndarray:
        idx = monitor_index
        if idx < 1 or idx >= len(self._sct.monitors):
            idx = 1
        raw = np.asarray(self._sct.grab(self._sct.monitors[idx]), dtype=np.uint8)
        return downsample_bgra_to_rgb(raw)

    def close(self) -> None:
        try:
            self._sct.close()
        except Exception:
            pass


SampleCallback = Callable[[tuple[int, int, int], int], None]
SyncStatusCallback = Callable[[bool, str], None]


class ScreenSyncService:
    """Runs screen capture on a daemon thread and streams updates via BulbController."""

    def __init__(
        self,
        controller: BulbController,
        capturer_factory: Callable[[], FrameCapturer] = MssFrameCapturer,
        on_sample: SampleCallback | None = None,
        on_status: SyncStatusCallback | None = None,
    ) -> None:
        self._controller = controller
        self._capturer_factory = capturer_factory
        self._on_sample = on_sample
        self._on_status = on_status

        self._lock = threading.Lock()
        self._config = ScreenSyncConfig()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def config(self) -> ScreenSyncConfig:
        with self._lock:
            return ScreenSyncConfig(**self._config.__dict__)

    def update_config(self, config: ScreenSyncConfig) -> None:
        max_hz = (
            self._controller.limits.music_mode_max_hz
            if self._controller.limits.music_mode_supported
            else 1
        )
        clamped_hz = max(1, min(max_hz, int(config.update_hz)))
        safe_mode = config.mode if config.mode in SYNC_MODES else "average"
        with self._lock:
            self._config = ScreenSyncConfig(
                monitor_index=int(config.monitor_index),
                mode=safe_mode,
                update_hz=clamped_hz,
                smoothing=max(0.0, min(0.95, float(config.smoothing))),
                sensitivity=max(0.5, min(2.5, float(config.sensitivity))),
                brightness_multiplier=max(0.2, min(2.0, float(config.brightness_multiplier))),
                change_threshold=max(0.0, min(60.0, float(config.change_threshold))),
            )
            running = self._running
        if running:
            self._controller.set_stream_rate(clamped_hz)

    def start(self, config: ScreenSyncConfig | None = None) -> None:
        if config is not None:
            self.update_config(config)
        with self._lock:
            if self._running:
                return
            self._running = True
            self._stop_event.clear()
            cfg = ScreenSyncConfig(**self._config.__dict__)
            self._thread = threading.Thread(
                target=self._run_loop,
                name="ScreenSyncWorker",
                daemon=True,
            )
            self._thread.start()

        self._controller.begin_stream(max_hz=cfg.update_hz)
        self._emit_status(True, f"Screen sync running ({cfg.mode}, {cfg.update_hz} Hz).")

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
        self._emit_status(False, "Screen sync stopped.")

    def _emit_status(self, running: bool, message: str) -> None:
        cb = self._on_status
        if cb is not None:
            try:
                cb(running, message)
            except Exception as exc:
                logger.exception("ScreenSync on_status failed: %s", exc)

    def _emit_sample(self, rgb: tuple[int, int, int], brightness: int) -> None:
        cb = self._on_sample
        if cb is not None:
            try:
                cb(rgb, brightness)
            except Exception as exc:
                logger.exception("ScreenSync on_sample failed: %s", exc)

    def _run_loop(self) -> None:
        capturer: FrameCapturer | None = None
        smoothed: tuple[int, int, int] | None = None
        last_sent_rgb: tuple[int, int, int] | None = None
        last_sent_bri: int | None = None

        try:
            capturer = self._capturer_factory()
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                cfg = self.config
                interval_s = 1.0 / max(1, cfg.update_hz)
                duration_ms = max(40, int(interval_s * 850))

                if self._controller.is_released:
                    break

                frame = capturer.grab_rgb(cfg.monitor_index)
                raw_rgb = extract_color(frame, cfg.mode)
                boosted = apply_sensitivity(raw_rgb, cfg.sensitivity)
                smoothed = smooth_rgb(smoothed, boosted, cfg.smoothing)
                bri = compute_target_brightness(smoothed, cfg.brightness_multiplier)

                changed = (
                    last_sent_rgb is None
                    or rgb_distance(smoothed, last_sent_rgb) >= cfg.change_threshold
                    or (last_sent_bri is None or abs(bri - last_sent_bri) >= 3)
                )
                if changed:
                    self._controller.stream_frame(smoothed, bri, duration_ms=duration_ms)
                    last_sent_rgb = smoothed
                    last_sent_bri = bri
                    self._emit_sample(smoothed, bri)

                elapsed = time.perf_counter() - t0
                sleep_for = max(0.0, interval_s - elapsed)
                if sleep_for > 0:
                    self._stop_event.wait(timeout=sleep_for)
        except Exception as exc:
            logger.exception("Screen sync loop failed: %s", exc)
            self._emit_status(False, f"Screen sync error: {exc}")
        finally:
            if capturer is not None:
                capturer.close()
            with self._lock:
                self._running = False
                self._thread = None
