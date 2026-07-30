import random

import pytest

from hybrid_llm_processor.llm_clients import ModelUnavailableError, StubCloudClient

pytestmark = pytest.mark.unit


async def test_generate_returns_stub_cloud_backend():
    client = StubCloudClient(rng=random.Random(42))
    response = await client.generate("hello there, how are you?")
    assert response.backend == "stub_cloud"
    assert response.prompt_tokens > 0
    assert response.completion_tokens > 0
    assert response.estimated_cost_usd > 0


async def test_latency_is_within_configured_range():
    client = StubCloudClient(simulated_latency_ms=(10.0, 20.0), rng=random.Random(1))
    response = await client.generate("test prompt")
    assert 10.0 <= response.latency_ms <= 20.0


async def test_failure_rate_one_always_raises():
    client = StubCloudClient(failure_rate=1.0, rng=random.Random(7))
    with pytest.raises(ModelUnavailableError):
        await client.generate("this will fail")


async def test_failure_rate_zero_never_raises():
    client = StubCloudClient(failure_rate=0.0, rng=random.Random(3))
    for _ in range(20):
        await client.generate("this should never fail")


async def test_cost_scales_with_prompt_length():
    client = StubCloudClient(rng=random.Random(0))
    short = await client.generate("hi")
    long = await client.generate(" ".join(["word"] * 200))
    assert long.prompt_tokens > short.prompt_tokens


async def test_health_check_always_true():
    client = StubCloudClient()
    assert await client.health_check() is True
