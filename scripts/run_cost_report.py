"""Reads an audit trail DB and prints the real local/cloud split + cost savings
computed from it -- the actual measurement behind the "lowered cloud API costs
through intelligent load balancing" resume bullet (see DECISIONS.md).

Usage: .venv/Scripts/python.exe scripts/run_cost_report.py [path/to/audit.db]
Defaults to data/load_test_audit.db (the DB produced by scripts/run_load_test.py).
"""

from __future__ import annotations

import asyncio
import sys

from hybrid_llm_processor.eval import build_cost_report
from hybrid_llm_processor.guardrails import AuditTrail


async def main(db_path: str) -> None:
    audit = AuditTrail(db_path)
    await audit.connect()
    try:
        report = await build_cost_report(audit)
    finally:
        await audit.close()

    print(f"Audit DB: {db_path}")
    print(f"Total segments: {report.total_segments}")
    print(f"  local:   {report.local_count}")
    print(f"  cloud:   {report.cloud_count}")
    print(f"  blocked: {report.blocked_count}")
    print(f"Local fraction: {report.local_fraction:.1%}")
    print()
    print(f"Actual cloud cost (stub pricing):            ${report.actual_cloud_cost_usd:.6f}")
    print(f"All-cloud counterfactual (same avg cost/seg): ${report.all_cloud_counterfactual_cost_usd:.6f}")
    print(f"Estimated savings from local routing:         ${report.estimated_savings_usd:.6f}")
    print(f"Avg cost per cloud segment:                   ${report.avg_cost_per_cloud_segment_usd:.6f}")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "data/load_test_audit.db"
    asyncio.run(main(path))
