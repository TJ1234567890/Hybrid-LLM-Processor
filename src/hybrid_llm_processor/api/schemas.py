from __future__ import annotations

from pydantic import BaseModel

from hybrid_llm_processor.router import Destination


class ProcessRequest(BaseModel):
    prompt: str


class SegmentResult(BaseModel):
    segment_index: int
    is_sensitive: bool
    max_pii_score: float
    entity_types: list[str]
    destination: Destination
    reason: str
    backend: str | None = None
    model: str | None = None
    response_text: str | None = None
    latency_ms: float | None = None
    estimated_cost_usd: float | None = None
    error: str | None = None
    mean_logprob: float | None = None


class ProcessResponse(BaseModel):
    request_id: str
    segments: list[SegmentResult]


class SummaryStats(BaseModel):
    total_segments: int
    local_count: int
    cloud_count: int
    blocked_count: int
    local_fraction: float
    kept_off_cloud_fraction: float  # (local + blocked) / total -- see cost_report caveat
    actual_cloud_cost_usd: float
    all_cloud_counterfactual_cost_usd: float
    estimated_savings_usd: float
    latency_p50_ms: float
    latency_p95_ms: float
    latency_p99_ms: float
    circuit_state_cloud: str
    circuit_state_local: str


class RecentActivityItem(BaseModel):
    timestamp_utc: str
    destination: str
    reason: str
    entity_types: list[str]
    max_pii_score: float
    redacted_text: str
    backend: str | None
    latency_ms: float | None
    estimated_cost_usd: float | None
    error: str | None
    mean_logprob: float | None = None
