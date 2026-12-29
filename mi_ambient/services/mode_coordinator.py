"""Coordinates mutual exclusion across Screen Sync, Music Sync, Effects, and Alarm.

Only one mode may drive the bulb at a time. The Alarm mode has top priority and
cannot be preempted by any other mode while it is active.
"""

from __future__ import annotations

from enum import Enum
import logging
import threading
from typing import Callable

logger = logging.getLogger(__name__)


class ActiveMode(str, Enum):
    NONE = "none"
    SCREEN_SYNC = "screen_sync"
    MUSIC_SYNC = "music_sync"
    EFFECTS = "effects"
    ALARM = "alarm"


ModeChangedCallback = Callable[[ActiveMode], None]


class ModeCoordinator:
    """Thread-safe arbiter ensuring only one driver owns the bulb at once."""

    def __init__(self, on_mode_changed: ModeChangedCallback | None = None) -> None:
        self._lock = threading.Lock()
        self._active: ActiveMode = ActiveMode.NONE
        self._stop_handlers: dict[ActiveMode, Callable[[], None]] = {}
        self._on_mode_changed = on_mode_changed

    @property
    def active_mode(self) -> ActiveMode:
        with self._lock:
            return self._active

    def register_stop_handler(self, mode: ActiveMode, handler: Callable[[], None]) -> None:
        """Register a callback invoked when `mode` must yield to another mode."""
        with self._lock:
            self._stop_handlers[mode] = handler

    def request_mode(self, mode: ActiveMode) -> bool:
        """Attempt to claim exclusive control for `mode`.

        Returns True if granted. Returns False if Alarm is currently active and a
        lower-priority mode tries to take over.
        """
        stop_cb: Callable[[], None] | None = None
        changed = False
        with self._lock:
            if self._active == ActiveMode.ALARM and mode != ActiveMode.ALARM:
                logger.info("Mode %s denied: Alarm has top priority.", mode.value)
                return False
            if self._active != mode and self._active != ActiveMode.NONE:
                stop_cb = self._stop_handlers.get(self._active)
            if self._active != mode:
                self._active = mode
                changed = True

        # Invoke the previous mode's stop handler outside the lock to prevent deadlocks.
        if stop_cb is not None:
            try:
                stop_cb()
            except Exception as exc:
                logger.warning("Error stopping previous mode: %s", exc)

        if changed:
            self._emit(mode)
        return True

    def release_mode(self, mode: ActiveMode) -> None:
        """Relinquish control only if `mode` is currently active."""
        changed = False
        with self._lock:
            if self._active == mode:
                self._active = ActiveMode.NONE
                changed = True
        if changed:
            self._emit(ActiveMode.NONE)

    def stop_all(self) -> None:
        """Stop whichever mode is currently active and clear ownership."""
        stop_cb: Callable[[], None] | None = None
        changed = False
        with self._lock:
            if self._active != ActiveMode.NONE:
                stop_cb = self._stop_handlers.get(self._active)
                self._active = ActiveMode.NONE
                changed = True
        if stop_cb is not None:
            try:
                stop_cb()
            except Exception as exc:
                logger.warning("Error stopping active mode: %s", exc)
        if changed:
            self._emit(ActiveMode.NONE)

    def _emit(self, mode: ActiveMode) -> None:
        cb = self._on_mode_changed
        if cb is not None:
            try:
                cb(mode)
            except Exception as exc:
                logger.exception("ModeCoordinator callback failed: %s", exc)
