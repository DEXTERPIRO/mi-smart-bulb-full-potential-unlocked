"""Single BulbController managing all bulb I/O on one background worker thread.

Features:
- Token-bucket rate limiter (default 50 cmd/min, burst 8 for Yeelight standard mode).
- Latest-value-wins command queue keyed by command type (power, rgb, brightness, color_temp).
- Online status polling so external changes from Xiaomi Home / Google Home are reflected.
- Automatic reconnect with exponential backoff when the bulb drops offline.
- Release / Resume support: stops everything, exits music mode if active, and sends no
  more commands until resumed.
- Clean shutdown: exits music mode and stops the worker thread.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from mi_ambient.device.adapter import BulbAdapter
from mi_ambient.device.types import (
    TESTED_LIMITS,
    BulbCommandError,
    BulbConnectionError,
    BulbState,
    ColorFlowSpec,
    ConnectionStatus,
    ProtocolLimits,
    clamp_rgb,
)
from mi_ambient.services.effects import validate_flow_safety
from mi_ambient.services.presets import Preset
from mi_ambient.services.rate_limiter import TokenBucketRateLimiter

logger = logging.getLogger(__name__)

StatusCallback = Callable[[ConnectionStatus, str], None]
StateCallback = Callable[[BulbState], None]


class BulbController:
    """Thread-safe controller; UI and services must send all bulb commands here."""

    def __init__(
        self,
        adapter: BulbAdapter,
        limits: ProtocolLimits = TESTED_LIMITS,
        rate_limiter: TokenBucketRateLimiter | None = None,
        poll_interval_s: float = 8.0,
        reconnect_initial_s: float = 1.0,
        reconnect_max_s: float = 15.0,
        on_status: StatusCallback | None = None,
        on_state: StateCallback | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._adapter = adapter
        self._limits = limits
        self._limiter = rate_limiter or TokenBucketRateLimiter(
            max_per_minute=limits.standard_max_cmd_per_min,
            burst=limits.standard_burst,
            clock=clock,
        )
        self._poll_interval_s = max(0.5, float(poll_interval_s))
        self._reconnect_initial_s = max(0.05, float(reconnect_initial_s))
        self._reconnect_max_s = max(self._reconnect_initial_s, float(reconnect_max_s))
        self._on_status = on_status
        self._on_state = on_state
        self._clock = clock

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._thread: threading.Thread | None = None

        self._ip: str = ""
        self._token: str = ""
        self._status: ConnectionStatus = ConnectionStatus.DISCONNECTED
        self._state: BulbState = BulbState()
        self._released: bool = False
        self._stopping: bool = False
        self._connect_requested: bool = False
        self._refresh_requested: bool = False
        self._release_requested: bool = False
        self._pending: dict[str, Any] = {}  # latest-value-wins per command key
        self._backoff_s: float = self._reconnect_initial_s
        self._next_reconnect_at: float = 0.0
        self._next_poll_at: float = 0.0
        self._active_effect: str = ""
        self._streaming: bool = False
        self._pre_stream_state: BulbState | None = None
        self._pending_stream: tuple[tuple[int, int, int], int, int] | None = None
        self._stream_begin_requested: bool = False
        self._stream_end_requested: bool = False
        self._stream_restore_on_end: bool = True
        self._stream_min_interval_s: float = 1.0 / 10.0
        self._next_stream_at: float = 0.0

    @property
    def status(self) -> ConnectionStatus:
        with self._lock:
            return self._status

    @property
    def state(self) -> BulbState:
        with self._lock:
            return self._state

    @property
    def is_released(self) -> bool:
        with self._lock:
            return self._released

    @property
    def is_streaming(self) -> bool:
        with self._lock:
            return self._streaming

    @property
    def limits(self) -> ProtocolLimits:
        return self._limits

    def start(self) -> None:
        """Start the background worker thread (idempotent)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopping = False
            self._thread = threading.Thread(
                target=self._run_loop,
                name="BulbControllerWorker",
                daemon=True,
            )
            self._thread.start()

    def begin_stream(self, max_hz: int = 10) -> None:
        """Start high-rate streaming (uses music mode only if verified in COMPATIBILITY.md)."""
        clamped_hz = max(1, min(self._limits.music_mode_max_hz, int(max_hz)))
        with self._cond:
            if self._released or self._stopping:
                return
            self._stream_min_interval_s = 1.0 / float(clamped_hz)
            self._pending.pop("start_effect", None)
            self._stream_end_requested = False
            self._stream_begin_requested = True
            self._cond.notify_all()

    def set_stream_rate(self, max_hz: int) -> None:
        """Update streaming rate limit (capped at verified music_mode_max_hz)."""
        clamped_hz = max(1, min(self._limits.music_mode_max_hz, int(max_hz)))
        with self._lock:
            self._stream_min_interval_s = 1.0 / float(clamped_hz)

    def stream_frame(self, rgb: tuple[int, int, int], brightness: int, duration_ms: int = 80) -> None:
        """Queue latest RGB/brightness frame (latest-value-wins, ignored when not streaming)."""
        with self._cond:
            if self._released or self._stopping:
                return
            if not self._streaming and not self._stream_begin_requested:
                return
            bri = max(self._limits.min_brightness, min(self._limits.max_brightness, int(brightness)))
            self._pending_stream = (clamp_rgb(rgb), bri, max(30, int(duration_ms)))
            self._cond.notify_all()

    def end_stream(self, restore_previous: bool = True) -> None:
        """Exit music mode and optionally restore the previous bulb state."""
        with self._cond:
            self._pending_stream = None
            self._stream_begin_requested = False
            if self._streaming or self._adapter.in_music_mode:
                self._stream_restore_on_end = restore_previous
                self._stream_end_requested = True
                self._cond.notify_all()

    def stop(self, timeout: float = 3.0) -> None:
        """Stop all queued work, exit music mode if active, and join worker thread."""
        with self._cond:
            self._stopping = True
            self._pending.clear()
            self._pending_stream = None
            self._stream_begin_requested = False
            self._stream_end_requested = False
            self._connect_requested = False
            self._refresh_requested = False
            thread = self._thread
            self._cond.notify_all()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            self._thread = None

    def configure_and_connect(self, ip: str, token: str = "") -> None:
        """Set target IP/token, clear released state, and trigger connection."""
        cleaned_ip = ip.strip()
        cleaned_token = token.strip()
        self.start()
        with self._cond:
            self._ip = cleaned_ip
            self._token = cleaned_token
            self._released = False
            self._release_requested = False
            self._pending.clear()
            self._backoff_s = self._reconnect_initial_s
            self._next_reconnect_at = 0.0
            self._connect_requested = True
            self._cond.notify_all()

    def test_connection(self) -> None:
        """Trigger an immediate connect/refresh attempt."""
        self.start()
        with self._cond:
            if self._released:
                self._released = False
                self._release_requested = False
            self._backoff_s = self._reconnect_initial_s
            self._next_reconnect_at = 0.0
            self._connect_requested = True
            self._cond.notify_all()

    def request_refresh(self) -> None:
        """Queue a read-only state refresh."""
        with self._cond:
            if self._released or self._stopping:
                return
            self._refresh_requested = True
            self._cond.notify_all()

    def release(self) -> None:
        """Stop all commands, exit music mode, disconnect, and stay silent until resumed."""
        with self._cond:
            self._released = True
            self._pending.clear()
            self._pending_stream = None
            self._stream_begin_requested = False
            self._stream_end_requested = False
            self._connect_requested = False
            self._refresh_requested = False
            self._release_requested = True
            self._cond.notify_all()
        if self._thread is None:
            self._perform_release()

    def resume(self) -> None:
        """Resume control after release() and reconnect to configured IP."""
        with self._cond:
            if not self._ip:
                self._released = False
                self._emit_status(ConnectionStatus.DISCONNECTED, "No bulb IP configured.")
                return
            self._released = False
            self._release_requested = False
            self._backoff_s = self._reconnect_initial_s
            self._next_reconnect_at = 0.0
            self._connect_requested = True
            self._cond.notify_all()

    def set_power(self, on: bool) -> None:
        self._enqueue("power", bool(on))

    def set_rgb(self, rgb: tuple[int, int, int]) -> None:
        self._enqueue("rgb", clamp_rgb(rgb))

    def set_brightness(self, level: int) -> None:
        clamped = max(self._limits.min_brightness, min(self._limits.max_brightness, int(level)))
        self._enqueue("brightness", clamped)

    def set_color_temp(self, kelvin: int) -> None:
        clamped = max(self._limits.min_color_temp, min(self._limits.max_color_temp, int(kelvin)))
        self._enqueue("color_temp", clamped)

    def start_effect(self, flow: ColorFlowSpec) -> None:
        """Start an on-bulb colour flow effect (safety-checked)."""
        validate_flow_safety(flow)
        with self._cond:
            if self._released or self._stopping:
                return
            self._pending.pop("stop_effect", None)
            self._pending["start_effect"] = flow
            self._cond.notify_all()

    def stop_effect(self) -> None:
        """Stop any running on-bulb colour flow effect."""
        with self._cond:
            if self._released or self._stopping:
                return
            self._pending.pop("start_effect", None)
            self._pending["stop_effect"] = True
            self._cond.notify_all()

    def apply_preset(self, preset: Preset) -> None:
        """Apply a saved preset through the single latest-value-wins queue."""
        with self._cond:
            if self._released or self._stopping:
                return
            self._pending.pop("start_effect", None)
            if self._active_effect:
                self._pending["stop_effect"] = True
            self._pending["power"] = True
            self._pending["brightness"] = max(
                self._limits.min_brightness,
                min(self._limits.max_brightness, int(preset.brightness)),
            )
            if preset.mode == "rgb":
                self._pending["rgb"] = clamp_rgb(preset.rgb)
                self._pending.pop("color_temp", None)
            else:
                self._pending["color_temp"] = max(
                    self._limits.min_color_temp,
                    min(self._limits.max_color_temp, int(preset.color_temp)),
                )
                self._pending.pop("rgb", None)
            self._cond.notify_all()

    def _enqueue(self, key: str, value: Any) -> None:
        """Latest-value-wins enqueue; ignored while released or stopping."""
        with self._cond:
            if self._released or self._stopping:
                return
            self._pending[key] = value
            self._cond.notify_all()

    def _emit_status(self, status: ConnectionStatus, message: str = "") -> None:
        with self._lock:
            self._status = status
        cb = self._on_status
        if cb is not None:
            try:
                cb(status, message)
            except Exception as exc:
                logger.exception("on_status callback failed: %s", exc)

    def _emit_state(self, state: BulbState) -> None:
        with self._lock:
            self._state = state
        cb = self._on_state
        if cb is not None:
            try:
                cb(state)
            except Exception as exc:
                logger.exception("on_state callback failed: %s", exc)

    def _perform_release(self) -> None:
        try:
            self._streaming = False
            self._pending_stream = None
            self._pre_stream_state = None
            if self._adapter.is_connected and (self._active_effect or self._state.flowing):
                self._adapter.stop_flow()
            self._active_effect = ""
            if self._adapter.in_music_mode:
                self._adapter.exit_music_mode()
            self._adapter.disconnect()
        except Exception as exc:
            logger.warning("Error during bulb release: %s", exc)
        self._emit_status(ConnectionStatus.RELEASED, "Bulb released — no commands will be sent until resumed.")

    def _do_begin_stream(self) -> None:
        if not self._adapter.is_connected:
            return
        try:
            # Capture fresh state before streaming so stopping restores accurately.
            if not self._adapter.in_music_mode:
                try:
                    prev = self._adapter.get_state()
                except Exception:
                    prev = self._state
                with self._lock:
                    self._pre_stream_state = prev
                    self._emit_state(prev)
            if self._active_effect or self._state.flowing:
                try:
                    self._adapter.stop_flow()
                except Exception:
                    pass
                self._active_effect = ""
            if self._limits.music_mode_supported:
                self._adapter.start_music_mode()
            with self._lock:
                self._streaming = True
                self._next_stream_at = 0.0
            mode_label = "music mode" if self._limits.music_mode_supported else "standard mode"
            self._emit_status(ConnectionStatus.ONLINE, f"Sync active ({mode_label})")
        except BulbConnectionError as exc:
            with self._lock:
                self._streaming = False
            self._handle_connection_loss(str(exc))

    def _do_end_stream(self, restore_previous: bool) -> None:
        with self._lock:
            prev = self._pre_stream_state
            self._streaming = False
            self._pending_stream = None
            self._pre_stream_state = None
        try:
            if self._adapter.in_music_mode:
                self._adapter.exit_music_mode()
            if restore_previous and prev is not None and self._adapter.is_connected:
                if not prev.power:
                    self._adapter.set_power(False)
                else:
                    self._adapter.set_power(True)
                    self._adapter.set_brightness(prev.brightness)
                    if prev.color_mode == 1:
                        self._adapter.set_rgb(prev.rgb)
                    else:
                        self._adapter.set_color_temp(prev.color_temp)
                self._emit_state(prev)
            with self._lock:
                self._next_poll_at = self._clock() + self._poll_interval_s
            self._emit_status(ConnectionStatus.ONLINE, "Sync stopped — previous light state restored." if restore_previous else "Sync stopped.")
        except BulbConnectionError as exc:
            self._handle_connection_loss(str(exc))
        except Exception as exc:
            logger.warning("Error restoring state after sync: %s", exc)

    def _do_connect(self, is_reconnect: bool) -> None:
        with self._lock:
            ip = self._ip
            token = self._token
        if not ip:
            self._emit_status(ConnectionStatus.DISCONNECTED, "Enter the bulb IP address to connect.")
            return

        self._emit_status(
            ConnectionStatus.RECONNECTING if is_reconnect else ConnectionStatus.CONNECTING,
            f"{'Reconnecting' if is_reconnect else 'Connecting'} to {ip}...",
        )
        try:
            state = self._adapter.connect(ip, token or None)
        except BulbConnectionError as exc:
            with self._lock:
                delay = self._backoff_s
                self._backoff_s = min(self._reconnect_max_s, self._backoff_s * 2.0)
                self._next_reconnect_at = self._clock() + delay
            self._emit_status(ConnectionStatus.OFFLINE, f"{exc} (retrying in {delay:.1f}s)")
            return
        except Exception as exc:
            with self._lock:
                delay = self._backoff_s
                self._backoff_s = min(self._reconnect_max_s, self._backoff_s * 2.0)
                self._next_reconnect_at = self._clock() + delay
            self._emit_status(ConnectionStatus.ERROR, f"Unexpected error: {exc} (retrying in {delay:.1f}s)")
            return

        with self._lock:
            self._backoff_s = self._reconnect_initial_s
            self._next_reconnect_at = 0.0
            self._next_poll_at = self._clock() + self._poll_interval_s
        self._emit_state(state)
        self._emit_status(ConnectionStatus.ONLINE, f"Online ({ip})")

    def _handle_connection_loss(self, message: str) -> None:
        try:
            self._adapter.disconnect()
        except Exception:
            pass
        with self._lock:
            delay = self._backoff_s
            self._backoff_s = min(self._reconnect_max_s, self._backoff_s * 2.0)
            self._next_reconnect_at = self._clock() + delay
        self._emit_status(ConnectionStatus.OFFLINE, f"{message} (retrying in {delay:.1f}s)")

    def _execute_command(self, key: str, value: Any) -> None:
        if key == "start_effect":
            flow: ColorFlowSpec = value
            self._adapter.start_flow(flow)
            with self._lock:
                self._active_effect = flow.name
                s = self._state
                new_state = BulbState(True, s.brightness, s.color_mode, s.rgb, s.color_temp, s.music_mode, True, flow.name)
            self._emit_state(new_state)
        elif key == "stop_effect":
            self._adapter.stop_flow()
            with self._lock:
                self._active_effect = ""
                s = self._state
                new_state = BulbState(s.power, s.brightness, s.color_mode, s.rgb, s.color_temp, s.music_mode, False, "")
            self._emit_state(new_state)
        elif key == "power":
            if not bool(value) and (self._active_effect or self._state.flowing):
                try:
                    self._adapter.stop_flow()
                except Exception:
                    pass
                self._active_effect = ""
            self._adapter.set_power(bool(value))
            with self._lock:
                s = self._state
                flowing = False if not bool(value) else s.flowing
                active = "" if not bool(value) else self._active_effect
                new_state = BulbState(bool(value), s.brightness, s.color_mode, s.rgb, s.color_temp, s.music_mode, flowing, active)
            self._emit_state(new_state)
        elif key == "rgb":
            rgb = clamp_rgb(value)
            if self._active_effect:
                self._adapter.stop_flow()
                self._active_effect = ""
            self._adapter.set_rgb(rgb)
            with self._lock:
                s = self._state
                new_state = BulbState(s.power, s.brightness, 1, rgb, s.color_temp, s.music_mode, False, "")
            self._emit_state(new_state)
        elif key == "brightness":
            level = int(value)
            self._adapter.set_brightness(level)
            with self._lock:
                s = self._state
                new_state = BulbState(s.power, level, s.color_mode, s.rgb, s.color_temp, s.music_mode, s.flowing, self._active_effect)
            self._emit_state(new_state)
        elif key == "color_temp":
            kelvin = int(value)
            if self._active_effect:
                self._adapter.stop_flow()
                self._active_effect = ""
            self._adapter.set_color_temp(kelvin)
            with self._lock:
                s = self._state
                new_state = BulbState(s.power, s.brightness, 2, s.rgb, kelvin, s.music_mode, False, "")
            self._emit_state(new_state)

    def _run_loop(self) -> None:
        try:
            while True:
                do_release = False
                do_connect = False
                is_reconnect = False
                do_refresh = False
                do_begin_stream = False
                do_end_stream = False
                restore_on_end = True
                stream_item: tuple[tuple[int, int, int], int, int] | None = None
                cmd_item: tuple[str, Any] | None = None
                wait_s: float | None = None

                with self._cond:
                    if self._stopping:
                        break

                    if self._release_requested:
                        self._release_requested = False
                        do_release = True
                    elif self._released:
                        self._cond.wait(timeout=0.5)
                        continue
                    elif self._stream_end_requested:
                        self._stream_end_requested = False
                        restore_on_end = self._stream_restore_on_end
                        do_end_stream = True
                    elif self._connect_requested:
                        self._connect_requested = False
                        do_connect = True
                        is_reconnect = False
                    elif not self._adapter.is_connected:
                        if self._ip:
                            now = self._clock()
                            if now >= self._next_reconnect_at:
                                do_connect = True
                                is_reconnect = True
                            else:
                                wait_s = min(0.5, self._next_reconnect_at - now)
                        else:
                            wait_s = 0.5
                    elif self._stream_begin_requested:
                        self._stream_begin_requested = False
                        do_begin_stream = True
                    elif self._streaming and self._pending_stream is not None:
                        now = self._clock()
                        if now >= self._next_stream_at:
                            stream_item = self._pending_stream
                            self._pending_stream = None
                            self._next_stream_at = now + self._stream_min_interval_s
                        else:
                            wait_s = min(0.05, self._next_stream_at - now)
                    elif self._pending:
                        if self._streaming:
                            # Exit stream without overwriting the user's new command.
                            do_end_stream = True
                            restore_on_end = False
                        else:
                            rate_wait = self._limiter.try_acquire()
                            if rate_wait <= 0.0:
                                # Pop one pending latest-value-wins command; prioritize stop_effect and power first.
                                if "stop_effect" in self._pending:
                                    key = "stop_effect"
                                elif "power" in self._pending:
                                    key = "power"
                                else:
                                    key = next(iter(self._pending))
                                cmd_item = (key, self._pending.pop(key))
                            else:
                                wait_s = min(rate_wait, 0.5)
                    elif self._streaming:
                        wait_s = 0.1
                    elif self._refresh_requested:
                        self._refresh_requested = False
                        do_refresh = True
                    else:
                        now = self._clock()
                        if now >= self._next_poll_at:
                            do_refresh = True
                        else:
                            wait_s = min(0.5, self._next_poll_at - now)

                    if not (
                        do_release
                        or do_end_stream
                        or do_connect
                        or do_begin_stream
                        or stream_item is not None
                        or do_refresh
                        or cmd_item is not None
                    ):
                        self._cond.wait(timeout=wait_s if wait_s is not None else 0.5)
                        continue

                if do_release:
                    self._perform_release()
                    continue

                if do_end_stream:
                    self._do_end_stream(restore_previous=restore_on_end)
                    continue

                if do_connect:
                    self._do_connect(is_reconnect=is_reconnect)
                    continue

                if do_begin_stream:
                    self._do_begin_stream()
                    continue

                if stream_item is not None:
                    rgb, bri, dur_ms = stream_item
                    try:
                        if self._limits.music_mode_supported:
                            self._adapter.stream_rgb_brightness(rgb, bri, dur_ms)
                        else:
                            self._adapter.set_rgb(rgb)
                            self._adapter.set_brightness(bri)
                    except BulbConnectionError as exc:
                        with self._lock:
                            self._streaming = False
                            self._pending_stream = None
                        self._handle_connection_loss(str(exc))
                    except BulbCommandError:
                        pass
                    continue

                if cmd_item is not None:
                    key, value = cmd_item
                    try:
                        self._execute_command(key, value)
                    except BulbConnectionError as exc:
                        self._handle_connection_loss(str(exc))
                    except BulbCommandError as exc:
                        self._emit_status(self.status, str(exc))
                    continue

                if do_refresh:
                    try:
                        state = self._adapter.get_state()
                        with self._lock:
                            self._next_poll_at = self._clock() + self._poll_interval_s
                            if not state.flowing:
                                self._active_effect = ""
                            merged = BulbState(
                                state.power,
                                state.brightness,
                                state.color_mode,
                                state.rgb,
                                state.color_temp,
                                state.music_mode,
                                state.flowing,
                                self._active_effect if state.flowing else "",
                            )
                        self._emit_state(merged)
                    except BulbConnectionError as exc:
                        self._handle_connection_loss(str(exc))
        finally:
            try:
                if self._adapter.is_connected and (self._active_effect or self._state.flowing):
                    self._adapter.stop_flow()
                self._active_effect = ""
                if self._adapter.in_music_mode:
                    self._adapter.exit_music_mode()
                self._adapter.disconnect()
            except Exception as exc:
                logger.warning("Error during worker cleanup: %s", exc)
