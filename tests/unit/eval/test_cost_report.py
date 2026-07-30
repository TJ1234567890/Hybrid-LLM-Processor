import pytest

from hybrid_llm_processor.eval import build_cost_report
from hybrid_llm_processor.guardrails import AuditRecord, AuditTrail

pytestmark = pytest.mark.unit


async def _seed(audit: AuditTrail, records: list[AuditRecord]) -> None:
    for record in records:
        await audit.record(record)


def _record(destination: str, cost: float | None = None) -> AuditRecord:
    return AuditRecord(
        request_id="r",
        segment_index=0,
        entity_types=[],
        max_pii_score=0.0,
        destination=destination,
        reason="test",
        redacted_text="text",
        backend="stub_cloud" if destination == "cloud" else "local",
        estimated_cost_usd=cost,
        latency_ms=100.0 if destination == "cloud" else None,
    )


async def test_empty_audit_trail_yields_zeroed_report(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    report = await build_cost_report(audit)
    assert report.total_segments == 0
    assert report.local_fraction == 0.0
    assert report.estimated_savings_usd == 0.0
    await audit.close()


async def test_counts_by_destination(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    await _seed(
        audit,
        [
            _record("local"),
            _record("local"),
            _record("cloud", cost=0.01),
            _record("blocked"),
        ],
    )
    report = await build_cost_report(audit)
    assert report.total_segments == 4
    assert report.local_count == 2
    assert report.cloud_count == 1
    assert report.blocked_count == 1
    assert report.local_fraction == pytest.approx(0.5)
    await audit.close()


async def test_savings_computed_from_actual_cloud_cost(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    # 1 cloud segment costing $0.02, 3 local segments that (per the average
    # cloud cost observed) would have cost 3 * $0.02 = $0.06 if sent to cloud.
    await _seed(
        audit,
        [
            _record("cloud", cost=0.02),
            _record("local"),
            _record("local"),
            _record("local"),
        ],
    )
    report = await build_cost_report(audit)
    assert report.actual_cloud_cost_usd == pytest.approx(0.02)
    assert report.all_cloud_counterfactual_cost_usd == pytest.approx(0.08)
    assert report.estimated_savings_usd == pytest.approx(0.06)
    await audit.close()


async def test_all_local_run_has_zero_actual_cost_but_positive_counterfactual_is_zero_without_cloud_baseline(
    tmp_path,
):
    # With no cloud segments at all, there's no observed cloud cost to
    # extrapolate a counterfactual from -- savings should be reported as 0,
    # not a divide-by-zero or a fabricated number.
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    await _seed(audit, [_record("local"), _record("local")])
    report = await build_cost_report(audit)
    assert report.actual_cloud_cost_usd == 0.0
    assert report.estimated_savings_usd == 0.0
    await audit.close()
