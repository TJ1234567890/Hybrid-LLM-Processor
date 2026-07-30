"""Small, deliberate validation run against the REAL Gemini API (not the
stub). Kept well under the free tier's 15 requests/minute, 1,000/day caps --
this is meant to produce a handful of genuine cloud latency/cost data points
for the evaluation report, not to load-test a paid API.

Uses only benign (non-sensitive) prompts from the labeled dataset, so every
request is expected to route to cloud -- if any route locally/blocked
instead, that's flagged as unexpected rather than silently accepted.

Usage: .venv/Scripts/python.exe scripts/run_gemini_validation.py
"""

from __future__ import annotations

import asyncio
import time

from hybrid_llm_processor.config import settings
from hybrid_llm_processor.detector import PiiDetector
from hybrid_llm_processor.eval import build_default_dataset
from hybrid_llm_processor.guardrails import AuditTrail, CircuitBreaker, CloudResourceGuard
from hybrid_llm_processor.llm_clients import GeminiCloudClient, OllamaClient
from hybrid_llm_processor.router import HybridRouter

N_REQUESTS = 12  # comfortably under the 15 req/min free-tier cap
DELAY_BETWEEN_S = 2.0  # paces 12 requests over 24s, nowhere near the cap


async def main() -> None:
    if settings.cloud_provider != "gemini" or not settings.cloud_api_key:
        raise SystemExit(
            "HLP_CLOUD_PROVIDER=gemini and a real HLP_CLOUD_API_KEY are required for this "
            "script -- see .env.example. Refusing to run against the stub client, since the "
            "whole point is a real-API measurement."
        )

    dataset = build_default_dataset()
    benign_prompts = [e.text for e in dataset if not e.labels and e.text.strip()]

    detector = PiiDetector(entities=settings.pii_entities)
    local_client = OllamaClient(settings.ollama_host, settings.ollama_model, timeout_s=5.0)
    cloud_client = GeminiCloudClient(
        api_key=settings.cloud_api_key.get_secret_value(),
        model=settings.cloud_model or "gemini-flash-lite-latest",
        timeout_s=settings.cloud_timeout_s,
    )
    audit = AuditTrail("data/gemini_validation_audit.db")
    await audit.connect()

    router = HybridRouter(
        detector=detector,
        local_client=local_client,
        cloud_client=cloud_client,
        circuit_breaker=CircuitBreaker(failure_threshold=5, window_s=60, reset_timeout_s=30),
        resource_guard=CloudResourceGuard(max_concurrent_calls=4, calls_per_minute=15),
        audit_trail=audit,
        sensitivity_threshold=settings.pii_route_local_threshold,
    )

    results = []
    print(f"{'#':>3} {'destination':>12} {'latency_ms':>11} {'cost_usd':>12} {'prompt':<50}")
    for i in range(N_REQUESTS):
        prompt = benign_prompts[i % len(benign_prompts)]
        started = time.perf_counter()
        decisions = await router.process(prompt)
        elapsed_ms = (time.perf_counter() - started) * 1000
        decision = decisions[0]
        response = decision.response
        results.append(
            {
                "destination": decision.destination,
                "latency_ms": response.latency_ms if response else None,
                "cost_usd": response.estimated_cost_usd if response else None,
                "prompt_tokens": response.prompt_tokens if response else None,
                "completion_tokens": response.completion_tokens if response else None,
            }
        )
        print(
            f"{i:>3} {decision.destination:>12} "
            f"{(response.latency_ms if response else 0):>11.1f} "
            f"{(response.estimated_cost_usd if response else 0):>12.6f} {prompt[:50]:<50}"
        )
        if decision.destination != "cloud":
            print(f"    ! unexpected destination (reason={decision.reason}, error={decision.error})")
        if i < N_REQUESTS - 1:
            await asyncio.sleep(DELAY_BETWEEN_S)

    await audit.close()
    await local_client.aclose()

    cloud_results = [r for r in results if r["destination"] == "cloud" and r["latency_ms"] is not None]
    if cloud_results:
        latencies = sorted(r["latency_ms"] for r in cloud_results)
        total_cost = sum(r["cost_usd"] for r in cloud_results)
        total_prompt_tokens = sum(r["prompt_tokens"] for r in cloud_results)
        total_completion_tokens = sum(r["completion_tokens"] for r in cloud_results)
        print()
        print(f"Real Gemini calls: {len(cloud_results)}/{N_REQUESTS} routed to cloud as expected")
        print(f"Latency: min={latencies[0]:.1f}ms max={latencies[-1]:.1f}ms "
              f"median={latencies[len(latencies)//2]:.1f}ms")
        print(f"Total tokens: {total_prompt_tokens} prompt + {total_completion_tokens} completion")
        print(f"Total real cost: ${total_cost:.6f}")
        print(f"Avg cost per call: ${total_cost / len(cloud_results):.6f}")
    else:
        print("\nNo requests actually reached cloud -- something is wrong, see output above.")


if __name__ == "__main__":
    asyncio.run(main())
