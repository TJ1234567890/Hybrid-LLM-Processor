"""Unit tests for GeminiCloudClient's response parsing and error mapping,
mocking the SDK's generate_content call so no real API calls (and no real
cost or free-tier quota) are used. Real end-to-end validation against the
actual API happens separately, deliberately, in small numbers -- see
DECISIONS.md and reports/.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from hybrid_llm_processor.llm_clients import GeminiCloudClient, ModelUnavailableError

pytestmark = pytest.mark.unit


def _fake_response(text: str, prompt_tokens: int, completion_tokens: int) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(
            prompt_token_count=prompt_tokens, candidates_token_count=completion_tokens
        ),
    )


def _client_with_mocked_sdk(mock_generate: AsyncMock) -> GeminiCloudClient:
    client = GeminiCloudClient(api_key="fake-key-for-testing", model="gemini-2.5-flash-lite")
    client._client.aio.models.generate_content = mock_generate  # type: ignore[attr-defined]
    return client


async def test_generate_parses_response_and_computes_cost():
    mock_generate = AsyncMock(return_value=_fake_response("Hello!", 100, 200))
    client = _client_with_mocked_sdk(mock_generate)

    response = await client.generate("hi")

    assert response.text == "Hello!"
    assert response.backend == "cloud"
    assert response.model == "gemini-2.5-flash-lite"
    assert response.prompt_tokens == 100
    assert response.completion_tokens == 200
    # 100/1e6 * 0.10 + 200/1e6 * 0.40 = 0.00001 + 0.00008 = 0.00009
    assert response.estimated_cost_usd == pytest.approx(0.00009)
    mock_generate.assert_awaited_once_with(model="gemini-2.5-flash-lite", contents="hi")


async def test_generate_maps_sdk_exception_to_model_unavailable():
    mock_generate = AsyncMock(side_effect=RuntimeError("quota exceeded"))
    client = _client_with_mocked_sdk(mock_generate)

    with pytest.raises(ModelUnavailableError):
        await client.generate("hi")


async def test_missing_usage_metadata_fields_default_to_zero():
    response_without_usage = SimpleNamespace(text="ok", usage_metadata=None)
    mock_generate = AsyncMock(return_value=response_without_usage)
    client = _client_with_mocked_sdk(mock_generate)

    response = await client.generate("hi")

    assert response.prompt_tokens == 0
    assert response.completion_tokens == 0
    assert response.estimated_cost_usd == 0.0


async def test_health_check_never_makes_a_real_call():
    client = GeminiCloudClient(api_key="fake-key-for-testing")
    # No mocking needed: health_check must not touch the SDK at all.
    assert await client.health_check() is True
