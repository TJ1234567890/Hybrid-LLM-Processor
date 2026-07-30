import asyncio

import pytest

from hybrid_llm_processor.guardrails.circuit_breaker import (
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
)

pytestmark = pytest.mark.unit


async def test_starts_closed_and_allows_calls():
    breaker = CircuitBreaker(failure_threshold=3, window_s=60, reset_timeout_s=30)
    assert breaker.state == CircuitState.CLOSED
    async with breaker.guard():
        pass
    assert breaker.state == CircuitState.CLOSED


async def test_trips_open_after_failure_threshold():
    breaker = CircuitBreaker(failure_threshold=2, window_s=60, reset_timeout_s=30)

    for _ in range(2):
        with pytest.raises(ValueError):
            async with breaker.guard():
                raise ValueError("simulated cloud failure")

    assert breaker.state == CircuitState.OPEN


async def test_open_breaker_rejects_calls_without_running_the_body():
    breaker = CircuitBreaker(failure_threshold=1, window_s=60, reset_timeout_s=3600)
    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail")
    assert breaker.state == CircuitState.OPEN

    body_ran = False
    with pytest.raises(CircuitOpenError):
        async with breaker.guard():
            body_ran = True
    assert body_ran is False


async def test_success_resets_failure_count():
    breaker = CircuitBreaker(failure_threshold=3, window_s=60, reset_timeout_s=30)

    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail 1")
    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail 2")
    async with breaker.guard():
        pass  # success clears the failure window

    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail 3")
    # Only 1 failure since the reset, threshold is 3: should still be closed.
    assert breaker.state == CircuitState.CLOSED


async def test_transitions_to_half_open_after_reset_timeout_and_recovers_on_success():
    breaker = CircuitBreaker(failure_threshold=1, window_s=60, reset_timeout_s=0.05)
    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail")
    assert breaker.state == CircuitState.OPEN

    await asyncio.sleep(0.1)  # let reset_timeout_s elapse

    async with breaker.guard():
        pass  # half-open trial call succeeds

    assert breaker.state == CircuitState.CLOSED


async def test_half_open_trial_failure_reopens_immediately():
    breaker = CircuitBreaker(failure_threshold=1, window_s=60, reset_timeout_s=0.05)
    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail")

    await asyncio.sleep(0.1)

    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("trial also fails")

    assert breaker.state == CircuitState.OPEN


async def test_half_open_only_allows_one_trial_call_concurrently():
    breaker = CircuitBreaker(failure_threshold=1, window_s=60, reset_timeout_s=0.05)
    with pytest.raises(ValueError):
        async with breaker.guard():
            raise ValueError("fail")
    await asyncio.sleep(0.1)
    assert breaker.state == CircuitState.OPEN

    entered = 0

    async def slow_trial():
        nonlocal entered
        async with breaker.guard():
            entered += 1
            await asyncio.sleep(0.05)

    async def rejected_trial():
        with pytest.raises(CircuitOpenError):
            async with breaker.guard():
                pass  # pragma: no cover - should never run

    await asyncio.gather(slow_trial(), rejected_trial())
    assert entered == 1
