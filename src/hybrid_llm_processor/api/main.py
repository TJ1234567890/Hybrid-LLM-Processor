"""Builds the real app from settings. Run with:
    .venv/Scripts/python.exe -m uvicorn hybrid_llm_processor.api.main:app --port 8000

Cloud arm is Gemini 2.5 Flash-Lite when `HLP_CLOUD_PROVIDER=gemini` and
`HLP_CLOUD_API_KEY` are set (see .env.example) -- approved 2026-07-29, see
DECISIONS.md. Falls back to StubCloudClient (no network calls, no real cost)
when no provider is configured, logged loudly so nobody mistakes stub numbers
for real ones.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

import structlog
from fastapi import FastAPI

from hybrid_llm_processor.api.app import create_app
from hybrid_llm_processor.complexity import TaskComplexityClassifier
from hybrid_llm_processor.config import settings
from hybrid_llm_processor.detector import PiiDetector
from hybrid_llm_processor.guardrails import AuditTrail, CircuitBreaker, CloudResourceGuard
from hybrid_llm_processor.llm_clients import GeminiCloudClient, OllamaClient, StubCloudClient
from hybrid_llm_processor.router import HybridRouter

logger = structlog.get_logger(__name__)

_audit_trail = AuditTrail(settings.audit_db_path)

_local_client = OllamaClient(
    settings.ollama_host,
    settings.ollama_model,
    timeout_s=settings.ollama_timeout_s,
    max_concurrent_calls=settings.max_concurrent_local_calls,
)

if not settings.cloud_provider:
    # Falsy check, not `is None`: an explicitly-set empty-string override
    # (used by scripts/run_load_test.py to force the stub regardless of what
    # .env has configured) must be treated the same as unset, or it falls
    # through to the `else` branch below and crashes at startup.
    logger.warning(
        "cloud_arm_using_stub_client",
        reason="no cloud provider configured (set HLP_CLOUD_PROVIDER + HLP_CLOUD_API_KEY)",
        implication="cloud-routed responses are simulated: no network calls, no real cost, "
        "and latency/quality numbers do NOT represent a real provider",
    )
    _cloud_client = StubCloudClient()
elif settings.cloud_provider == "gemini":
    if settings.cloud_api_key is None or not settings.cloud_api_key.get_secret_value():
        raise RuntimeError(
            "HLP_CLOUD_PROVIDER=gemini but HLP_CLOUD_API_KEY is empty or not set. Get a free "
            "key at https://aistudio.google.com/apikey and add it to .env (see .env.example)."
        )
    logger.warning(
        "cloud_arm_using_real_gemini_client",
        model=settings.cloud_model or "gemini-flash-lite-latest",
        implication="real API calls, real cost (or free-tier quota) -- see DECISIONS.md",
    )
    _cloud_client = GeminiCloudClient(
        api_key=settings.cloud_api_key.get_secret_value(),
        model=settings.cloud_model or "gemini-flash-lite-latest",
        timeout_s=settings.cloud_timeout_s,
    )
else:  # pragma: no cover - not reachable with a recognized provider value
    raise NotImplementedError(
        f"settings.cloud_provider={settings.cloud_provider!r} has no client wiring -- "
        "add it here, following the same pattern as the 'gemini' branch above"
    )

_circuit_breaker = CircuitBreaker(
    failure_threshold=settings.circuit_breaker_failure_threshold,
    window_s=settings.circuit_breaker_window_s,
    reset_timeout_s=settings.circuit_breaker_reset_timeout_s,
)
_local_circuit_breaker = CircuitBreaker(
    failure_threshold=settings.local_circuit_breaker_failure_threshold,
    window_s=settings.local_circuit_breaker_window_s,
    reset_timeout_s=settings.local_circuit_breaker_reset_timeout_s,
)
_resource_guard = CloudResourceGuard(
    max_concurrent_calls=settings.max_concurrent_cloud_calls,
    calls_per_minute=settings.cloud_calls_per_minute,
)
_detector = PiiDetector(entities=settings.pii_entities)
_complexity_classifier = TaskComplexityClassifier() if settings.enable_complexity_routing else None
if settings.enable_complexity_routing:
    logger.warning(
        "complexity_aware_routing_enabled",
        implication="non-sensitive segments classified 'simple' route local-first, not "
        "cloud-first -- see DECISIONS.md, 'Complexity-aware routing'",
    )
if settings.enable_quality_escalation:
    logger.warning(
        "quality_escalation_cascade_enabled",
        threshold=settings.quality_escalation_mean_logprob_threshold,
        implication="a local-first answer with low token-level confidence escalates to cloud "
        "-- see DECISIONS.md, 'Quality-check-and-escalate cascade'",
    )

_router = HybridRouter(
    detector=_detector,
    local_client=_local_client,
    cloud_client=_cloud_client,
    circuit_breaker=_circuit_breaker,
    resource_guard=_resource_guard,
    audit_trail=_audit_trail,
    sensitivity_threshold=settings.pii_route_local_threshold,
    local_circuit_breaker=_local_circuit_breaker,
    complexity_classifier=_complexity_classifier,
    enable_complexity_routing=settings.enable_complexity_routing,
    enable_quality_escalation=settings.enable_quality_escalation,
    quality_escalation_mean_logprob_threshold=settings.quality_escalation_mean_logprob_threshold,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await _audit_trail.connect()
    try:
        yield
    finally:
        await _audit_trail.close()
        await _local_client.aclose()


app = create_app(_router, _audit_trail, lifespan=lifespan)
