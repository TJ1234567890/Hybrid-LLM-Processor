"""FastAPI service wrapping HybridRouter -- this is what the load tester hits,
and what the React observability dashboard reads from.

`create_app(router, audit_trail)` takes already-constructed objects so tests
can inject fakes without paying spaCy/Ollama startup cost; `main.py` builds
the real ones from settings and exposes the app uvicorn actually serves.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from hybrid_llm_processor.api.schemas import (
    ProcessRequest,
    ProcessResponse,
    RecentActivityItem,
    SegmentResult,
    SummaryStats,
)
from hybrid_llm_processor.eval import build_cost_report, compute_latency_stats
from hybrid_llm_processor.guardrails import AuditTrail
from hybrid_llm_processor.router import HybridRouter


def create_app(
    router: HybridRouter,
    audit_trail: AuditTrail,
    *,
    lifespan: Callable[[FastAPI], Any] | None = None,
) -> FastAPI:
    app = FastAPI(title="Hybrid LLM Processor", lifespan=lifespan)

    # Read-only observability endpoints with no auth -- fine for a local demo
    # dashboard; a real deployment would restrict origins and add auth before
    # exposing routing/cost data over HTTP.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/process", response_model=ProcessResponse)
    async def process(request: ProcessRequest) -> ProcessResponse:
        decisions = await router.process(request.prompt)
        segments = [
            SegmentResult(
                segment_index=d.segment_index,
                is_sensitive=d.is_sensitive,
                max_pii_score=d.max_pii_score,
                entity_types=d.entity_types,
                destination=d.destination,
                reason=d.reason,
                backend=d.response.backend if d.response else None,
                model=d.response.model if d.response else None,
                response_text=d.response.text if d.response else None,
                latency_ms=d.response.latency_ms if d.response else None,
                estimated_cost_usd=d.response.estimated_cost_usd if d.response else None,
                error=d.error,
                mean_logprob=d.mean_logprob,
            )
            for d in decisions
        ]
        request_id = decisions[0].request_id if decisions else ""
        return ProcessResponse(request_id=request_id, segments=segments)

    @app.get("/stats/summary", response_model=SummaryStats)
    async def stats_summary() -> SummaryStats:
        rows = await audit_trail.fetch_all()
        cost = await build_cost_report(audit_trail)
        latency = compute_latency_stats(rows)
        kept_off_cloud = (
            (cost.local_count + cost.blocked_count) / cost.total_segments
            if cost.total_segments
            else 0.0
        )
        circuits = router.circuit_states
        return SummaryStats(
            total_segments=cost.total_segments,
            local_count=cost.local_count,
            cloud_count=cost.cloud_count,
            blocked_count=cost.blocked_count,
            local_fraction=cost.local_fraction,
            kept_off_cloud_fraction=kept_off_cloud,
            actual_cloud_cost_usd=cost.actual_cloud_cost_usd,
            all_cloud_counterfactual_cost_usd=cost.all_cloud_counterfactual_cost_usd,
            estimated_savings_usd=cost.estimated_savings_usd,
            latency_p50_ms=latency.p50_ms,
            latency_p95_ms=latency.p95_ms,
            latency_p99_ms=latency.p99_ms,
            circuit_state_cloud=circuits["cloud"],
            circuit_state_local=circuits["local"],
        )

    @app.get("/stats/recent", response_model=list[RecentActivityItem])
    async def stats_recent(limit: int = 50) -> list[RecentActivityItem]:
        rows = await audit_trail.fetch_all()
        rows = sorted(rows, key=lambda r: r["timestamp_utc"], reverse=True)[: max(0, min(limit, 500))]
        return [
            RecentActivityItem(
                timestamp_utc=r["timestamp_utc"],
                destination=r["destination"],
                reason=r["reason"],
                entity_types=json.loads(r["entity_types"]) if r["entity_types"] else [],
                max_pii_score=r["max_pii_score"],
                redacted_text=r["redacted_text"],
                backend=r["backend"],
                latency_ms=r["latency_ms"],
                estimated_cost_usd=r["estimated_cost_usd"],
                error=r["error"] if "error" in r.keys() else None,
                mean_logprob=r["mean_logprob"] if "mean_logprob" in r.keys() else None,
            )
            for r in rows
        ]

    return app
