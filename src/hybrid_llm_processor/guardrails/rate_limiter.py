"""Resource limits for the cloud arm: a concurrency cap and a calls-per-minute
cap, composed behind one guard. Non-blocking by design -- when a limit is hit
we want the router to fail fast toward local, not silently queue requests and
mask an overload condition behind inflated latency.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from contextlib import asynccontextmanager
from typing import AsyncIterator


class ResourceExhaustedError(Exception):
    """Raised when a call would exceed a configured cloud resource limit.
    Callers must treat this like ModelUnavailableError/CircuitOpenError: fail
    toward local, do not block waiting for capacity.
    """


class SlidingWindowRateLimiter:
    def __init__(self, max_calls: int, window_s: float) -> None:
        self._max_calls = max_calls
        self._window_s = window_s
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def try_acquire(self) -> bool:
        async with self._lock:
            now = time.monotonic()
            while self._calls and now - self._calls[0] > self._window_s:
                self._calls.popleft()
            if len(self._calls) >= self._max_calls:
                return False
            self._calls.append(now)
            return True


class ConcurrencyLimiter:
    def __init__(self, max_concurrent: int) -> None:
        self._max_concurrent = max_concurrent
        self._in_flight = 0
        self._lock = asyncio.Lock()

    async def try_acquire(self) -> bool:
        async with self._lock:
            if self._in_flight >= self._max_concurrent:
                return False
            self._in_flight += 1
            return True

    async def release(self) -> None:
        async with self._lock:
            self._in_flight = max(0, self._in_flight - 1)


class CloudResourceGuard:
    """Composes the rate limiter and concurrency limiter behind one context
    manager so router code has a single call site to protect."""

    def __init__(self, *, max_concurrent_calls: int, calls_per_minute: int) -> None:
        self._rate = SlidingWindowRateLimiter(calls_per_minute, window_s=60.0)
        self._concurrency = ConcurrencyLimiter(max_concurrent_calls)

    @asynccontextmanager
    async def guard(self) -> AsyncIterator[None]:
        if not await self._rate.try_acquire():
            raise ResourceExhaustedError("cloud calls-per-minute limit exceeded")
        if not await self._concurrency.try_acquire():
            raise ResourceExhaustedError("cloud concurrency limit exceeded")
        try:
            yield
        finally:
            await self._concurrency.release()
