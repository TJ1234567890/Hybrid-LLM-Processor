"""Real cloud backend: Google Gemini. Approved 2026-07-29 after the money-gate
research and user sign-off (see DECISIONS.md). Uses the official `google-genai`
SDK with a plain API key -- never hardcoded, always supplied by the caller
(read from settings/`.env`, gitignored; see config.py).

Only reached for segments the router has already classified as non-sensitive
-- see router.py's deny-by-default logic. This client has no special
knowledge of that; it just implements the same LLMClient interface as
OllamaClient and StubCloudClient.
"""

from __future__ import annotations

import time

from google import genai

from hybrid_llm_processor.llm_clients.base import LLMClient, LLMResponse, ModelUnavailableError

# Published pricing at the time of the money-gate decision (see DECISIONS.md).
# Not fetched dynamically -- re-verify against https://ai.google.dev/gemini-api/docs/pricing
# if this drifts, and note the change here.
_PRICE_PER_1M_PROMPT_TOKENS_USD = 0.10
_PRICE_PER_1M_COMPLETION_TOKENS_USD = 0.40


class GeminiCloudClient(LLMClient):
    backend = "cloud"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-flash-lite-latest",
        *,
        timeout_s: float = 20.0,
    ) -> None:
        self._model = model
        self._timeout_s = timeout_s
        self._client = genai.Client(api_key=api_key)

    async def generate(self, prompt: str, *, timeout_s: float | None = None) -> LLMResponse:
        started = time.perf_counter()
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=prompt,
            )
        except Exception as exc:  # noqa: BLE001 -- SDK raises several distinct
            # error types (auth, quota, network, timeout); all of them mean
            # "this call didn't work," and the router's contract only
            # distinguishes success from ModelUnavailableError.
            raise ModelUnavailableError(f"Gemini request failed: {exc}") from exc

        latency_ms = (time.perf_counter() - started) * 1000
        usage = response.usage_metadata
        prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
        completion_tokens = getattr(usage, "candidates_token_count", None) or 0
        cost = (
            prompt_tokens / 1_000_000 * _PRICE_PER_1M_PROMPT_TOKENS_USD
            + completion_tokens / 1_000_000 * _PRICE_PER_1M_COMPLETION_TOKENS_USD
        )
        return LLMResponse(
            text=response.text or "",
            model=self._model,
            backend=self.backend,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            estimated_cost_usd=cost,
        )

    async def health_check(self) -> bool:
        # Deliberately not a real API call: a live "ping" generation would
        # cost money (and burn free-tier quota) every time this is invoked.
        # Real reachability is exercised by generate() itself, guarded by the
        # router's circuit breaker.
        return True
