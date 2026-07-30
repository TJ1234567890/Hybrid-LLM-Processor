"""Placeholder cloud backend. Makes NO network calls and costs NO real money.

This exists purely so the router, guardrail harness, load tester, and eval
pipeline can be built and exercised end-to-end *before* a real cloud provider
is chosen and approved (see DECISIONS.md, "Cloud LLM provider: not yet chosen").

`backend = "stub_cloud"` is deliberately distinct from the real client's future
`backend = "cloud"` so a report generator can never conflate simulated numbers
with real measured ones -- any code that aggregates results must branch on this
field, not assume all non-local responses are real.
"""

from __future__ import annotations

import asyncio
import random

from hybrid_llm_processor.llm_clients.base import LLMClient, LLMResponse, ModelUnavailableError


class StubCloudClient(LLMClient):
    backend = "stub_cloud"

    def __init__(
        self,
        *,
        model_name: str = "stub-cloud-model",
        simulated_latency_ms: tuple[float, float] = (200.0, 600.0),
        cost_per_1k_prompt_tokens: float = 0.003,
        cost_per_1k_completion_tokens: float = 0.015,
        failure_rate: float = 0.0,
        max_concurrent_calls: int = 8,
        rng: random.Random | None = None,
    ) -> None:
        self._model_name = model_name
        self._latency_range = simulated_latency_ms
        self._cost_per_1k_prompt = cost_per_1k_prompt_tokens
        self._cost_per_1k_completion = cost_per_1k_completion_tokens
        self._failure_rate = failure_rate
        self._semaphore = asyncio.Semaphore(max_concurrent_calls)
        self._rng = rng or random.Random()

    async def generate(self, prompt: str, *, timeout_s: float | None = None) -> LLMResponse:
        async with self._semaphore:
            latency_ms = self._rng.uniform(*self._latency_range)
            await asyncio.sleep(latency_ms / 1000)

            if self._rng.random() < self._failure_rate:
                raise ModelUnavailableError("stub_cloud: simulated failure (failure_rate)")

            # Word count as a rough token proxy -- adequate for exercising the
            # cost-estimation code path with a stub; a real client will report
            # actual provider-returned token counts instead of approximating.
            prompt_tokens = max(1, len(prompt.split()))
            completion_tokens = max(1, int(prompt_tokens * self._rng.uniform(0.5, 1.5)))
            cost = (
                prompt_tokens / 1000 * self._cost_per_1k_prompt
                + completion_tokens / 1000 * self._cost_per_1k_completion
            )

            return LLMResponse(
                text=f"[stub_cloud placeholder response, {completion_tokens} simulated tokens]",
                model=self._model_name,
                backend=self.backend,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                estimated_cost_usd=cost,
            )

    async def health_check(self) -> bool:
        return True
