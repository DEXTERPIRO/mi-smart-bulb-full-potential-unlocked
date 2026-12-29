"""Alarm sequence and gradual sunrise scheduler for Mi Ambient.

Implements PLAN.md sections 9 and 10:
- Alarm has top priority via ModeCoordinator (preempts screen/music sync & effects).
- Sequence: turn ON -> multicolour flashing (<= 2 flashes/sec) with gradually
  increasing brightness -> bright white after configured duration.
- Sunrise mode: gradually warms colour temperature (1700 K -> 4500 K) and ramps
  brightness (1% -> end brightness) before the configured alarm time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import threading
import time
from typing import Callable

from mi_ambient.device.types import TESTED_LIMITS
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.mode_coordinator import ActiveMode, ModeCoordinator

logger = logging.getLogger(__name__)

MIN_ALARM_FLASH_MS = 500  # Safety cap: <= 2 flashes/sec

DEFAULT_ALARM_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 60, 40),
    (255, 180, 0),
    (40, 140, 255),
    (255, 40, 180),
)


@dataclass(frozen=True)
class AlarmConfig:
    duration_s: int = 60
    flash_speed_ms: int = 650  # >= 500 ms (<= 2 flashes/sec)
    end_brightness: int = 100
    colors: tuple[tuple[int, int, int], ...] = DEFAULT_ALARM_COLORS


@dataclass(frozen=True)
class SunriseSchedule:
    enabled: bool = False
    alarm_time_hhmm: str = "07:00"
    sunrise_minutes: int = 10
    trigger_alarm_at_end: bool = True
    curve: str = "smooth"  # "linear" | "smooth"
    end_brightness: int = 100


def parse_hhmm(value: str) -> tuple[int, int]:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time {value!r} (expected HH:MM).")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid time {value!r} (hours 0–23, minutes 0–59).")
    return hour, minute


def compute_next_alarm_datetime(alarm_time_hhmm: str, now: datetime | None = None) -> datetime:
    """Return the next local datetime matching HH:MM strictly after now."""
    ref = now or datetime.now()
    hour, minute = parse_hhmm(alarm_time_hhmm)
    candidate = ref.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= ref:
        candidate += timedelta(days=1)
    return candidate


def compute_sunrise_progress(progress: float, curve: str = "smooth") -> float:
    """Map linear progress [0.0, 1.0] through linear or smoothstep curve."""
    p = max(0.0, min(1.0, float(progress)))
    if curve == "smooth":
        return p * p * (3.0 - 2.0 * p)
    return p


def compute_sunrise_state(progress: float, end_brightness: int, curve: str = "smooth") -> tuple[int, int]:
    """Return (brightness_pct, color_temp_kelvin) for a sunrise progress fraction."""
    curved = compute_sunrise_progress(progress, curve=curve)
    min_bri = TESTED_LIMITS.min_brightness
    max_bri = max(min_bri, min(TESTED_LIMITS.max_brightness, int(end_brightness)))
    bri = int(round(min_bri + (max_bri - min_bri) * curved))
    ct_start = TESTED_LIMITS.min_color_temp  # 1700 K
    ct_end = 4500
    ct = int(round(ct_start + (ct_end - ct_start) * curved))
    return bri, ct


AlarmStatusCallback = Callable[[bool, str], None]


class AlarmService:
    """Runs alarm sequences and sunrise scheduling on background daemon threads."""

    def __init__(
        self,
        controller: BulbController,
        coordinator: ModeCoordinator,
        on_status: AlarmStatusCallback | None = None,
        clock_fn: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._controller = controller
        self._coordinator = coordinator
        self._on_status = on_status
        self._clock = clock_fn
        self._now = now_fn

        self._lock = threading.Lock()
        self._alarm_config = AlarmConfig()
        self._schedule = SunriseSchedule()
        self._active = False
        self._phase = "idle"  # "idle" | "sunrise" | "alarm" | "white"
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None

        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        self._last_triggered_date: str = ""

        self._coordinator.register_stop_handler(ActiveMode.ALARM, self.stop_alarm)

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def phase(self) -> str:
        with self._lock:
            return self._phase

    @property
    def alarm_config(self) -> AlarmConfig:
        with self._lock:
            return self._alarm_config

    @property
    def schedule(self) -> SunriseSchedule:
        with self._lock:
            return self._schedule

    def update_alarm_config(self, config: AlarmConfig) -> None:
        safe_speed = max(MIN_ALARM_FLASH_MS, int(config.flash_speed_ms))
        safe_dur = max(10, min(600, int(config.duration_s)))
        safe_bri = max(10, min(100, int(config.end_brightness)))
        colors = config.colors or DEFAULT_ALARM_COLORS
        with self._lock:
            self._alarm_config = AlarmConfig(
                duration_s=safe_dur,
                flash_speed_ms=safe_speed,
                end_brightness=safe_bri,
                colors=colors,
            )

    def update_schedule(self, schedule: SunriseSchedule) -> None:
        # Validate HH:MM early
        parse_hhmm(schedule.alarm_time_hhmm)
        with self._lock:
            self._schedule = schedule
            self._last_triggered_date = ""

    def start_scheduler(self) -> None:
        with self._lock:
            if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
                return
            self._scheduler_stop.clear()
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop,
                name="SunriseScheduler",
                daemon=True,
            )
            self._scheduler_thread.start()

    def stop_scheduler(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._scheduler_stop.set()
            thread = self._scheduler_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            self._scheduler_thread = None

    def start_alarm(self, source: str = "manual") -> bool:
        """Start the top-priority alarm sequence (preempts screen/music sync & effects)."""
        if self._controller.is_released:
            self._emit_status(False, "Cannot start alarm while bulb is released.")
            return False

        self._coordinator.request_mode(ActiveMode.ALARM)
        self._stop_worker_only()

        with self._lock:
            self._active = True
            self._phase = "alarm"
            self._stop_event.clear()
            cfg = self._alarm_config
            self._worker_thread = threading.Thread(
                target=self._run_alarm_sequence,
                args=(cfg, source),
                name="AlarmSequenceWorker",
                daemon=True,
            )
            self._worker_thread.start()
        return True

    def start_sunrise(self) -> bool:
        """Begin gradual sunrise ramp leading up to alarm time."""
        if self._controller.is_released:
            return False
        self._coordinator.request_mode(ActiveMode.ALARM)
        self._stop_worker_only()

        with self._lock:
            self._active = True
            self._phase = "sunrise"
            self._stop_event.clear()
            sched = self._schedule
            cfg = self._alarm_config
            self._worker_thread = threading.Thread(
                target=self._run_sunrise_sequence,
                args=(sched, cfg),
                name="SunriseSequenceWorker",
                daemon=True,
            )
            self._worker_thread.start()
        return True

    def stop_alarm(self, settle_warm_white: bool = True) -> None:
        """Stop any running alarm or sunrise sequence and release Alarm priority."""
        was_active = self.is_active
        self._stop_worker_only()
        with self._lock:
            self._active = False
            self._phase = "idle"
        self._coordinator.release_mode(ActiveMode.ALARM)
        if was_active and settle_warm_white and not self._controller.is_released:
            self._controller.set_power(True)
            self._controller.set_color_temp(4000)
            self._controller.set_brightness(80)
        self._emit_status(False, "Alarm stopped.")

    def _stop_worker_only(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._worker_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            self._worker_thread = None

    def _run_alarm_sequence(self, cfg: AlarmConfig, source: str) -> None:
        self._emit_status(True, f"Alarm active ({source}): multicolour sequence ramping up...")
        start_t = self._clock()
        step_s = max(MIN_ALARM_FLASH_MS, cfg.flash_speed_ms) / 1000.0
        idx = 0

        try:
            self._controller.set_power(True)
            while not self._stop_event.is_set():
                elapsed = self._clock() - start_t
                if elapsed >= cfg.duration_s:
                    break
                frac = min(1.0, max(0.0, elapsed / float(max(1, cfg.duration_s))))
                bri = int(round(15 + (cfg.end_brightness - 15) * frac))
                color = cfg.colors[idx % len(cfg.colors)]
                idx += 1
                self._controller.set_brightness(bri)
                self._controller.set_rgb(color)
                if self._stop_event.wait(timeout=step_s):
                    return

            if not self._stop_event.is_set():
                with self._lock:
                    self._phase = "white"
                self._controller.set_color_temp(5000)
                self._controller.set_brightness(cfg.end_brightness)
                self._emit_status(True, "Alarm finished flashing — switched to bright white. Press Stop Alarm to dismiss.")
        except Exception as exc:
            logger.exception("Alarm sequence failed: %s", exc)
            self._emit_status(False, f"Alarm error: {exc}")

    def _run_sunrise_sequence(self, sched: SunriseSchedule, cfg: AlarmConfig) -> None:
        total_s = max(10, sched.sunrise_minutes * 60)
        start_t = self._clock()
        self._emit_status(True, f"Sunrise started ({sched.sunrise_minutes} min ramp toward {sched.alarm_time_hhmm})...")
        try:
            self._controller.set_power(True)
            while not self._stop_event.is_set():
                elapsed = self._clock() - start_t
                frac = min(1.0, max(0.0, elapsed / float(total_s)))
                bri, ct = compute_sunrise_state(frac, sched.end_brightness, curve=sched.curve)
                self._controller.set_color_temp(ct)
                self._controller.set_brightness(bri)
                if elapsed >= total_s:
                    break
                if self._stop_event.wait(timeout=5.0):
                    return

            if not self._stop_event.is_set() and sched.trigger_alarm_at_end:
                with self._lock:
                    self._phase = "alarm"
                self._run_alarm_sequence(cfg, source="sunrise")
            elif not self._stop_event.is_set():
                with self._lock:
                    self._phase = "white"
                self._emit_status(True, "Sunrise complete.")
        except Exception as exc:
            logger.exception("Sunrise sequence failed: %s", exc)
            self._emit_status(False, f"Sunrise error: {exc}")

    def _scheduler_loop(self) -> None:
        while not self._scheduler_stop.is_set():
            sched = self.schedule
            if sched.enabled and not self.is_active and not self._controller.is_released:
                try:
                    now = self._now()
                    target = compute_next_alarm_datetime(sched.alarm_time_hhmm, now)
                    # Check today's alarm window if sunrise start is already <= now < target
                    today_target = now.replace(
                        hour=parse_hhmm(sched.alarm_time_hhmm)[0],
                        minute=parse_hhmm(sched.alarm_time_hhmm)[1],
                        second=0,
                        microsecond=0,
                    )
                    sunrise_start = today_target - timedelta(minutes=sched.sunrise_minutes)
                    date_key = today_target.strftime("%Y-%m-%d %H:%M")
                    if sunrise_start <= now < today_target and self._last_triggered_date != date_key:
                        self._last_triggered_date = date_key
                        self.start_sunrise()
                    elif (target - now).total_seconds() <= 0 and self._last_triggered_date != target.strftime("%Y-%m-%d %H:%M"):
                        self._last_triggered_date = target.strftime("%Y-%m-%d %H:%M")
                        self.start_alarm(source="schedule")
                except Exception as exc:
                    logger.warning("Sunrise scheduler tick error: %s", exc)
            self._scheduler_stop.wait(timeout=5.0)

    def _emit_status(self, active: bool, message: str) -> None:
        cb = self._on_status
        if cb is not None:
            try:
                cb(active, message)
            except Exception as exc:
                logger.exception("AlarmService on_status failed: %s", exc)
