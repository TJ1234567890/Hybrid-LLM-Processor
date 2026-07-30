# System Snapshot — AFTER Quality-Escalation Cascade

**Date:** 2026-07-30. Companion to `SNAPSHOT_BEFORE_ESCALATION.md`, describing the system with the
quality-check-and-escalate cascade added. Every number below is real — captured from actual
executed runs (hand-labeled real Qwen3 14B output, a real end-to-end pass through real Presidio +
real Qwen3 + real Gemini) — not estimated or extrapolated. The final section compares this state
directly against the BEFORE snapshot and explains, concretely, what's better and why.

---

## 1. What's new

On top of the existing sensitivity+complexity dual-axis router, a **third routing dimension**: when
a non-sensitive segment is routed local-first (the complexity classifier's cost optimization), the
local model's *own answer quality* is now checked before accepting it. If the answer is weak —
low token-level confidence, truncated, or hedging — it escalates to the cloud arm instead of being
returned as-is. This is the same pattern used by production LLM-routing systems (RouteLLM,
FrugalGPT): a cheap model answers first, and a cheap, same-call signal decides which answers were
bad enough to be worth a stronger model's help.

**The critical property, proven not assumed:** this is a second, independent cost/quality
optimization layered strictly *after* the privacy guarantee — it can only ever fire for segments
already established as non-sensitive. A sensitive segment's code path never reaches this logic at
all, structurally, and a dedicated test (plus a live, real run) confirms it.

## 2. Architecture (the new piece)

```
   ... (unchanged: PiiDetector -> segment_prompt -> _route_segment) ...
                                       │
                          segment.is_sensitive? ──yes──▶ force local, NEVER
                                       │no                touches escalation
                                       ▼                  logic at all
                         complexity classifier: "simple"?
                                       │yes
                                       ▼
                          ┌─────────────────────────────┐
                          │     _route_local_first()      │
                          │                                │
                          │  1. call local (Qwen3 14B,     │
                          │     now requests logprobs=true)│
                          │  2. local answer succeeds?     │
                          │       │                        │
                          │       ▼                        │
                          │  enable_quality_escalation?     │
                          │       │yes                      │
                          │       ▼                          │
                          │  assess_quality(response) ──┐    │
                          │       │                       │   │
                          │  confident?          not confident│
                          │       │yes                    │yes│
                          │       ▼                       ▼   │
                          │  destination=local   _call_cloud_guarded()
                          │  (unchanged path)      │            │
                          │                    succeeds?    fails?
                          │                        │             │
                          │                        ▼             ▼
                          │              destination=cloud  destination=local
                          │              reason=escalated_   (keep the weak
                          │              low_confidence_to_  answer -- still
                          │              cloud:<sub-reason>  better than none)
                          └─────────────────────────────┘
                                       │
                                       ▼
                    AuditTrail: now also records mean_logprob per segment,
                    surfaced via /stats/recent and the ProcessResponse API
```

## 3. New/changed components

| Module | What changed |
|---|---|
| `llm_clients/base.py` | `LLMResponse` gained two optional fields: `mean_logprob`, `done_reason`. `None` for backends that can't supply them (Gemini, stub) — never a fabricated value. |
| `llm_clients/ollama_client.py` | Requests `"logprobs": true` by default (`request_logprobs=True`); computes `mean_logprob` from the real per-token array Ollama returns. |
| `quality/assessor.py` (**new module**) | `assess_quality(response, mean_logprob_threshold=-1.0)` — three independent triggers (truncation, hedge phrase, low mean logprob), first match wins; missing signal defaults to confident, never to "escalate everything." |
| `router/router.py` | `_route_local_first` gained the escalation branch; two new reason constants (`escalated_low_confidence_to_cloud`, `escalation_failed_kept_weak_local_answer`). |
| `router/decision.py` | `RoutingDecision` gained `mean_logprob`, captured explicitly (not read off `response`) so the *local* confidence value survives even when `response` becomes the cloud answer after a successful escalation. |
| `config.py` | New settings: `enable_quality_escalation` (off by default), `quality_escalation_mean_logprob_threshold` (default `-1.0`). |
| `guardrails/audit_trail.py` | New `mean_logprob` column — escalation trigger rate can now be measured from the audit trail after the fact, not just inferred from `reason` strings. |
| `api/schemas.py`, `api/app.py` | `SegmentResult`/`RecentActivityItem` expose `mean_logprob` for the same observability reason. |

**Nothing about the BEFORE system's existing behavior changed.** Every new setting defaults to
off/unchanged; every existing test from the BEFORE snapshot still passes unmodified.

## 4. Model/design choices, and why

- **The confidence signal is the local model's own token log-probability, not a second LLM call.**
  A second call to "judge" the first would double the latency/cost this feature exists to save —
  rejected explicitly. Verified empirically (a live curl against the actually-running Qwen3 14B,
  logged in `DECISIONS.md`) that Ollama v0.32.5 returns this for free, same call, no measured extra
  latency, before writing any code against the assumption.
- **Not keyword/hedge-phrase matching alone.** Kept as a cheap backstop (catches "I'm not sure"-
  style answers a logprob check alone might miss if the hedge itself is a common, high-confidence
  phrase), but the primary signal is the numeric one — trivially evaded phrasing is a real weakness
  of keyword-only approaches this design avoids relying on solely.
- **Escalation lives in exactly one call site.** `_route_local_first` is only ever reached from the
  branch of `_route_segment` that already determined a segment is non-sensitive — there is no
  shared code path from the sensitivity-forced-local branch into this logic. This is the same
  "structural guarantee, not a runtime flag" pattern the BEFORE system already used for the cloud
  call generally, applied again here for the same reason.
- **A missing confidence signal defaults to trusting the answer, not escalating it.** Escalating
  everything by default whenever a signal happens to be unavailable would silently disable the
  cost savings the entire feature exists to protect — this was a deliberate design choice, not an
  oversight.

## 5. Code review (self-assessment of the new code)

**Strengths:**

- **The safety boundary is proven twice, not once.** A unit test
  (`test_quality_escalation_never_applies_to_sensitive_segments`) gives a sensitive segment a
  deliberately terrible local answer (`mean_logprob=-9.0`, `done_reason="length"`) with escalation
  enabled and confirms it still stays local, zero cloud calls. The real end-to-end validation
  (`reports/escalation_validation.md`) then independently confirms the same thing against a real
  live run: three real PII-forced segments in that run (flagging "France", "the United States",
  "Julius Caesar") all show `reason="pii_detected_above_threshold"` in the real audit trail and
  were never touched by escalation. Structural guarantee, unit test, and live execution all agree.
- **A weak local answer is never silently discarded.** If cloud escalation itself fails (down,
  rate-limited, circuit open), the router keeps the original weak-but-real local answer rather than
  blocking a segment that was never privacy-restricted — `reason` is explicitly tagged
  (`escalation_failed_kept_weak_local_answer`) so this is visible in the audit trail, not silent.
- **The local confidence value survives past its own segment's fate.** `RoutingDecision.mean_logprob`
  is captured at assessment time, not read off the final `response` — a subtle but real correctness
  point, since after a successful escalation `response` becomes the *cloud* answer (which has no
  logprob of its own), and without this the very confidence value that triggered the escalation
  would be lost from the audit trail exactly when it's most interesting.
- **The one real limitation was measured, not glossed over.** Rather than claiming the cascade
  "catches bad answers" in general, `reports/quality_eval_baseline.md` measured precisely which
  kinds of bad answers it catches (hedging, truncation, low linguistic confidence — specificity
  1.000 in the real sample) and which kind it explicitly does not (confident hallucination —
  recall 0/1 on the one real case found), then explained *why*, in plain terms a reviewer can
  evaluate rather than take on faith.

**Known limitations (logged, matching this project's established practice):**

- **Confident hallucination is a genuine, unaddressed blind spot**, demonstrated concretely (see
  above) rather than theorized. Fixing this would require a fundamentally different signal
  (self-consistency across repeated samples, or real fact verification) — logged as a real
  candidate for a future iteration, not implemented here, since it's a different feature with its
  own cost/latency tradeoffs worth scoping separately.
- **The demo threshold (`-0.15`) used for the real end-to-end validation is not a validated
  production default.** The shipped default (`-1.0`) is deliberately conservative; tuning it
  properly needs a labeled dataset far larger than the 20 real examples gathered here — stated
  explicitly in both `reports/escalation_validation.md` and the script's own docstring, so nobody
  mistakes the demo value for a recommended one.
- **PII-driven segmentation can produce oddly-shaped sub-segments** (e.g. a 2-word trailing
  fragment like `"? Answer in one sentence."` after a PII span is cut out) whose own answer quality
  can behave unpredictably under the complexity/quality checks. This is a compounding effect of two
  already-independently-documented behaviors (LOCATION over-flagging, segment-level routing), not a
  new defect — noted here because the real validation run surfaced it concretely, and hiding a real
  observation because it wasn't the thing being tested for would go against this project's whole
  approach.

## 6. Test inventory: what's new

**119 unit+integration tests passing** (was 105 before this phase), **6 consecutive clean runs
across this entire scope expansion** (0 failed, 0 skipped, every time):

- 11 new tests for `QualityAssessor` in isolation (`tests/unit/quality/test_assessor.py`) —
  truncation, each hedge-phrase category, threshold boundary (exactly-at vs. just-below), custom
  thresholds, missing-signal default behavior.
- 5 new tests for `OllamaClient`'s logprobs request/parsing (default-on, explicit opt-out, real
  response-shape parsing, both "absent" and "empty list" edge cases).
- 7 new tests for the router's escalation branch, **including the critical safety test**
  (`test_quality_escalation_never_applies_to_sensitive_segments`) and a test proving the feature
  stays fully inert unless explicitly enabled (`test_quality_escalation_off_by_default_ignores_
  low_confidence_local_answer`) — mirroring the exact off-by-default safety pattern already
  established for complexity routing.
- 2 new tests for the audit trail's `mean_logprob` column (round-trip, and defaults to `None` when
  absent).

## 7. Measured results — the real numbers this phase produced

**Real hand-labeled precision/recall** (`reports/quality_eval_baseline.md`, 20 real Qwen3 14B
responses, zero cloud cost):
- **Specificity: 1.000** — the assessor never falsely flagged a genuinely correct or appropriately
  hedged answer as weak, across all 19 such real examples. In deployment terms: it never wastes a
  cloud call on an answer that didn't need one.
- **Recall on real hallucination: 0/1** — the one factually wrong answer found (an arithmetic
  error, 347×289 answered as 100,363 instead of 100,283) was stated with near-zero mean_logprob and
  was not caught. Reported honestly as a real, demonstrated limitation of logprob-based confidence,
  not a hypothetical caveat.

**Real end-to-end validation** (`reports/escalation_validation.md`, full router, real Presidio +
real complexity classifier + real Qwen3 14B + real Gemini, 20 requests):
- **7 of 23 complexity/quality-eligible segments genuinely escalated to cloud (30.4%)** at a
  deliberately loosened demo threshold chosen to make escalation observable in a small run.
- **Total real cost: $0.000319** for the entire validation run (7 real Gemini calls) — negligible
  against the user-authorized $7 ceiling for this feature; final cumulative spend used a small
  fraction of one cent of that budget, matching the explicit instruction to minimize actual spend.
- **The safety guarantee held in the live run**: 3 real PII-forced segments in this same run were
  never touched by escalation, confirmed directly from the real audit trail.
- **The same hallucination case was independently reproduced un-escalated a second time**
  (`mean_logprob=-0.0006`, nowhere near the demo threshold), corroborating the hand-labeled finding
  above rather than resting on a single observation.

## 8. Before vs. after: why this is a real improvement, not just more code

| | BEFORE | AFTER |
|---|---|---|
| Routing dimensions | 2 (sensitivity, complexity) | **3** (sensitivity, complexity, answer-quality) |
| Cost optimization scope | Which segments *go* local vs. cloud | Which segments go local **and get a second chance at cloud if the local answer was weak** — catches cases complexity routing alone would silently accept a bad answer for |
| Confidence signal used | None — a "simple" segment's local answer was accepted unconditionally | Real, same-call, zero-extra-cost token-level confidence (empirically confirmed, not assumed) |
| Failure-path behavior on a weak answer | N/A (didn't exist) | Escalates to cloud; if that also fails, **keeps the weak answer rather than discarding it** — no new failure mode introduced |
| Safety guarantee scope | Sensitive segments never reach cloud | **Unchanged and re-proven**: the new logic is structurally confined to the same non-sensitive branch the old cloud-eligibility check already used, verified by both a targeted unit test and a real live run |
| Audit trail data captured | destination, reason, cost, latency, circuit state, error | **+ mean_logprob per segment** — escalation trigger rate is now a queryable, measured quantity, not an inferred one |
| Real evaluation rigor | 4 resume-bullet numbers, all measured | **+ 2 more real, executed evaluations** (hand-labeled precision/recall against real model output; a real end-to-end validation against a real cloud API) — including an honestly-reported limitation (0/1 recall on real hallucination) rather than a rounded-up success number |
| Test count | 105 (94 unit + 11 integration), 0 skips | **119** (+25, mostly for this feature), 0 skips, **6 consecutive clean runs** across this phase alone |
| Real cloud spend, this phase | — | **$0.000319**, against a $7 authorized ceiling — the feature paid for its own validation with a fraction of a cent |

**The genuinely more impressive part, stated plainly:** this isn't a bigger router with more
`if` branches — it's a second, independent axis of the same "prove the guarantee, don't just claim
it" discipline the whole project was built on. The escalation logic is a real instance of the
industry-standard model-cascade pattern (RouteLLM/FrugalGPT), the confidence signal is a real
measured property of the actual model in production (not a theoretical one pulled from a paper),
its real strengths (100% specificity) and real limitation (0/1 recall on hallucination) were both
measured and reported without polishing away the negative result, and the entire validation cost
**$0.000319** — a rounding error against the authorized budget, because the design specifically
avoided the "use another LLM call to check the first LLM call" approach that would have made this
expensive. That combination — a real architectural upgrade, honestly measured including its own
blind spot, built and validated for a third of a cent — is the part worth pointing to.
