"""Shared interface every model backend (local, stub cloud, real cloud) implements.

Keeping this interface identical across backends is what lets the router, the
guardrail harness, the load tester, and the eval harness be built and fully
tested against a local model + a stub cloud client, then pointed at a real paid
API later by swapping one object — no other code changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar, Literal

from pydantic import BaseModel

Backend = Literal["local", "stub_cloud", "cloud"]


class LLMResponse(BaseModel):
    text: str
    model: str
    backend: Backend
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float = 0.0
    # Optional per-response confidence signal, populated only by backends that
    # can supply it cheaply from the same call (currently: OllamaClient, from
    # Ollama's own token-level logprobs -- confirmed empirically to cost no
    # extra latency, see DECISIONS.md). None for backends that don't support
    # it (Gemini, stub) -- callers must treat None as "no signal available",
    # not "confident."
    mean_logprob: float | None = None
    done_reason: str | None = None


class ModelUnavailableError(Exception):
    """Raised when a backend cannot serve a request (connection refused, timeout,
    non-2xx response). Callers (the router/circuit breaker) must treat this as a
    signal to fail toward the local-only path, never as an empty/successful response.
    """


class LLMClient(ABC):
    backend: ClassVar[Backend]

    @abstractmethod
    async def generate(self, prompt: str, *, timeout_s: float | None = None) -> LLMResponse:
        """Generate a completion for `prompt`. Raises ModelUnavailableError on failure;
        never returns a response object to signal failure.
        """

    @abstractmethod
    async def health_check(self) -> bool:
        """Cheap liveness probe used by the circuit breaker, not the hot path."""
