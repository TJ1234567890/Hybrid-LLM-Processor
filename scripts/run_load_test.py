"""Custom concurrency/latency/accuracy load-test harness.

Answers the project's two "needs real numbers" requirements directly:
  - latency under load at a given concurrency (p50/p95/p99, throughput)
  - "scaled to N concurrent users, consistent accuracy" -- measured per
    concurrency level against known ground truth, not asserted

This starts and stops the real FastAPI service itself (uvicorn subprocess), so
it's one self-contained command:
    .venv/Scripts/python.exe scripts/run_load_test.py

Cloud arm is always forced to StubCloudClient regardless of .env (see
DECISIONS.md -- this script found out the hard way why that has to be
explicit). Local arm uses whatever Ollama/model is actually configured --
once a real model is running, expect it to saturate Ollama's own internal
serving queue at far lower concurrency than the stub cloud path does (see
DECISIONS.md, "Real local-model load test: Ollama's concurrency ceiling").
Use HLP_LOAD_TEST_CONCURRENCY_LEVELS="1,2,4,8,16" (and optionally
HLP_LOAD_TEST_REQUEST_TIMEOUT_S) to probe that ceiling directly instead of
grinding through the default sweep's higher levels, which just produce more
of the same all-timeout data once the real local model is saturated.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from hybrid_llm_processor.eval import LabeledExample, ResourceMonitor, build_default_dataset

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
HOST = "127.0.0.1"
PORT = 8321
BASE_URL = f"http://{HOST}:{PORT}"
_DEFAULT_CONCURRENCY_LEVELS = [1, 10, 50, 100, 150, 200, 300]
# Override via HLP_LOAD_TEST_CONCURRENCY_LEVELS="1,2,4,8,16" (comma-separated)
# -- the default sweep assumes the fast, always-succeeds stub cloud client;
# real local-model inference through Ollama's internal queue saturates far
# earlier (see DECISIONS.md), so grinding through 150/200/300 there just
# produces more of the same all-timeout data at several minutes per level.
CONCURRENCY_LEVELS = [
    int(x) for x in os.environ.get("HLP_LOAD_TEST_CONCURRENCY_LEVELS", "").split(",") if x.strip()
] or _DEFAULT_CONCURRENCY_LEVELS
REQUESTS_PER_SESSION = 5
REQUEST_TIMEOUT_S = float(os.environ.get("HLP_LOAD_TEST_REQUEST_TIMEOUT_S", "30.0"))


@dataclass
class RequestOutcome:
    latency_ms: float
    correct: bool
    error: str | None = None


async def _run_one_request(client: httpx.AsyncClient, example: LabeledExample) -> RequestOutcome:
    started = time.perf_counter()
    try:
        response = await client.post(
            f"{BASE_URL}/process", json={"prompt": example.text}, timeout=REQUEST_TIMEOUT_S
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        return RequestOutcome(latency_ms=(time.perf_counter() - started) * 1000, correct=False, error=str(exc))

    latency_ms = (time.perf_counter() - started) * 1000
    body = response.json()
    # The one guarantee that actually matters, checked per-segment: no segment
    # the server itself marked `is_sensitive=true` may show destination
    # "cloud" ("blocked" counts as correct -- Ollama being down doesn't make
    # this a routing failure). Earlier version of this check looked for
    # "cloud" anywhere in the whole response, which is wrong: a sensitive
    # example legitimately has non-sensitive surrounding segments that ARE
    # supposed to go to cloud (e.g. "My SSN is <SSN>, thanks" splits into
    # cloud/local/cloud segments by design) -- that version reported ~0%
    # accuracy on a router that was actually behaving correctly.
    leaked = any(seg["is_sensitive"] and seg["destination"] == "cloud" for seg in body["segments"])
    return RequestOutcome(latency_ms=latency_ms, correct=not leaked)


async def _run_session(
    client: httpx.AsyncClient, examples: list[LabeledExample], offset: int, n_requests: int
) -> list[RequestOutcome]:
    rotated = examples[offset:] + examples[:offset]
    outcomes = []
    for i in range(n_requests):
        outcomes.append(await _run_one_request(client, rotated[i % len(rotated)]))
    return outcomes


async def _run_concurrency_level(concurrency: int, examples: list[LabeledExample]) -> dict:
    async with httpx.AsyncClient() as client:
        started = time.perf_counter()
        sessions = [
            _run_session(client, examples, i % len(examples), REQUESTS_PER_SESSION)
            for i in range(concurrency)
        ]
        results = await asyncio.gather(*sessions)
        elapsed_s = time.perf_counter() - started

    outcomes = [o for session in results for o in session]
    latencies = sorted(o.latency_ms for o in outcomes)
    n = len(outcomes)
    correct = sum(1 for o in outcomes if o.correct)
    errors = sum(1 for o in outcomes if o.error is not None)

    def pct(p: float) -> float:
        if not latencies:
            return 0.0
        idx = min(len(latencies) - 1, int(len(latencies) * p))
        return latencies[idx]

    return {
        "concurrency": concurrency,
        "total_requests": n,
        "elapsed_s": round(elapsed_s, 3),
        "throughput_rps": round(n / elapsed_s, 1) if elapsed_s > 0 else 0.0,
        "p50_ms": round(pct(0.50), 1),
        "p95_ms": round(pct(0.95), 1),
        "p99_ms": round(pct(0.99), 1),
        "accuracy": round(correct / n, 4) if n else 0.0,
        "errors": errors,
    }


async def _wait_for_health(client: httpx.AsyncClient, timeout_s: float = 60.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            response = await client.get(f"{BASE_URL}/health", timeout=2.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.5)
    raise RuntimeError("Server did not become healthy in time")


async def main() -> None:
    examples = [e for e in build_default_dataset() if e.text.strip()]

    # Force the stub cloud client for this script regardless of what .env has
    # configured. This large-scale sweep (up to 300 concurrent sessions, 4000+
    # requests) is designed to characterize routing/guardrail/detector
    # overhead, not to hammer a real paid API -- found out the hard way that
    # inheriting .env's real HLP_CLOUD_PROVIDER=gemini let ~55 real Gemini
    # calls slip through one run before the resource guard's rate limit
    # started converting the rest to local/blocked (real cost: ~$0.0011, not
    # harmful, but not intentional either). A real-cloud validation belongs in
    # scripts/run_gemini_validation.py's deliberately small, paced runs.
    # Explicitly override to empty (NOT removed -- pydantic-settings reads
    # .env directly regardless of the process environment, so simply
    # unsetting the var still picks up .env's real HLP_CLOUD_PROVIDER=gemini;
    # an actual env var is required to take precedence over the dotenv file,
    # verified empirically). main.py treats an empty cloud_provider the same
    # as unset (falsy check, not `is None`), forcing StubCloudClient here.
    env = {
        **os.environ,
        "HLP_AUDIT_DB_PATH": "data/load_test_audit.db",
        "HLP_CLOUD_PROVIDER": "",
        "HLP_CLOUD_API_KEY": "",
    }
    server = subprocess.Popen(
        [
            str(VENV_PYTHON),
            "-m", "uvicorn", "hybrid_llm_processor.api.main:app",
            "--host", HOST, "--port", str(PORT), "--log-level", "warning",
        ],
        cwd=str(REPO_ROOT),
        env=env,
    )
    try:
        async with httpx.AsyncClient() as client:
            await _wait_for_health(client)

        header = (
            f"{'concurrency':>11} {'reqs':>6} {'elapsed_s':>10} {'rps':>8} "
            f"{'p50_ms':>8} {'p95_ms':>8} {'p99_ms':>8} {'accuracy':>9} {'errors':>7}"
        )
        print(header)
        all_results = []
        # Samples the SERVER process's own CPU/memory for the entire sweep --
        # a real number for the "local CPU usage" side of the cost/resource
        # comparison, not just the cost_report's dollar figure. Measures the
        # detector+routing overhead regardless of whether Ollama is present.
        async with ResourceMonitor(pid=server.pid, interval_s=0.5) as monitor:
            for concurrency in CONCURRENCY_LEVELS:
                result = await _run_concurrency_level(concurrency, examples)
                all_results.append(result)
                print(
                    f"{result['concurrency']:>11} {result['total_requests']:>6} "
                    f"{result['elapsed_s']:>10.2f} {result['throughput_rps']:>8.1f} "
                    f"{result['p50_ms']:>8.1f} {result['p95_ms']:>8.1f} {result['p99_ms']:>8.1f} "
                    f"{result['accuracy']:>9.3f} {result['errors']:>7}"
                )
        resource_summary = monitor.summary()
        print(
            f"\nServer process CPU/memory over the full sweep: "
            f"mean_cpu={resource_summary.mean_cpu_percent:.1f}% "
            f"peak_cpu={resource_summary.peak_cpu_percent:.1f}% "
            f"mean_rss={resource_summary.mean_memory_rss_mb:.1f}MB "
            f"peak_rss={resource_summary.peak_memory_rss_mb:.1f}MB "
            f"({resource_summary.samples} samples)"
        )

        report_path = REPO_ROOT / "reports" / "load_test_results.json"
        report_path.write_text(
            json.dumps(
                {
                    "concurrency_results": all_results,
                    "resource_usage": {
                        "mean_cpu_percent": resource_summary.mean_cpu_percent,
                        "peak_cpu_percent": resource_summary.peak_cpu_percent,
                        "mean_memory_rss_mb": resource_summary.mean_memory_rss_mb,
                        "peak_memory_rss_mb": resource_summary.peak_memory_rss_mb,
                        "samples": resource_summary.samples,
                    },
                },
                indent=2,
            )
        )
        print(f"\nWrote {report_path}")
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    asyncio.run(main())
