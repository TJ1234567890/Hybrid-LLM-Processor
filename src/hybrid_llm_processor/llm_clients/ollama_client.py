"""Local model backend: calls a running Ollama server.

Ollama serves one model instance through an internal FIFO queue per parallel
slot (see DECISIONS.md, "Local model serving: Ollama"). We cap our own
concurrency with a semaphore at `max_concurrent_local_calls` rather than firing
unbounded requests at it and letting them queue invisibly — that queueing is
exactly the kind of hidden latency spike a load test needs to catch, not mask.
"""

from __future__ import annotations

import asyncio
import time

import httpx

from hybrid_llm_processor.llm_clients.base import LLMClient, LLMResponse, ModelUnavailableError


class OllamaClient(LLMClient):
    backend = "local"

    def __init__(
        self,
        host: str,
        model: str,
        *,
        timeout_s: float = 30.0,
        max_concurrent_calls: int = 4,
        think: bool = False,
        request_logprobs: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        # `transport` lets tests inject an httpx.MockTransport so the client's
        # request-building/error-mapping logic can be verified without a real
        # Ollama server. Production code never passes this.
        #
        # `think=False` by default: measured directly against real Qwen3 14B
        # (see DECISIONS.md) -- with thinking enabled, a trivial one-word
        # answer took 2.3s warm (172 reasoning tokens before the real
        # 2-token answer); with thinking disabled, the same prompt took
        # 0.17-0.5s. For a routing decision that needs a fast, direct
        # completion, not a reasoning trace, this is the right default. Not
        # every Ollama-served model supports this field, but unsupported
        # models silently ignore unknown JSON keys rather than erroring.
        #
        # `request_logprobs=True` by default: confirmed empirically (live curl
        # against qwen3:14b, see DECISIONS.md) that Ollama v0.32.5+ returns a
        # real per-token `logprobs` array in the same /api/generate response
        # at no measured extra latency -- this is the raw signal the
        # quality-escalation cascade uses to detect a "weak" local answer,
        # for free, on the same call that already happened.
        self._host = host.rstrip("/")
        self._model = model
        self._timeout_s = timeout_s
        self._think = think
        self._request_logprobs = request_logprobs
        self._semaphore = asyncio.Semaphore(max_concurrent_calls)
        self._client = httpx.AsyncClient(base_url=self._host, timeout=timeout_s, transport=transport)

    async def generate(self, prompt: str, *, timeout_s: float | None = None) -> LLMResponse:
        started = time.perf_counter()
        async with self._semaphore:
            try:
                response = await self._client.post(
                    "/api/generate",
                    json={
                        "model": self._model,
                        "prompt": prompt,
                        "stream": False,
                        "think": self._think,
                        "logprobs": self._request_logprobs,
                    },
                    timeout=timeout_s or self._timeout_s,
                )
                response.raise_for_status()
            except httpx.TimeoutException as exc:
                raise ModelUnavailableError(f"Ollama request timed out: {exc}") from exc
            except httpx.ConnectError as exc:
                raise ModelUnavailableError(f"Ollama unreachable at {self._host}: {exc}") from exc
            except httpx.HTTPStatusError as exc:
                raise ModelUnavailableError(
                    f"Ollama returned {exc.response.status_code}: {exc.response.text[:200]}"
                ) from exc

        latency_ms = (time.perf_counter() - started) * 1000
        payload = response.json()
        # Mean log-probability across the answer's own tokens -- a free,
        # same-call confidence signal (closer to 0 = confident, more negative
        # = the model itself found the token surprising). `logprobs` is
        # absent for models/Ollama versions that don't support it, so this
        # stays None rather than a fabricated 0.0 in that case (a caller must
        # be able to tell "no signal" from "maximally confident").
        logprobs = payload.get("logprobs")
        mean_logprob = (
            sum(entry["logprob"] for entry in logprobs) / len(logprobs)
            if logprobs
            else None
        )
        return LLMResponse(
            text=payload.get("response", ""),
            model=self._model,
            backend=self.backend,
            latency_ms=latency_ms,
            prompt_tokens=payload.get("prompt_eval_count", 0),
            completion_tokens=payload.get("eval_count", 0),
            estimated_cost_usd=0.0,  # local compute: no per-token API cost
            mean_logprob=mean_logprob,
            done_reason=payload.get("done_reason"),
        )

    async def health_check(self) -> bool:
        try:
            response = await self._client.get("/api/tags", timeout=5.0)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        await self._client.aclose()
