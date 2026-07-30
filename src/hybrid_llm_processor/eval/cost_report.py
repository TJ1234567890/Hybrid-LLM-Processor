"""Cost/resource-savings reporting: reads the audit trail (the actual routing
history the system produced) and computes what the local/cloud split actually
saved, in dollar terms -- never an assumed split, always the one the router
actually made, priced using whatever each cloud call's `estimated_cost_usd`
already recorded (see `build_cost_report` below for why no separate pricing
parameter is needed here).

Two numbers this produces map directly to the two vague resume bullets that
needed real measurement (see DECISIONS.md):
  - "lowered cloud API costs ... through intelligent load balancing":
    `local_fraction` and `estimated_savings_usd` (real split vs. an all-cloud
    counterfactual at the same configured per-token pricing).
  - CPU/local-resource usage is tracked separately by `resource_monitor.py`
    (psutil sampling during a load-test run), reported alongside this.
"""

from __future__ import annotations

from dataclasses import dataclass

from hybrid_llm_processor.guardrails import AuditTrail


@dataclass
class CostReport:
    total_segments: int
    local_count: int
    cloud_count: int
    blocked_count: int
    local_fraction: float
    actual_cloud_cost_usd: float
    all_cloud_counterfactual_cost_usd: float
    estimated_savings_usd: float
    avg_cost_per_cloud_segment_usd: float


async def build_cost_report(audit_trail: AuditTrail) -> CostReport:
    # Cost comes straight from `estimated_cost_usd` already stored per audit
    # record -- computed at request time by whichever LLM client was active
    # (StubCloudClient's simulated pricing today; a real client's real pricing
    # once the money gate resolves and the audit trail accumulates real runs).
    # No separate pricing parameters here: re-running this after swapping in a
    # real client automatically reflects real pricing, with no risk of the
    # report using different numbers than what actually happened.
    rows = await audit_trail.fetch_all()
    total = len(rows)
    local_count = sum(1 for r in rows if r["destination"] == "local")
    cloud_count = sum(1 for r in rows if r["destination"] == "cloud")
    blocked_count = sum(1 for r in rows if r["destination"] == "blocked")

    actual_cloud_cost = sum(
        (r["estimated_cost_usd"] or 0.0) for r in rows if r["destination"] == "cloud"
    )

    # Counterfactual: what would it have cost if every LOCAL segment had
    # instead been sent to the cloud arm, at the same configured pricing?
    # We don't have real token counts for segments that never left the
    # machine, so we approximate using the average tokens-per-cloud-segment
    # actually observed in this run -- an approximation, stated as one.
    cloud_rows = [r for r in rows if r["destination"] == "cloud" and r["latency_ms"] is not None]
    if cloud_rows:
        avg_cost_per_cloud_segment = actual_cloud_cost / len(cloud_rows)
    else:
        avg_cost_per_cloud_segment = 0.0

    would_be_cloud_cost_for_local_segments = local_count * avg_cost_per_cloud_segment
    all_cloud_counterfactual = actual_cloud_cost + would_be_cloud_cost_for_local_segments

    savings = all_cloud_counterfactual - actual_cloud_cost

    return CostReport(
        total_segments=total,
        local_count=local_count,
        cloud_count=cloud_count,
        blocked_count=blocked_count,
        local_fraction=(local_count / total) if total else 0.0,
        actual_cloud_cost_usd=actual_cloud_cost,
        all_cloud_counterfactual_cost_usd=all_cloud_counterfactual,
        estimated_savings_usd=savings,
        avg_cost_per_cloud_segment_usd=avg_cost_per_cloud_segment,
    )
