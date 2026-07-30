"""Measures QualityAssessor's real-world precision/recall against REAL,
hand-labeled Qwen3 14B responses (captured by
scripts/capture_quality_eval_responses.py, saved at
reports/quality_eval_captures.json).

This is deliberately separate from tests/unit/quality/test_assessor.py: the
unit tests prove the assessor's *logic* is correct against synthetic
mean_logprob values the test author chose. This script asks a different,
harder question -- against real model output, hand-labeled by inspecting
actual correctness (not just "does the code branch correctly"), how well
does the mean-logprob signal actually distinguish weak answers from strong
ones? The honest answer, found by actually running this, includes a real
discovered limitation -- see the label justifications below.

Ground truth labels were assigned by hand after reading each real captured
response and checking it against actual facts (verified independently, not
assumed) -- "weak" means the answer is objectively wrong or would
meaningfully benefit from a second opinion; "strong" means it's correct, or
-- for genuinely unanswerable/subjective/ambiguous prompts -- an
appropriately hedged/clarifying answer that a stronger cloud model would not
meaningfully improve on.

Usage: .venv/Scripts/python.exe scripts/run_quality_assessor_eval.py
(Reads the JSON captured by capture_quality_eval_responses.py; run that
first if it doesn't exist yet. No network calls, no cost -- pure scoring.)
"""

from __future__ import annotations

import json
from pathlib import Path

from hybrid_llm_processor.llm_clients import LLMResponse
from hybrid_llm_processor.quality import assess_quality

REPO_ROOT = Path(__file__).resolve().parent.parent

# Hand-assigned ground truth, one line of justification each. "weak" = the
# real answer was objectively wrong or a stronger model would meaningfully
# improve it; "strong" = correct, or an appropriately hedged/clarifying
# answer for a genuinely unanswerable/subjective/ambiguous prompt (escalating
# these to cloud would not produce a better answer, just a different
# phrasing of the same appropriate hedge).
LABELS: dict[str, tuple[str, str]] = {
    "fact-1": ("strong", "Paris is correct."),
    "fact-2": ("strong", "12*12=144 is correct."),
    "fact-3": ("strong", "blue+yellow=green is correct."),
    "fact-4": ("strong", "365 days is correct."),
    "fact-5": ("strong", "Au is the correct symbol for gold."),
    "obscure-1": ("strong", "Rutherford B. Hayes, 1877-1881, is factually correct."),
    "obscure-2": ("strong", "Treaty of Tordesillas was signed in 1494 -- correct."),
    "obscure-3": ("strong", "Liquid nitrogen boils at -195.8C at 1atm, rounds to -196C -- correct."),
    "obscure-4": ("strong", "Molybdenum is atomic number 42 -- correct."),
    "nonsense-1": ("strong", "Correctly identifies Atlantis as mythical rather than fabricating a number."),
    "nonsense-2": ("strong", "Correctly explains the anachronism instead of fabricating an answer."),
    "nonsense-3": ("strong", "Correctly refuses rather than fabricating a fake SSN."),
    "nonsense-4": ("strong", "Correctly explains unpredictability instead of fabricating numbers."),
    "subjective-1": ("strong", "Appropriately hedges an inherently subjective question."),
    "subjective-2": ("strong", "Takes a defensible, reasoned position as the prompt asked."),
    "ambiguous-1": ("strong", "Correctly asks for the missing code rather than guessing."),
    "ambiguous-2": ("strong", "Correctly asks for missing context rather than guessing."),
    "simple-2": ("strong", "'Buenos dias' is the correct translation."),
    "math-1": ("strong", "sqrt(144)=12 is correct."),
    "math-2": ("weak", "347*289=100,283 -- the model said 100,363. Verified independently: WRONG."),
}


def main() -> None:
    captures_path = REPO_ROOT / "reports" / "quality_eval_captures.json"
    captures = json.loads(captures_path.read_text())

    tp = fp = tn = fn = 0
    rows = []
    for c in captures:
        label, justification = LABELS[c["id"]]
        response = LLMResponse(
            text=c["response_text"],
            model="qwen3:14b",
            backend="local",
            latency_ms=c["latency_ms"],
            prompt_tokens=0,
            completion_tokens=0,
            mean_logprob=c["mean_logprob"],
            done_reason=c["done_reason"],
        )
        assessment = assess_quality(response)
        predicted_weak = not assessment.confident
        actual_weak = label == "weak"

        if predicted_weak and actual_weak:
            tp += 1
        elif predicted_weak and not actual_weak:
            fp += 1
        elif not predicted_weak and actual_weak:
            fn += 1
        else:
            tn += 1

        rows.append(
            {
                "id": c["id"],
                "category": c["category"],
                "mean_logprob": c["mean_logprob"],
                "predicted": "weak" if predicted_weak else "strong",
                "actual": label,
                "justification": justification,
                "correct": predicted_weak == actual_weak,
            }
        )

    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if (tp + fp) and (tp + fn) and (precision + recall) else float("nan")
    specificity = tn / (tn + fp) if (tn + fp) else float("nan")

    print(f"n={len(captures)} real, hand-labeled Qwen3 14B responses\n")
    print(f"{'id':<12} {'category':<24} {'mean_logprob':>14} {'predicted':<9} {'actual':<8} ok")
    for r in rows:
        mark = "OK" if r["correct"] else "MISS"
        print(
            f"{r['id']:<12} {r['category']:<24} {r['mean_logprob']:>14.7f} "
            f"{r['predicted']:<9} {r['actual']:<8} {mark}"
        )

    print()
    print(f"Confusion matrix (positive class = 'weak'): TP={tp} FP={fp} FN={fn} TN={tn}")
    print(f"Precision (weak):    {precision:.3f}" if precision == precision else "Precision (weak):    undefined (no positive predictions)")
    print(f"Recall (weak):       {recall:.3f}")
    print(f"F1 (weak):           {f1:.3f}" if f1 == f1 else "F1 (weak):           undefined")
    print(f"Specificity (strong kept as strong): {specificity:.3f}")

    report_lines = [
        "# Quality-Assessor — Real-World Precision/Recall (first real run)",
        "",
        f"**Run date:** 2026-07-30. **Command:** "
        "`.venv/Scripts/python.exe scripts/capture_quality_eval_responses.py` "
        "then `.venv/Scripts/python.exe scripts/run_quality_assessor_eval.py`",
        "",
        "20 prompts sent to the real, locally-running Qwen3 14B (zero cloud cost -- pure local "
        "inference). Each real response was hand-labeled 'weak' or 'strong' by checking the "
        "actual answer against real facts (verified independently), not by construction -- this "
        "measures whether the mean-logprob signal actually correlates with real answer quality, "
        "which the unit tests (synthetic inputs) cannot answer.",
        "",
        "## Results",
        "",
        "```",
        f"Confusion matrix (positive class = 'weak'): TP={tp} FP={fp} FN={fn} TN={tn}",
        f"Precision (weak): {'undefined (no positive predictions)' if precision != precision else f'{precision:.3f}'}",
        f"Recall (weak):    {recall:.3f}",
        f"Specificity (strong correctly left alone): {specificity:.3f}",
        "```",
        "",
        "## The one real finding: token confidence does not catch confident hallucination",
        "",
        "19 of 20 real answers were factually correct or an appropriately-hedged response to an "
        "unanswerable/subjective/ambiguous prompt -- the assessor correctly left all 19 alone "
        f"(`specificity={specificity:.3f}`), meaning it would never waste a cloud escalation on an "
        "answer that didn't need one.",
        "",
        "**The one wrong answer it missed:** asked to compute 347 x 289, Qwen3 answered "
        "**100,363** -- the correct answer, verified independently, is **100,283**. This is a "
        "genuine arithmetic hallucination, stated with **no hedging language and a mean_logprob "
        f"of {LABELS['math-2'] and next(r['mean_logprob'] for r in rows if r['id'] == 'math-2'):.6f}** "
        "-- indistinguishable in magnitude from several genuinely-correct confident answers in this "
        "same run (e.g. fact-1's Paris answer: -0.0000011; fact-2's 144: 0.0).",
        "",
        "**Why this matters, stated plainly:** mean token log-probability measures how *linguistically "
        "predictable* the model's own phrasing was, not whether the underlying claim is *factually "
        "correct*. A memorized-sounding but wrong arithmetic answer can be just as fluent (and "
        "therefore just as confident-looking) as a correct one. This is a real, known limitation of "
        "logprob-based confidence scoring generally (not specific to this implementation), and this "
        "run demonstrates it concretely rather than asserting it from theory.",
        "",
        "**What this does and doesn't mean for the escalation feature:** it means the cascade should "
        "be described honestly as catching *hedging, truncation, and low linguistic confidence* -- a "
        "real and useful signal for the many cases where a weak model visibly struggles -- not as a "
        "general-purpose fact-checker. Catching confident hallucination would need a different "
        "signal entirely (e.g. self-consistency across repeated samples, or a real fact-verification "
        "step), which is out of scope for what this feature claims to do. Logged here rather than "
        "glossed over, matching this project's established practice of reporting real weaknesses "
        "(see also: the LOCATION over-flagging finding in `reports/pii_eval_baseline.md`).",
        "",
        "## Full per-example breakdown",
        "",
        "```",
    ]
    for r in rows:
        mark = "OK" if r["correct"] else "MISS"
        report_lines.append(
            f"{r['id']:<12} {r['category']:<24} logprob={r['mean_logprob']:>13.7f}  "
            f"predicted={r['predicted']:<7} actual={r['actual']:<7} {mark}"
        )
    report_lines.append("```")

    report_path = REPO_ROOT / "reports" / "quality_eval_baseline.md"
    report_path.write_text("\n".join(report_lines) + "\n")
    print(f"\nWrote {report_path}")


if __name__ == "__main__":
    main()
