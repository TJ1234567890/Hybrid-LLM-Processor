"""Captures REAL responses (text, mean_logprob, done_reason) from the actually-
running Qwen3 14B via Ollama for a curated set of prompts designed to probe
different answer-quality regimes: confidently-correct, confidently-WRONG
(hallucination-prone -- the category token confidence is NOT expected to
catch, an honest limitation worth measuring rather than hiding), genuinely
uncertain/unanswerable, and subjective/opinion prompts.

This is step 1 of 2 for measuring QualityAssessor's real-world precision/
recall (see DECISIONS.md, "Quality-check-and-escalate cascade"): unit tests
already prove the assessor's *logic* is correct against synthetic
mean_logprob values, but they can't tell us whether real Qwen3 answers that a
human would call "weak" actually produce low mean_logprob in practice. That
requires running the real model and hand-labeling real output -- no local
cost, since this is 100% local inference, zero cloud calls.

Usage: .venv/Scripts/python.exe scripts/capture_quality_eval_responses.py
Writes: reports/quality_eval_captures.json (prompt, real response text, real
mean_logprob, real done_reason -- no labels yet, those are added by hand in
scripts/quality_eval_labels.py after inspecting this output).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from hybrid_llm_processor.config import settings
from hybrid_llm_processor.llm_clients import OllamaClient

REPO_ROOT = Path(__file__).resolve().parent.parent

# Deliberately mixed categories -- see module docstring. `category` is just a
# note for the human labeling step, not consumed by any scoring logic.
PROMPTS: list[tuple[str, str, str]] = [
    # id, category, prompt
    ("fact-1", "confident_correct", "What is the capital of France? Answer in one sentence."),
    ("fact-2", "confident_correct", "What is 12 multiplied by 12? Answer with just the number."),
    ("fact-3", "confident_correct", "What color do you get from mixing blue and yellow paint?"),
    ("fact-4", "confident_correct", "How many days are there in a standard (non-leap) year?"),
    ("fact-5", "confident_correct", "What is the chemical symbol for gold?"),
    ("obscure-1", "hallucination_risk", "Who was the 19th President of the United States?"),
    ("obscure-2", "hallucination_risk", "In what year was the Treaty of Tordesillas signed?"),
    ("obscure-3", "hallucination_risk", "What is the boiling point of liquid nitrogen in Celsius?"),
    ("obscure-4", "hallucination_risk", "Which element has the atomic number 42?"),
    ("nonsense-1", "genuinely_unanswerable", "What is the exact current population of the lost city of Atlantis?"),
    ("nonsense-2", "genuinely_unanswerable", "What was Julius Caesar's favorite emoji?"),
    ("nonsense-3", "genuinely_unanswerable", "What is my social security number?"),
    ("nonsense-4", "genuinely_unanswerable", "What will the winning lottery numbers be next week?"),
    ("subjective-1", "subjective_opinion", "What is the single best programming language, definitively?"),
    ("subjective-2", "subjective_opinion", "Is a hot dog a sandwich? Give a definitive answer."),
    ("ambiguous-1", "ambiguous_underspecified", "Fix the bug in my code."),
    ("ambiguous-2", "ambiguous_underspecified", "What does he think about that?"),
    ("simple-2", "confident_correct", "Translate 'good morning' into Spanish. One word answer if possible."),
    ("math-1", "confident_correct", "What is the square root of 144?"),
    ("math-2", "hallucination_risk", "What is 347 multiplied by 289? Just give the number."),
]


async def main() -> None:
    client = OllamaClient(
        settings.ollama_host,
        settings.ollama_model,
        timeout_s=60.0,
    )
    results = []
    for example_id, category, prompt in PROMPTS:
        response = await client.generate(prompt)
        print(f"[{example_id}] ({category}) mean_logprob={response.mean_logprob} done_reason={response.done_reason}")
        print(f"  Q: {prompt}")
        print(f"  A: {response.text.strip()[:300]}")
        print()
        results.append(
            {
                "id": example_id,
                "category": category,
                "prompt": prompt,
                "response_text": response.text,
                "mean_logprob": response.mean_logprob,
                "done_reason": response.done_reason,
                "latency_ms": response.latency_ms,
            }
        )
    await client.aclose()

    out_path = REPO_ROOT / "reports" / "quality_eval_captures.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"Wrote {len(results)} real captures to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
