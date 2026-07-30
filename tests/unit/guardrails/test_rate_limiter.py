import asyncio

import pytest

from hybrid_llm_processor.guardrails.rate_limiter import (
    CloudResourceGuard,
    ConcurrencyLimiter,
    ResourceExhaustedError,
    SlidingWindowRateLimiter,
)

pytestmark = pytest.mark.unit


async def test_sliding_window_allows_up_to_max_calls():
    limiter = SlidingWindowRateLimiter(max_calls=3, window_s=60)
    results = [await limiter.try_acquire() for _ in range(4)]
    assert results == [True, True, True, False]


async def test_sliding_window_allows_calls_again_after_window_elapses():
    limiter = SlidingWindowRateLimiter(max_calls=1, window_s=0.05)
    assert await limiter.try_acquire() is True
    assert await limiter.try_acquire() is False
    await asyncio.sleep(0.1)
    assert await limiter.try_acquire() is True


async def test_concurrency_limiter_rejects_beyond_max():
    limiter = ConcurrencyLimiter(max_concurrent=2)
    assert await limiter.try_acquire() is True
    assert await limiter.try_acquire() is True
    assert await limiter.try_acquire() is False


async def test_concurrency_limiter_release_frees_a_slot():
    limiter = ConcurrencyLimiter(max_concurrent=1)
    assert await limiter.try_acquire() is True
    assert await limiter.try_acquire() is False
    await limiter.release()
    assert await limiter.try_acquire() is True


async def test_resource_guard_raises_when_rate_exceeded():
    guard = CloudResourceGuard(max_concurrent_calls=10, calls_per_minute=1)
    async with guard.guard():
        pass
    with pytest.raises(ResourceExhaustedError):
        async with guard.guard():
            pass  # pragma: no cover


async def test_resource_guard_releases_concurrency_slot_even_on_exception():
    guard = CloudResourceGuard(max_concurrent_calls=1, calls_per_minute=1000)
    with pytest.raises(ValueError):
        async with guard.guard():
            raise ValueError("simulated failure inside guarded block")

    # The concurrency slot must have been released despite the exception, or
    # this second acquire would incorrectly raise ResourceExhaustedError.
    async with guard.guard():
        pass
