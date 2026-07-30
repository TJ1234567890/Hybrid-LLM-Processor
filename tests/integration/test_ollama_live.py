"""Exercises OllamaClient against a real, running Ollama server. Skipped
automatically if one isn't reachable at HLP_OLLAMA_HOST (default
http://localhost:11434) -- see PROGRESS.md, not yet run on this machine.
"""

import pytest

from hybrid_llm_processor.config import settings
from hybrid_llm_processor.llm_clients import ModelUnavailableError, OllamaClient

pytestmark = pytest.mark.integration


@pytest.fixture
async def live_client():
    client = OllamaClient(settings.ollama_host, settings.ollama_model, timeout_s=settings.ollama_timeout_s)
    if not await client.health_check():
        await client.aclose()
        pytest.skip(f"No Ollama server reachable at {settings.ollama_host}")
    yield client
    await client.aclose()


async def test_generate_returns_nonempty_text(live_client: OllamaClient):
    response = await live_client.generate("Say 'hello' and nothing else.")
    assert response.text.strip() != ""
    assert response.backend == "local"
    assert response.latency_ms > 0


async def test_unknown_model_raises_model_unavailable():
    client = OllamaClient(settings.ollama_host, "definitely-not-a-real-model:latest", timeout_s=5.0)
    if not await client.health_check():
        await client.aclose()
        pytest.skip(f"No Ollama server reachable at {settings.ollama_host}")
    with pytest.raises(ModelUnavailableError):
        await client.generate("this should fail because the model doesn't exist")
    await client.aclose()
