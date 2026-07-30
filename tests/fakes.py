"""Shared test doubles. Router unit tests use these instead of the real
PiiDetector/OllamaClient so they run fast and without spaCy/Ollama installed --
the real detector and Ollama client each get their own dedicated tests.
"""

from __future__ import annotations

import time

from hybrid_llm_processor.complexity.classifier import ComplexityResult
from hybrid_llm_processor.detector import DetectionError, PiiFinding
from hybrid_llm_processor.llm_clients import LLMClient, LLMResponse, ModelUnavailableError


class FakeComplexityClassifier:
    """Stands in for TaskComplexityClassifier with a fixed, controllable label
    -- the real classifier's predictions on arbitrary test strings aren't
    guaranteed, so router tests need a deterministic double instead.
    """

    def __init__(self, label: str = "simple", confidence: float = 0.9) -> None:
        self._label = label
        self._confidence = confidence
        self.calls: list[str] = []

    def predict(self, text: str) -> ComplexityResult:
        self.calls.append(text)
        return ComplexityResult(label=self._label, confidence=self._confidence)


class FakeDetector:
    """Stands in for PiiDetector. Configure with either a fixed findings list
    or `raise_error=True` to simulate a broken detector (must fail closed).
    `sleep_s` simulates real Presidio/spaCy inference's CPU-bound blocking
    time -- used to catch the router accidentally calling analyze() directly
    on the event loop instead of via asyncio.to_thread (found via load testing:
    that bug serialized all concurrent requests behind each other).
    """

    def __init__(
        self,
        findings: list[PiiFinding] | None = None,
        *,
        raise_error: bool = False,
        sleep_s: float = 0.0,
    ) -> None:
        self._findings = findings or []
        self._raise_error = raise_error
        self._sleep_s = sleep_s
        self.calls: list[str] = []

    def analyze(self, text: str, *, language: str = "en") -> list[PiiFinding]:
        if self._sleep_s:
            time.sleep(self._sleep_s)  # blocking, like real spaCy CPU inference
        self.calls.append(text)
        if self._raise_error:
            raise DetectionError("simulated detector failure")
        return list(self._findings)


class FakeLLMClient(LLMClient):
    """Configurable fake backend. `fail_times` lets a test make the first N
    calls raise ModelUnavailableError before succeeding (or fail forever if
    `fail_times` is left as float('inf')).
    """

    def __init__(
        self,
        backend: str = "local",
        *,
        model: str = "fake-model",
        fail_times: float = 0,
        latency_ms: float = 5.0,
        cost_usd: float = 0.0,
        response_text: str | None = None,
        mean_logprob: float | None = None,
        done_reason: str | None = None,
    ) -> None:
        self.backend = backend  # type: ignore[assignment]
        self._model = model
        self._fail_times = fail_times
        self._latency_ms = latency_ms
        self._cost_usd = cost_usd
        self._response_text = response_text
        self._mean_logprob = mean_logprob
        self._done_reason = done_reason
        self.call_count = 0
        self.prompts: list[str] = []

    async def generate(self, prompt: str, *, timeout_s: float | None = None) -> LLMResponse:
        self.call_count += 1
        self.prompts.append(prompt)
        if self.call_count <= self._fail_times:
            raise ModelUnavailableError(f"simulated failure #{self.call_count}")
        return LLMResponse(
            text=self._response_text if self._response_text is not None else f"echo: {prompt}",
            model=self._model,
            backend=self.backend,  # type: ignore[arg-type]
            latency_ms=self._latency_ms,
            prompt_tokens=len(prompt.split()),
            completion_tokens=len(prompt.split()),
            estimated_cost_usd=self._cost_usd,
            mean_logprob=self._mean_logprob,
            done_reason=self._done_reason,
        )

    async def health_check(self) -> bool:
        return self._fail_times == 0
