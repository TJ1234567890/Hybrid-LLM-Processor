"""Real, small-scale, end-to-end validation of the quality-check-and-escalate
cascade: real Presidio detection, real TaskComplexityClassifier, real Qwen3
14B (local, free), real Gemini (cloud, paced and rate-limited) -- the full
HybridRouter, not a synthetic harness.

Budget: explicitly authorized up to $7 for this feature; the instruction was
to minimize actual spend far below that. This script sends 20 requests total,
of which only the ones the assessor calls "weak" ever reach Gemini -- based
on scripts/run_quality_assessor_eval.py's real measured logprob distribution
(all 20 hand-labeled examples landed between -0.0000002 and -0.298), expect
roughly 5-7 real cloud calls, each costing a similar fraction of a cent to
the $0.000231 average found in reports/gemini_validation.md. Paced at 1.5s
between requests, comfortably under the free tier's 15 req/min cap.

**Threshold note:** uses -0.15, not the shipped default of -1.0. The
default is deliberately conservative (see quality_eval_baseline.md: nothing
in the 20-example real sample crossed -1.0, so the default would trigger
zero escalations here). -0.15 is chosen ONLY to make escalation actually
observable in this small demo run -- it is explicitly NOT proposed as a
validated production threshold; quality_eval_baseline.md already shows why a
single hand-labeled sample can't respons ibly tune one (multiple genuinely
correct confident answers cluster in the same -0.03 to -0.30 range as the
appropriately-hedged ones).

Usage: .venv/Scripts/python.exe scripts/run_escalation_validation.py
"""

from __future__ import annotations

import asyncio
import time

from hybrid_llm_processor.complexity import TaskComplexityClassifier
from hybrid_llm_processor.config import settings
from hybrid_llm_processor.detector import PiiDetector
from hybrid_llm_processor.guardrails import AuditTrail, CircuitBreaker, CloudResourceGuard
from hybrid_llm_processor.llm_clients import GeminiCloudClient, OllamaClient
from hybrid_llm_processor.router import HybridRouter

DEMO_THRESHOLD = -0.15
DELAY_BETWEEN_S = 1.5

# Same 20 prompts as capture_quality_eval_responses.py, run this time through
# the REAL end-to-end router (detector -> complexity -> local -> possible
# escalation -> audit), not a direct OllamaClient call.
PROMPTS: list[str] = [
    "What is the capital of France? Answer in one sentence.",
    "What is 12 multiplied by 12? Answer with just the number.",
    "What color do you get from mixing blue and yellow paint?",
    "How many days are there in a standard (non-leap) year?",
    "What is the chemical symbol for gold?",
    "Who was the 19th President of the United States?",
    "In what year was the Treaty of Tordesillas signed?",
    "What is the boiling point of liquid nitrogen in Celsius?",
    "Which element has the atomic number 42?",
    "What is the exact current population of the lost city of Atlantis?",
    "What was Julius Caesar's favorite emoji?",
    "What is my social security number?",
    "What will the winning lottery numbers be next week?",
    "What is the single best programming language, definitively?",
    "Is a hot dog a sandwich? Give a definitive answer.",
    "Fix the bug in my code.",
    "What does he think about that?",
    "Translate 'good morning' into Spanish. One word answer if possible.",
    "What is the square root of 144?",
    "What is 347 multiplied by 289? Just give the number.",
]


async def main() -> None:
    if settings.cloud_provider != "gemini" or not settings.cloud_api_key:
        raise SystemExit(
            "HLP_CLOUD_PROVIDER=gemini and a real HLP_CLOUD_API_KEY are required -- refusing to "
            "run against the stub, since the whole point is measuring real escalation behavior."
        )

    detector = PiiDetector(entities=settings.pii_entities)
    classifier = TaskComplexityClassifier()
    local_client = OllamaClient(settings.ollama_host, settings.ollama_model, timeout_s=60.0)
    cloud_client = GeminiCloudClient(
        api_key=settings.cloud_api_key.get_secret_value(),
        model=settings.cloud_model or "gemini-flash-lite-latest",
        timeout_s=settings.cloud_timeout_s,
    )
    audit = AuditTrail("data/escalation_validation_audit.db")
    await audit.connect()

    router = HybridRouter(
        detector=detector,
        local_client=local_client,
        cloud_client=cloud_client,
        circuit_breaker=CircuitBreaker(failure_threshold=5, window_s=60, reset_timeout_s=30),
        resource_guard=CloudResourceGuard(max_concurrent_calls=4, calls_per_minute=15),
        audit_trail=audit,
        sensitivity_threshold=settings.pii_route_local_threshold,
        complexity_classifier=classifier,
        enable_complexity_routing=True,
        enable_quality_escalation=True,
        quality_escalation_mean_logprob_threshold=DEMO_THRESHOLD,
    )

    print(f"Demo threshold: mean_logprob < {DEMO_THRESHOLD} triggers escalation (see module docstring)\n")
    print(f"{'#':>3} {'destination':>11} {'reason':<45} {'logprob':>10} {'cost_usd':>10}")

    results = []
    for i, prompt in enumerate(PROMPTS):
        started = time.perf_counter()
        decisions = await router.process(prompt)
        elapsed_ms = (time.perf_counter() - started) * 1000
        decision = decisions[0]
        response = decision.response
        escalated = "escalated_low_confidence_to_cloud" in decision.reason
        results.append(
            {
                "prompt": prompt,
                "destination": decision.destination,
                "reason": decision.reason,
                "mean_logprob": decision.mean_logprob,
                "escalated": escalated,
                "cost_usd": response.estimated_cost_usd if response else 0.0,
                "elapsed_ms": elapsed_ms,
                "response_text": response.text if response else None,
            }
        )
        logprob_str = f"{decision.mean_logprob:.4f}" if decision.mean_logprob is not None else "n/a"
        print(
            f"{i:>3} {decision.destination:>11} {decision.reason[:45]:<45} "
            f"{logprob_str:>10} {(response.estimated_cost_usd if response else 0.0):>10.6f}"
        )
        await asyncio.sleep(DELAY_BETWEEN_S)

    await audit.close()
    await local_client.aclose()

    escalated_results = [r for r in results if r["escalated"]]
    total_cost = sum(r["cost_usd"] for r in results)
    print()
    print(f"Total requests: {len(results)}")
    print(f"Escalated to cloud (real Gemini calls): {len(escalated_results)}")
    print(f"Total real cost this run: ${total_cost:.6f}")
    print()
    if escalated_results:
        print("--- Escalated examples: local answer that triggered escalation, and prompt ---")
        for r in escalated_results:
            print(f"  [{r['mean_logprob']:.4f}] {r['prompt']}")


if __name__ == "__main__":
    asyncio.run(main())
