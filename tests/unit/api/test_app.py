import httpx
import pytest

from hybrid_llm_processor.api import create_app
from hybrid_llm_processor.detector import PiiFinding
from hybrid_llm_processor.guardrails import AuditTrail, CircuitBreaker, CloudResourceGuard
from hybrid_llm_processor.router import HybridRouter
from tests.fakes import FakeDetector, FakeLLMClient

pytestmark = pytest.mark.unit


async def _make_client(tmp_path, *, detector=None, local_client=None, cloud_client=None):
    audit = AuditTrail(str(tmp_path / "audit.db"))
    await audit.connect()
    router = HybridRouter(
        detector=detector or FakeDetector([]),
        local_client=local_client or FakeLLMClient(backend="local"),
        cloud_client=cloud_client if cloud_client is not None else FakeLLMClient(backend="stub_cloud"),
        circuit_breaker=CircuitBreaker(failure_threshold=5, window_s=60, reset_timeout_s=60),
        resource_guard=CloudResourceGuard(max_concurrent_calls=8, calls_per_minute=1000),
        audit_trail=audit,
        sensitivity_threshold=0.4,
    )
    app = create_app(router, audit)
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    return client, audit


async def test_health_endpoint(tmp_path):
    client, audit = await _make_client(tmp_path)
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    await audit.close()


async def test_process_low_sensitivity_routes_to_cloud(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    client, audit = await _make_client(tmp_path, cloud_client=cloud)

    response = await client.post("/process", json={"prompt": "what's a good banana bread recipe?"})

    assert response.status_code == 200
    body = response.json()
    assert len(body["segments"]) == 1
    assert body["segments"][0]["destination"] == "cloud"
    assert body["request_id"]
    await audit.close()


async def test_process_reports_which_model_handled_each_segment(tmp_path):
    """The dashboard's post-send routing feedback needs to say which LLM
    actually answered, not just which arm (local/cloud) -- this is the field
    it reads.
    """
    cloud = FakeLLMClient(backend="stub_cloud", model="gemini-flash-lite-latest")
    local = FakeLLMClient(backend="local", model="qwen3:14b")
    finding = PiiFinding(entity_type="US_SSN", start=0, end=5, score=0.9, text="")
    detector = FakeDetector([finding])
    client, audit = await _make_client(tmp_path, detector=detector, local_client=local, cloud_client=cloud)

    response = await client.post("/process", json={"prompt": "12345 rest is benign text"})

    body = response.json()
    segments = {s["destination"]: s["model"] for s in body["segments"]}
    assert segments["local"] == "qwen3:14b"
    assert segments["cloud"] == "gemini-flash-lite-latest"
    await audit.close()


async def test_process_returns_the_actual_model_answer_text(tmp_path):
    """The dashboard needs to show what was actually said, not just where the
    segment was routed -- this is the field it reads. Safe to return even
    for a sensitive segment, since that segment's answer came from the LOCAL
    model only (never left the machine); showing it back in the requester's
    own browser doesn't touch the cloud-leak guarantee.
    """
    client, audit = await _make_client(tmp_path)
    response = await client.post("/process", json={"prompt": "what's the weather like"})

    body = response.json()
    assert body["segments"][0]["response_text"] == "echo: what's the weather like"
    await audit.close()


async def test_process_sensitive_content_never_reaches_cloud(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud")
    finding = PiiFinding(entity_type="US_SSN", start=0, end=100, score=0.9, text="")
    detector = FakeDetector([finding])
    client, audit = await _make_client(tmp_path, detector=detector, cloud_client=cloud)

    response = await client.post("/process", json={"prompt": "my ssn is 234-56-7890"})

    assert response.status_code == 200
    body = response.json()
    assert body["segments"][0]["destination"] == "local"
    assert cloud.call_count == 0
    await audit.close()


async def test_process_empty_prompt_returns_empty_segments(tmp_path):
    client, audit = await _make_client(tmp_path)
    response = await client.post("/process", json={"prompt": ""})
    assert response.status_code == 200
    assert response.json()["segments"] == []
    await audit.close()


async def test_process_rejects_missing_prompt_field(tmp_path):
    client, audit = await _make_client(tmp_path)
    response = await client.post("/process", json={})
    assert response.status_code == 422
    await audit.close()


async def test_stats_summary_reflects_real_routing_history(tmp_path):
    cloud = FakeLLMClient(backend="stub_cloud", cost_usd=0.001)
    finding = PiiFinding(entity_type="US_SSN", start=0, end=100, score=0.9, text="")
    detector = FakeDetector([finding])
    client, audit = await _make_client(tmp_path, detector=detector, cloud_client=cloud)

    # One sensitive prompt (-> local) and one benign prompt (-> cloud).
    await client.post("/process", json={"prompt": "my ssn is 234-56-7890"})
    detector._findings = []  # next call: no PII found
    await client.post("/process", json={"prompt": "what's a good banana bread recipe?"})

    response = await client.get("/stats/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["total_segments"] == 2
    assert body["local_count"] == 1
    assert body["cloud_count"] == 1
    assert body["circuit_state_cloud"] == "closed"
    assert body["circuit_state_local"] == "closed"
    await audit.close()


async def test_stats_recent_returns_newest_first(tmp_path):
    client, audit = await _make_client(tmp_path)
    await client.post("/process", json={"prompt": "first prompt"})
    await client.post("/process", json={"prompt": "second prompt"})

    response = await client.get("/stats/recent?limit=10")
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0]["timestamp_utc"] >= body[1]["timestamp_utc"]
    await audit.close()
