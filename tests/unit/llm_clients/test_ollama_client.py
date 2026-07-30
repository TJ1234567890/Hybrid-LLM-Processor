"""Unit tests for OllamaClient's request building and error mapping, using
httpx.MockTransport so no real Ollama server is required. A separate
integration test (tests/integration/test_ollama_live.py) exercises this
against a real running Ollama instance and is skipped if one isn't reachable.
"""

import json

import httpx
import pytest

from hybrid_llm_processor.llm_clients import ModelUnavailableError, OllamaClient

pytestmark = pytest.mark.unit


def _client_with_handler(handler, **kwargs) -> OllamaClient:
    return OllamaClient(
        "http://ollama.local",
        "llama3.1:8b",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


async def test_think_false_by_default():
    """Regression test for a real measurement against Qwen3 14B (see
    DECISIONS.md): with thinking enabled, a trivial one-word prompt took 2.3s
    warm (172 reasoning tokens before a 2-token answer); with thinking
    disabled, 0.17-0.5s. Default must send think=false, not omit the field
    (which would fall back to whatever the model's own default is).
    """
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.read())
        return httpx.Response(200, json={"response": "ok"})

    client = _client_with_handler(handler)
    await client.generate("hi")

    assert captured["body"]["think"] is False


async def test_think_true_when_explicitly_requested():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.read())
        return httpx.Response(200, json={"response": "ok"})

    client = _client_with_handler(handler, think=True)
    await client.generate("hi")

    assert captured["body"]["think"] is True


async def test_generate_success_parses_response():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/generate"
        body = request.read()
        assert b"llama3.1:8b" in body
        return httpx.Response(
            200,
            json={"response": "Hello!", "prompt_eval_count": 5, "eval_count": 10},
        )

    client = _client_with_handler(handler)
    response = await client.generate("hi")

    assert response.text == "Hello!"
    assert response.backend == "local"
    assert response.prompt_tokens == 5
    assert response.completion_tokens == 10
    assert response.estimated_cost_usd == 0.0
    assert response.latency_ms >= 0.0


async def test_timeout_raises_model_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out", request=request)

    client = _client_with_handler(handler)
    with pytest.raises(ModelUnavailableError):
        await client.generate("hi")


async def test_connect_error_raises_model_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = _client_with_handler(handler)
    with pytest.raises(ModelUnavailableError):
        await client.generate("hi")


async def test_http_error_status_raises_model_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal server error")

    client = _client_with_handler(handler)
    with pytest.raises(ModelUnavailableError):
        await client.generate("hi")


async def test_health_check_true_on_200():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": []})

    client = _client_with_handler(handler)
    assert await client.health_check() is True


async def test_health_check_false_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = _client_with_handler(handler)
    assert await client.health_check() is False


async def test_concurrency_semaphore_caps_in_flight_requests():
    in_flight = 0
    max_observed = 0

    async def slow_handler_async(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, max_observed
        in_flight += 1
        max_observed = max(max_observed, in_flight)
        import asyncio

        await asyncio.sleep(0.02)
        in_flight -= 1
        return httpx.Response(200, json={"response": "ok"})

    import asyncio

    client = OllamaClient(
        "http://ollama.local",
        "llama3.1:8b",
        max_concurrent_calls=2,
        transport=httpx.MockTransport(slow_handler_async),
    )
    await asyncio.gather(*(client.generate(f"prompt {i}") for i in range(6)))
    assert max_observed <= 2
