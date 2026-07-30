import asyncio
import time

import pytest

from hybrid_llm_processor.detector import PiiFinding
from hybrid_llm_processor.guardrails import AuditTrail, CircuitBreaker, CloudResourceGuard
from hybrid_llm_processor.router import HybridRouter
from tests.fakes import FakeComplexityClassifier, FakeDetector, FakeLLMClient

pytestmark = pytest.mark.unit


def _finding(entity_type: str = "US_SSN", score: float = 0.95, *, start: int = 0, end: int = 5) -> PiiFinding:
    return PiiFinding(entity_type=entity_type, start=start, end=end, score=score, text="")


# Sentinel distinct from None: `cloud_client=None` is a meaningful test input
# ("no cloud arm configured"), so the "caller didn't pass this" default must
# be something else, or that case collapses into "use the default fake".
_NOT_PROVIDED = object()


async def _make_router(
    tmp_path,
    *,
    detector: FakeDetector | None = None,
    local_client: FakeLLMClient | None = None,
    cloud_client: FakeLLMClient | None = _NOT_PROVIDED,  # type: ignore[assignment]
    circuit_breaker: CircuitBreaker | None = None,
    resource_guard: CloudResourceGuard | None = None,
    sensitivity_threshold: float = 0.4,
    local_circuit_breaker: CircuitBreaker | None = None,
    complexity_classifier: FakeComplexityClassifier | None = None,
    enable_complexity_routing: bool = False,
    enable_quality_escalation: bool = False,
    quality_escalation_mean_logprob_threshold: float = -1.0,
):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    router = HybridRouter(
        detector=detector or FakeDetector(),
        local_client=local_client or FakeLLMClient(backend="local"),
        cloud_client=cloud_client if cloud_client is not _NOT_PROVIDED else FakeLLMClient(backend="stub_cloud"),
        circuit_breaker=circuit_breaker or CircuitBreaker(failure_threshold=5, window_s=60, reset_timeout_s=60),
        resource_guard=resource_guard or CloudResourceGuard(max_concurrent_calls=8, calls_per_minute=1000),
        audit_trail=audit,
        sensitivity_threshold=sensitivity_threshold,
        local_circuit_breaker=local_circuit_breaker
        or CircuitBreaker(failure_threshold=5, window_s=60, reset_timeout_s=60),
        complexity_classifier=complexity_classifier,
        enable_complexity_routing=enable_complexity_routing,
        enable_quality_escalation=enable_quality_escalation,
        quality_escalation_mean_logprob_threshold=quality_escalation_mean_logprob_threshold,
    )
    return router, audit


async def test_low_sensitivity_routes_to_cloud(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    router, audit = await _make_router(tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud)

    decisions = await router.process("What's the weather like today?")

    assert len(decisions) == 1
    assert decisions[0].destination == "cloud"
    assert cloud.call_count == 1
    assert local.call_count == 0
    await audit.close()


async def test_pii_above_threshold_never_reaches_cloud(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    detector = FakeDetector([_finding(score=0.9)])
    router, audit = await _make_router(tmp_path, detector=detector, local_client=local, cloud_client=cloud)

    decisions = await router.process("hello")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "pii_detected_above_threshold"
    assert cloud.call_count == 0, "sensitive content must never be sent to the cloud client"
    assert local.call_count == 1
    await audit.close()


async def test_detector_failure_fails_closed_to_local(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    detector = FakeDetector(raise_error=True)
    router, audit = await _make_router(tmp_path, detector=detector, local_client=local, cloud_client=cloud)

    decisions = await router.process("this looks totally harmless")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "detector_error_fail_closed"
    assert cloud.call_count == 0, "a broken detector must never result in a cloud send"
    await audit.close()


async def test_no_cloud_client_configured_routes_everything_local(tmp_path):
    local = FakeLLMClient(backend="local")
    router, audit = await _make_router(tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=None)

    decisions = await router.process("anything at all")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "cloud_arm_not_configured"
    assert local.call_count == 1
    await audit.close()


async def test_cloud_failure_degrades_to_local(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud", fail_times=float("inf"))
    local = FakeLLMClient(backend="local")
    router, audit = await _make_router(tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud)

    decisions = await router.process("low sensitivity prompt")

    assert decisions[0].destination == "local"
    assert "cloud_failed_fallback_local" in decisions[0].reason
    assert local.call_count == 1
    await audit.close()


async def test_sensitive_content_blocked_not_leaked_when_local_unavailable(tmp_path):
    """The critical guarantee: if PII is detected and the local model is down,
    the segment must be BLOCKED, never silently sent to the cloud arm.
    """
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", fail_times=float("inf"))
    prompt = "sensitive content, local model is down"
    # Finding spans the entire prompt so segmentation produces exactly one
    # (fully sensitive) segment -- otherwise any leftover non-sensitive tail
    # would legitimately be routed to cloud, which isn't what this test means
    # to exercise (it found this exact bug on first run: a 5-char finding
    # against a 39-char prompt left a real 34-char segment eligible for cloud).
    detector = FakeDetector([_finding(score=0.9, start=0, end=len(prompt))])
    router, audit = await _make_router(tmp_path, detector=detector, local_client=local, cloud_client=cloud)

    decisions = await router.process(prompt)

    assert decisions[0].destination == "blocked"
    assert cloud.call_count == 0, "must never fail open to cloud when local is unavailable"

    # Regression check: the error detail must actually reach the audit trail,
    # not just the in-memory decision -- found via live testing that this
    # silently discarded the real failure reason (see DECISIONS.md).
    rows = await audit.fetch_all()
    assert rows[0]["error"] == "local backend unavailable; refusing to fail open to cloud"
    await audit.close()


async def test_circuit_breaker_stops_calling_cloud_after_repeated_failures(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud", fail_times=float("inf"))
    local = FakeLLMClient(backend="local")
    breaker = CircuitBreaker(failure_threshold=2, window_s=60, reset_timeout_s=3600)
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud, circuit_breaker=breaker
    )

    for _ in range(5):
        await router.process("low sensitivity prompt")

    # Only the first 2 requests should have actually reached the cloud client;
    # once the breaker trips it must short-circuit further attempts.
    assert cloud.call_count == 2
    assert local.call_count == 5
    await audit.close()


async def test_resource_guard_blocks_cloud_when_rate_exceeded(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    guard = CloudResourceGuard(max_concurrent_calls=8, calls_per_minute=1)
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud, resource_guard=guard
    )

    await router.process("first prompt")
    decisions = await router.process("second prompt")

    assert cloud.call_count == 1
    assert decisions[0].destination == "local"
    assert "resource_exhausted" in decisions[0].reason
    await audit.close()


async def test_every_segment_is_audited(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    router, audit = await _make_router(tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud)

    await router.process("prompt one")
    await router.process("prompt two")

    rows = await audit.fetch_all()
    assert len(rows) == 2
    assert all(row["destination"] == "cloud" for row in rows)
    await audit.close()


async def test_detector_call_does_not_serialize_concurrent_requests(tmp_path):
    """Regression test for a real bug found via load testing: PiiDetector.analyze()
    is synchronous, CPU-bound spaCy inference. Calling it directly inside the
    async process() method blocks the event loop for the full inference
    duration, so N concurrent requests take N times as long instead of running
    concurrently -- exactly the collapse the load test measured at concurrency
    50/100 (p95 latency pinned at the client timeout, ~0% accuracy). The fix is
    `asyncio.to_thread`; this test would fail against the pre-fix code (5
    requests at 0.2s "inference" each would take >=1.0s if serialized).
    """
    detector = FakeDetector([], sleep_s=0.2)
    router, audit = await _make_router(tmp_path, detector=detector)

    started = time.perf_counter()
    await asyncio.gather(*(router.process(f"prompt {i}") for i in range(5)))
    elapsed = time.perf_counter() - started

    assert elapsed < 0.8, (
        f"5 concurrent requests with a 0.2s detector call took {elapsed:.2f}s -- "
        "looks like the detector call is blocking the event loop again"
    )
    await audit.close()


async def test_local_circuit_breaker_stops_calling_local_after_repeated_failures(tmp_path):
    """Regression test for a real finding from load testing: a dead local
    model (e.g. Ollama unreachable) means every request pays a full failed
    connection attempt -- which in this project's sandboxed dev environment
    measured 2-4 SECONDS per attempt (see DECISIONS.md), not milliseconds.
    Without a breaker on the local arm, N failed attempts cost N times that
    penalty. After the breaker trips, further attempts must fail fast without
    even calling the local client.
    """
    local = FakeLLMClient(backend="local", fail_times=float("inf"))
    breaker = CircuitBreaker(failure_threshold=2, window_s=60, reset_timeout_s=3600)
    detector = FakeDetector([_finding(score=0.9, start=0, end=100)])  # force local for every segment
    router, audit = await _make_router(
        tmp_path, detector=detector, local_client=local, local_circuit_breaker=breaker
    )

    for _ in range(5):
        await router.process("some sensitive content that forces the local path")

    # Only the first 2 attempts should have actually reached the local client;
    # the breaker should short-circuit the remaining 3.
    assert local.call_count == 2


async def test_complexity_routing_off_by_default_ignores_classifier(tmp_path):
    """Even if a complexity classifier is provided, it must not be consulted
    (and default behavior must not change) unless enable_complexity_routing
    is explicitly set -- this is what makes the feature safe to add without
    touching any already-validated default routing behavior.
    """
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=False,
    )

    decisions = await router.process("what's a good banana bread recipe?")

    assert decisions[0].destination == "cloud"
    assert classifier.calls == []
    await audit.close()


async def test_simple_complexity_routes_local_when_enabled(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "low_complexity_routed_local"
    assert cloud.call_count == 0
    await audit.close()


async def test_complex_complexity_still_routes_cloud_when_enabled(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    classifier = FakeComplexityClassifier(label="complex")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
    )

    decisions = await router.process("design a distributed rate limiter")

    assert decisions[0].destination == "cloud"
    assert decisions[0].reason == "low_sensitivity_routed_cloud"
    assert local.call_count == 0
    await audit.close()


async def test_simple_complexity_falls_back_to_cloud_when_local_fails(tmp_path):
    """Unlike the sensitive path, a failed local attempt for a low-complexity
    segment must fall back to cloud, not block -- there was never a privacy
    reason to keep this segment off cloud in the first place.
    """
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", fail_times=float("inf"))
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "cloud"
    assert decisions[0].reason == "local_failed_fallback_cloud"
    assert cloud.call_count == 1
    await audit.close()


async def test_complexity_classifier_never_consulted_for_sensitive_segments(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local")
    classifier = FakeComplexityClassifier(label="simple")
    detector = FakeDetector([_finding(score=0.9, start=0, end=100)])
    router, audit = await _make_router(
        tmp_path, detector=detector, local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
    )

    decisions = await router.process("some sensitive content")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "pii_detected_above_threshold"
    assert classifier.calls == []  # sensitivity short-circuits before complexity is ever checked
    await audit.close()


async def test_quality_escalation_off_by_default_ignores_low_confidence_local_answer(tmp_path):
    """Even a very low-confidence local answer must not escalate unless
    enable_quality_escalation is explicitly set -- mirrors the same
    off-by-default safety pattern as complexity routing.
    """
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", mean_logprob=-9.0, done_reason="stop")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=False,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "low_complexity_routed_local"
    assert cloud.call_count == 0
    await audit.close()


async def test_low_confidence_local_answer_escalates_to_cloud_when_enabled(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", mean_logprob=-9.0, done_reason="stop")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=True,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "cloud"
    assert "escalated_low_confidence_to_cloud" in decisions[0].reason
    assert "low_token_confidence" in decisions[0].reason
    assert local.call_count == 1
    assert cloud.call_count == 1
    await audit.close()


async def test_confident_local_answer_does_not_escalate_when_enabled(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", mean_logprob=-0.01, done_reason="stop")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=True,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "low_complexity_routed_local"
    assert cloud.call_count == 0
    await audit.close()


async def test_escalation_keeps_weak_local_answer_when_cloud_also_fails(tmp_path):
    """A weak local answer is still a real answer -- if the cloud escalation
    attempt itself fails, keep the weak local response rather than blocking
    a segment that was never privacy-restricted in the first place.
    """
    cloud = FakeLLMClient(backend="stub_cloud", fail_times=float("inf"))
    local = FakeLLMClient(backend="local", mean_logprob=-9.0, done_reason="stop")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=True,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "local"
    assert "escalation_failed_kept_weak_local_answer" in decisions[0].reason
    assert local.call_count == 1
    assert cloud.call_count == 1
    await audit.close()


async def test_truncated_local_answer_escalates_even_with_high_logprob(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", mean_logprob=-0.01, done_reason="length")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=True,
    )

    decisions = await router.process("what's the capital of France?")

    assert decisions[0].destination == "cloud"
    assert "truncated_by_max_tokens" in decisions[0].reason
    await audit.close()


async def test_quality_escalation_never_applies_to_sensitive_segments(tmp_path):
    """The critical safety guarantee for this whole feature: a sensitive
    segment forced local must NEVER be escalated to cloud, no matter how low
    its confidence score is. Escalation logic only exists inside
    _route_local_first, which sensitivity-forced segments never reach --
    this proves it, rather than trusting the code shape alone.
    """
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", mean_logprob=-9.0, done_reason="length")
    classifier = FakeComplexityClassifier(label="simple")
    detector = FakeDetector([_finding(score=0.9, start=0, end=100)])
    router, audit = await _make_router(
        tmp_path, detector=detector, local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=True,
    )

    decisions = await router.process("some sensitive content that happens to get a weak local answer")

    assert decisions[0].destination == "local"
    assert decisions[0].reason == "pii_detected_above_threshold"
    assert cloud.call_count == 0, "sensitive content must never escalate to cloud regardless of confidence"
    assert classifier.calls == []
    await audit.close()


async def test_quality_escalation_records_mean_logprob_in_audit_trail(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    local = FakeLLMClient(backend="local", mean_logprob=-9.0, done_reason="stop")
    classifier = FakeComplexityClassifier(label="simple")
    router, audit = await _make_router(
        tmp_path, detector=FakeDetector([]), local_client=local, cloud_client=cloud,
        complexity_classifier=classifier, enable_complexity_routing=True,
        enable_quality_escalation=True,
    )

    await router.process("what's the capital of France?")

    rows = await audit.fetch_all()
    assert rows[0]["mean_logprob"] == pytest.approx(-9.0)
    await audit.close()
