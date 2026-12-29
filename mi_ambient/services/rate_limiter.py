"""Thread-safe token bucket rate limiter with injectable clock for unit tests."""

from __future__ import annotations

import threading
import time
from typing import Callable


class TokenBucketRateLimiter:
    """Allows short bursts while capping average command rate."""

    def __init__(
        self,
        max_per_minute: float,
        burst: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_per_minute <= 0:
            raise ValueError("max_per_minute must be > 0.")
        if burst < 1:
            raise ValueError("burst must be >= 1.")
        self._rate_per_sec = float(max_per_minute) / 60.0
        self._capacity = float(burst)
        self._tokens = float(burst)
        self._clock = clock
        self._last = clock()
        self._lock = threading.Lock()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(self._capacity, self._tokens + elapsed * self._rate_per_sec)

    def try_acquire(self) -> float:
        """Consume 1 token and return 0.0 if allowed; otherwise return seconds to wait."""
        with self._lock:
            now = self._clock()
            self._refill(now)
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return 0.0
            missing = 1.0 - self._tokens
            return missing / self._rate_per_sec

    def time_until_ready(self) -> float:
        """Return seconds until next token is available without consuming it."""
        with self._lock:
            now = self._clock()
            self._refill(now)
            if self._tokens >= 1.0:
                return 0.0
            return (1.0 - self._tokens) / self._rate_per_sec
