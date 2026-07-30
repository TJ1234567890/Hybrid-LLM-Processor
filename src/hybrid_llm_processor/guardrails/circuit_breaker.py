"""Circuit breaker for the cloud arm.

If the cloud model starts erroring or timing out, this trips OPEN and every
subsequent call fails fast toward the local-only path instead of retrying a
dying dependency (or worse, silently sending sensitive-adjacent traffic to a
degraded/unauthenticated endpoint). Exposed as an async context manager so
callers cannot forget to report the outcome of a guarded call -- a bare
allow()/record_failure() API is one dropped `except` away from getting stuck.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from contextlib import asynccontextmanager
from enum import Enum
from typing import AsyncIterator


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(Exception):
    """Raised by `guard()` when the breaker is open (or a half-open trial is
    already in flight). Callers must treat this exactly like ModelUnavailableError:
    fail toward local, do not retry the cloud arm.
    """


class CircuitBreaker:
    def __init__(self, *, failure_threshold: int, window_s: float, reset_timeout_s: float) -> None:
        self._failure_threshold = failure_threshold
        self._window_s = window_s
        self._reset_timeout_s = reset_timeout_s
        self._failures: deque[float] = deque()
        self._state = CircuitState.CLOSED
        self._opened_at: float | None = None
        self._half_open_trial_in_flight = False
        self._lock = asyncio.Lock()

    @property
    def state(self) -> CircuitState:
        return self._state

    async def _acquire(self) -> bool:
        async with self._lock:
            now = time.monotonic()
            if self._state == CircuitState.CLOSED:
                return True
            if self._state == CircuitState.OPEN:
                if self._opened_at is not None and now - self._opened_at >= self._reset_timeout_s:
                    self._state = CircuitState.HALF_OPEN
                    self._half_open_trial_in_flight = True
                    return True
                return False
            # HALF_OPEN: allow exactly one trial call at a time.
            if self._half_open_trial_in_flight:
                return False
            self._half_open_trial_in_flight = True
            return True

    async def _record_success(self) -> None:
        async with self._lock:
            self._failures.clear()
            self._state = CircuitState.CLOSED
            self._opened_at = None
            self._half_open_trial_in_flight = False

    async def _record_failure(self) -> None:
        async with self._lock:
            now = time.monotonic()
            self._half_open_trial_in_flight = False
            if self._state == CircuitState.HALF_OPEN:
                # Trial call failed: reopen immediately with a fresh timeout
                # rather than waiting to re-accumulate `failure_threshold` failures.
                self._state = CircuitState.OPEN
                self._opened_at = now
                return
            self._failures.append(now)
            while self._failures and now - self._failures[0] > self._window_s:
                self._failures.popleft()
            if len(self._failures) >= self._failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = now

    @asynccontextmanager
    async def guard(self) -> AsyncIterator[None]:
        if not await self._acquire():
            raise CircuitOpenError(f"cloud circuit breaker is {self._state.value}")
        try:
            yield
        except Exception:
            await self._record_failure()
            raise
        else:
            await self._record_success()
