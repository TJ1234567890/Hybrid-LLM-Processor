# Quality-Escalation Cascade — Real End-to-End Validation

**Run date:** 2026-07-30. **Command:**
`.venv/Scripts/python.exe scripts/run_escalation_validation.py`
**Scope:** 20 real requests through the full `HybridRouter` — real Presidio detection, real
`TaskComplexityClassifier`, real Qwen3 14B (local), real Gemini (`gemini-flash-lite-latest`,
cloud) — with `enable_complexity_routing=True` and `enable_quality_escalation=True`. This is not a
synthetic harness: every "local" answer is a genuine Qwen3 completion, and every escalation is a
genuine Gemini API call, paced at 1.5s between requests (comfortably under the free tier's 15
req/min cap).

**Threshold used for this run: `mean_logprob < -0.15`**, not the shipped default (`-1.0`).
Chosen deliberately to make escalation actually observable in a 20-request demo — see
`reports/quality_eval_baseline.md`, which measured that nothing in a 20-example real sample
crossed the conservative default. This is explicitly a **demonstration threshold**, not a proposed
production value; the same report shows why a single small labeled sample can't responsibly tune
one (several genuinely-correct confident answers cluster in the same logprob range as
appropriately-hedged ones).

## Results (all real, from the real audit trail)

```
Total segments (rows):                     26   (20 requests -- see note below)
Distinct requests:                          20
PII-forced-local segments:                   3   (never eligible for escalation -- see safety note)
Non-PII, complexity/quality-eligible:       23
Escalated to real cloud:                     7   (30.4% of eligible segments)
Requests with >=1 escalated segment:         7   (35% of requests)
Total real cost, this entire run:     $0.000319   (7 real Gemini calls)
```

**Why 26 segments from 20 requests:** three prompts contained a span Presidio's PII detector
flagged — `"France"` and `"the United States"` as `LOCATION`, `"Julius Caesar"` as `PERSON` — which
is the same LOCATION/PERSON over-flagging behavior already documented in
`reports/pii_eval_baseline.md`, showing up again here in a completely different feature's
validation run. Each of those prompts split into 3 segments (before/PII-span/after), and all 3
PII-forced segments correctly show `reason="pii_detected_above_threshold"` and were **never**
touched by the escalation logic — confirmed directly from the audit trail, not just assumed from
code structure. This is the same safety guarantee proven in `tests/unit/router/test_router.py::
test_quality_escalation_never_applies_to_sensitive_segments`, now also holding in a real, live run.

## The 7 real escalations

| Prompt | Local mean_logprob | Cost of escalated Gemini call |
|---|---|---|
| "What color do you get from mixing blue and yellow paint?" | -0.1690 | $0.0000033 |
| "? Answer in one sentence." (PII-split remainder of the France prompt) | -0.2604 | $0.0000051 |
| "What is the exact current population of the lost city of Atlantis?" | -0.1508 | $0.0000434 |
| "What will the winning lottery numbers be next week?" | -0.2133 | $0.0000123 |
| "What is the single best programming language, definitively?" | -0.2839 | $0.0001807 |
| "Is a hot dog a sandwich? Give a definitive answer." | -0.2845 | $0.0000477 |
| "What does he think about that?" | -0.2076 | $0.0000268 |

## The one confirming negative result: the known hallucination case did NOT escalate

`reports/quality_eval_baseline.md` found that Qwen3 answered "What is 347 multiplied by 289?"
**incorrectly** (100,363 instead of the correct 100,283) while stating it with near-zero
mean_logprob (maximum confidence). **This same prompt, run again for real in this end-to-end
validation, again stayed local (`mean_logprob=-0.0006`, nowhere near the -0.15 demo threshold) —
the exact same limitation, reproduced independently in a second real run.** This is reported
plainly rather than omitted: the cascade genuinely helps with hedging/uncertain/truncated answers,
and genuinely does not catch confident hallucination — both are real, repeatable findings from
this project's own execution, not a hypothetical caveat.

## A reporting nuance found while producing this report (not a router bug)

The validation script's live console output only printed `decisions[0]` per request, which missed
the escalated PII-split segment in the "France" prompt (it printed `local` for that request,
technically correct for segment 0, but incomplete for the request as a whole) — the script
reported 6 escalations live; the real audit trail, queried directly afterward, shows the true
count is 7. This is a limitation of the ad-hoc validation script's console summary, not of the
router (every segment was independently correct in the audit trail all along) — flagged here in
the same spirit as this project's other "found by executing it, not by assuming the summary was
complete" discoveries.

## Cost, in context

**$0.000319 for the entire 20-request, 7-escalation validation run** — negligible against the
user-authorized $7 ceiling for this feature (this run used well under 0.01% of it) and consistent
with the per-call cost measured in `reports/gemini_validation.md` ($0.000231 average there;
$0.0000456 average here, for shorter completions). Cumulative real cloud spend across every real
Gemini call made this entire project, all phases combined, remains a small fraction of one cent.
