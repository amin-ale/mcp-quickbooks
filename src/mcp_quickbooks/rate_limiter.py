from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable


class TokenBucket:
    def __init__(self, capacity: float, refill_per_second: float, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self._tokens = float(capacity)
        self._clock = clock
        self._updated = clock()

    def _replenish(self) -> None:
        now = self._clock()
        elapsed = now - self._updated
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
            self._updated = now

    def time_until_available(self, amount: float = 1.0) -> float:
        self._replenish()
        if self._tokens >= amount:
            return 0.0
        deficit = amount - self._tokens
        return deficit / self.refill_per_second

    def consume(self, amount: float = 1.0) -> None:
        self._replenish()
        self._tokens -= amount

    @property
    def available(self) -> float:
        self._replenish()
        return self._tokens


class RateLimiter:
    def __init__(
        self,
        requests_per_minute: int,
        requests_per_second: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._minute = TokenBucket(requests_per_minute, requests_per_minute / 60.0, clock=clock)
        self._second = TokenBucket(requests_per_second, float(requests_per_second), clock=clock)
        self._sleep = sleep
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                wait = max(self._minute.time_until_available(), self._second.time_until_available())
                if wait <= 0:
                    self._minute.consume()
                    self._second.consume()
                    return
                await self._sleep(wait)
