"""Latency percentile computation from audit-trail rows -- same percentile
convention as scripts/run_load_test.py, applied to real accumulated history
instead of a single load-test run.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class LatencyStats:
    count: int
    p50_ms: float
    p95_ms: float
    p99_ms: float


def compute_latency_stats(rows: list[dict]) -> LatencyStats:
    latencies = sorted(r["latency_ms"] for r in rows if r.get("latency_ms") is not None)
    if not latencies:
        return LatencyStats(count=0, p50_ms=0.0, p95_ms=0.0, p99_ms=0.0)

    def pct(p: float) -> float:
        index = min(len(latencies) - 1, int(len(latencies) * p))
        return latencies[index]

    return LatencyStats(
        count=len(latencies), p50_ms=pct(0.50), p95_ms=pct(0.95), p99_ms=pct(0.99)
    )
