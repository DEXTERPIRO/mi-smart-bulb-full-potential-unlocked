"""Mock unit tests for TokenBucketRateLimiter (no real bulb hardware)."""

import pytest

from mi_ambient.services.rate_limiter import TokenBucketRateLimiter


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_burst_then_wait_and_refill():
    clock = FakeClock()
    # 60/min = 1 token/sec, burst 3
    limiter = TokenBucketRateLimiter(max_per_minute=60, burst=3, clock=clock)

    assert limiter.try_acquire() == 0.0
    assert limiter.try_acquire() == 0.0
    assert limiter.try_acquire() == 0.0

    wait = limiter.try_acquire()
    assert wait == pytest.approx(1.0, abs=1e-6)
    assert limiter.time_until_ready() == pytest.approx(1.0, abs=1e-6)

    clock.advance(0.4)
    assert limiter.time_until_ready() == pytest.approx(0.6, abs=1e-6)

    clock.advance(0.6)
    assert limiter.try_acquire() == 0.0


def test_refill_caps_at_burst():
    clock = FakeClock()
    limiter = TokenBucketRateLimiter(max_per_minute=60, burst=2, clock=clock)

    assert limiter.try_acquire() == 0.0
    clock.advance(100.0)
    assert limiter.try_acquire() == 0.0
    assert limiter.try_acquire() == 0.0
    assert limiter.try_acquire() > 0.0


def test_invalid_parameters():
    with pytest.raises(ValueError):
        TokenBucketRateLimiter(max_per_minute=0, burst=1)
    with pytest.raises(ValueError):
        TokenBucketRateLimiter(max_per_minute=60, burst=0)
