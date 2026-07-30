import pytest

from hybrid_llm_processor.guardrails.audit_trail import AuditRecord, AuditTrail

pytestmark = pytest.mark.unit


async def test_record_and_fetch_round_trip(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    try:
        await audit.record(
            AuditRecord(
                request_id="req-1",
                segment_index=0,
                entity_types=["PERSON", "EMAIL_ADDRESS"],
                max_pii_score=0.87,
                destination="local",
                reason="pii_detected_above_threshold",
                redacted_text="[REDACTED 12 chars: EMAIL_ADDRESS, PERSON]",
                backend="local",
                model="llama3.1:8b",
                latency_ms=123.4,
                estimated_cost_usd=0.0,
                circuit_state=None,
            )
        )
        rows = await audit.fetch_all()
        assert len(rows) == 1
        row = rows[0]
        assert row["request_id"] == "req-1"
        assert row["destination"] == "local"
        assert row["max_pii_score"] == pytest.approx(0.87)
        assert "PERSON" in row["entity_types"]  # stored as JSON text
    finally:
        await audit.close()


async def test_multiple_records_accumulate(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    try:
        for i in range(5):
            await audit.record(
                AuditRecord(
                    request_id=f"req-{i}",
                    segment_index=0,
                    entity_types=[],
                    max_pii_score=0.0,
                    destination="cloud",
                    reason="low_sensitivity_routed_cloud",
                    redacted_text="hello world",
                )
            )
        rows = await audit.fetch_all()
        assert len(rows) == 5
    finally:
        await audit.close()


async def test_error_field_round_trips(tmp_path):
    """Regression test: found via live dashboard testing that a failed cloud+
    local call's actual error message was being silently discarded -- the
    audit trail (and AuditRecord) had no `error` column at all, only the
    generic `reason` constant. An auditor trying to answer "why was this
    blocked" from the trail alone had no way to find out. Now persisted.
    """
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    try:
        await audit.record(
            AuditRecord(
                request_id="req-err",
                segment_index=0,
                entity_types=["US_SSN"],
                max_pii_score=0.9,
                destination="blocked",
                reason="pii_detected_above_threshold+local_model_unavailable",
                redacted_text="[REDACTED 11 chars: US_SSN]",
                error="local backend unavailable; refusing to fail open to cloud",
            )
        )
        rows = await audit.fetch_all()
        assert rows[0]["error"] == "local backend unavailable; refusing to fail open to cloud"
    finally:
        await audit.close()


async def test_error_field_defaults_to_none_when_not_provided(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    try:
        await audit.record(
            AuditRecord(
                request_id="req-ok",
                segment_index=0,
                entity_types=[],
                max_pii_score=0.0,
                destination="cloud",
                reason="low_sensitivity_routed_cloud",
                redacted_text="hello",
            )
        )
        rows = await audit.fetch_all()
        assert rows[0]["error"] is None
    finally:
        await audit.close()


async def test_mean_logprob_field_round_trips(tmp_path):
    """The quality-escalation cascade's confidence signal must persist to the
    audit trail (the project's data-gathering pipeline), not just live in the
    in-memory RoutingDecision -- otherwise escalation trigger rate could
    never be measured after the fact.
    """
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    try:
        await audit.record(
            AuditRecord(
                request_id="req-escalated",
                segment_index=0,
                entity_types=[],
                max_pii_score=0.0,
                destination="cloud",
                reason="escalated_low_confidence_to_cloud:low_token_confidence",
                redacted_text="what's the capital of France?",
                mean_logprob=-3.4,
            )
        )
        rows = await audit.fetch_all()
        assert rows[0]["mean_logprob"] == pytest.approx(-3.4)
    finally:
        await audit.close()


async def test_mean_logprob_field_defaults_to_none_when_not_provided(tmp_path):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    try:
        await audit.record(
            AuditRecord(
                request_id="req-no-logprob",
                segment_index=0,
                entity_types=[],
                max_pii_score=0.0,
                destination="cloud",
                reason="low_sensitivity_routed_cloud",
                redacted_text="hello",
            )
        )
        rows = await audit.fetch_all()
        assert rows[0]["mean_logprob"] is None
    finally:
        await audit.close()


async def test_record_before_connect_raises():
    audit = AuditTrail("unused-path.db")
    with pytest.raises(RuntimeError):
        await audit.record(
            AuditRecord(
                request_id="x",
                segment_index=0,
                entity_types=[],
                max_pii_score=0.0,
                destination="cloud",
                reason="low_sensitivity_routed_cloud",
                redacted_text="hi",
            )
        )
