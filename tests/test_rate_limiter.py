from __future__ import annotations

import pytest

from mcp_quickbooks.rate_limiter import RateLimiter, TokenBucket


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_token_bucket_refills_over_time():
    clock = ManualClock()
    bucket = TokenBucket(capacity=10, refill_per_second=1.0, clock=clock)
    for _ in range(10):
        bucket.consume()
    assert bucket.time_until_available() == pytest.approx(1.0)
    clock.now += 5.0
    assert bucket.available == pytest.approx(5.0)


async def test_rate_limiter_blocks_until_capacity():
    clock = ManualClock()
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.now += seconds

    limiter = RateLimiter(60, 2, clock=clock, sleep=sleep)
    for _ in range(2):
        await limiter.acquire()
    assert slept == []
    await limiter.acquire()
    assert slept
    assert sum(slept) > 0
