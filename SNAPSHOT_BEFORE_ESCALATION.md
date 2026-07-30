# System Snapshot — BEFORE Quality-Escalation Cascade

**Date:** 2026-07-30. This is a frozen, standalone description of the Hybrid LLM Processor exactly
as it stood before the quality-check-and-escalate cascade was added. It exists so the follow-up
document (`SNAPSHOT_AFTER_ESCALATION.md`) has something concrete to diff against and can show,
point by point, what actually changed and why it's a real improvement rather than a claimed one.
Nothing here is aspirational — every number cited is a real measured result already committed to
`reports/` and `DECISIONS.md`; this document synthesizes them into one place.

---

## 1. What the system does

A prompt arrives → gets split into segments by whether each span contains PII → each segment is
routed independently:

- **Sensitive segments** (PII score above threshold) are forced to the **local** model, no matter
  what. Cloud is never even attempted for these — this is a structural guarantee, not a runtime
  check that could be bypassed.
- **Non-sensitive segments** go to **cloud** by default, or to **local first** if the optional
  complexity classifier says the task is "simple" (a cost optimization, off by default).
- Every routing decision — destination, reason, entities found, latency, cost, circuit-breaker
  state, error — is written to an async SQLite audit trail, which also feeds a live React
  dashboard.

The core selling point, proven rather than asserted: **sensitive content has a measured 1.000
accuracy rate of never reaching the cloud arm**, across every condition tested, including
deliberately induced failures and saturation.

## 2. Architecture

```
                          ┌─────────────────────────┐
   prompt ───────────────▶│   PiiDetector (Presidio  │
                          │   + spaCy en_core_web_lg)│
                          └────────────┬─────────────┘
                                       │ findings (char-offset spans)
                                       ▼
                          ┌─────────────────────────┐
                          │  segment_prompt()        │  merges overlapping/adjacent
                          │  (span-based segmenter)  │  findings into contiguous
                          └────────────┬─────────────┘  sensitive/non-sensitive spans
                                       │ list[Segment]
                                       ▼
                     ┌─────────────────────────────────────┐
                     │        HybridRouter._route_segment   │
                     │                                       │
      segment.is_sensitive?  ───yes──▶ force_local_reason set │
             │no                        (PII / detector-error │
             │                           / no-cloud-configured)│
             ▼                                       │
  enable_complexity_routing                            ▼
   & classifier says "simple"?             ┌─────────────────────┐
             │yes           │no            │   _call_local()      │──▶ blocked if
             ▼               ▼             │  (own circuit        │    local also
  _route_local_first    _route_cloud_first  │   breaker)           │    fails
   (local, fallback        (cloud, fallback └─────────────────────┘
   to cloud on failure)     to local on failure)
             │                    │
             ▼                    ▼
     ┌───────────────┐    ┌───────────────────────┐
     │ OllamaClient   │    │ CloudResourceGuard     │──▶ GeminiCloudClient /
     │ (Qwen3 14B)    │    │ (rate limit + concur-  │    StubCloudClient
     └───────────────┘    │  rency limit) + cloud   │
                          │  CircuitBreaker         │
                          └───────────────────────┘
                                       │
                                       ▼
                          ┌─────────────────────────┐
                          │   AuditTrail (aiosqlite) │──▶ /stats/summary,
                          │   POST-ROUTING HOOK       │    /stats/recent
                          └─────────────────────────┘         │
                                                               ▼
                                                    React + TS dashboard (Vite)
```

Two independent circuit breakers exist — one per arm (`_circuit_breaker` for cloud,
`_local_circuit_breaker` for local) — because a dead local model and a dead cloud API fail in
different ways and at different costs, and each needs to stop hammering a backend that's down
without affecting the other arm.

## 3. Component inventory

| Module | Responsibility |
|---|---|
| `detector/pii_detector.py` | Wraps Presidio's `AnalyzerEngine` + spaCy; curated 10-entity list (not Presidio's full ~30) to avoid over-triggering on low-value entities like `DATE_TIME`/`URL`. |
| `router/segmenter.py` | Turns overlapping/adjacent PII findings into merged contiguous spans, then splits the prompt into alternating sensitive/non-sensitive `Segment`s. |
| `router/router.py` | `HybridRouter` — the routing state machine described above; deny-by-default, no fallthrough path to cloud. |
| `llm_clients/ollama_client.py` | Local backend. Talks to Ollama's `/api/generate`. `think=False` by default (a real 5-6x latency fix found this session). |
| `llm_clients/gemini_client.py` | Cloud backend via `google-genai` SDK, `gemini-flash-lite-latest`. |
| `llm_clients/stub_cloud_client.py` | Deterministic, free, no-network double for load tests and cost-sweep runs that shouldn't touch a real paid API. |
| `guardrails/circuit_breaker.py` | CLOSED/OPEN/HALF_OPEN breaker, independently instantiated for local and cloud. |
| `guardrails/rate_limiter.py` + `CloudResourceGuard` | Sliding-window rate limit + concurrency cap, composed together, applied only to the cloud arm. |
| `guardrails/audit_trail.py` | Async SQLite (aiosqlite, WAL) record of every decision — compliance log and the dashboard's/eval harness's data source. |
| `complexity/classifier.py` | TF-IDF + logistic regression, "simple" vs. "complex" — off by default, used only to decide local-first vs. cloud-first for **already non-sensitive** segments. |
| `api/main.py`, `api/app.py` | FastAPI service: `/process`, `/health`, `/stats/summary`, `/stats/recent`, CORS-enabled for the dashboard. |
| `frontend/` | React + TypeScript + Vite dashboard: stat tiles, circuit-breaker badges, recent-activity table, prompt-tester panel. |
| `eval/` | F1 scorer, cost report, latency stats, `ResourceMonitor` (psutil-based CPU/memory sampler with correct process-tree handling on Windows). |

## 4. Model choices, and why

- **PII detection: Microsoft Presidio + spaCy `en_core_web_lg`.** Chosen over a hand-rolled
  regex/NER stack per the project's explicit research requirement — Presidio is the
  industry-standard open-source PII toolkit (checksum recognizers for SSN/credit-card/IBAN,
  context-aware confidence scoring, pluggable NLP engine).
- **Local model: Qwen3 14B via Ollama**, not a LLaMA variant as the original resume wording
  literally said. A deliberate, logged deviation — researched against 2026 benchmarks for this
  machine's actual hardware (RTX 5080, 16GB VRAM) rather than picked by name-recognition. Ollama
  (the serving layer) is unchanged; only which model runs behind it differs. Swapping to a LLaMA
  tag is a one-line config change if literal resume-wording match matters more than the
  researched-best pick.
- **Cloud model: Google Gemini, `gemini-flash-lite-latest`.** Chosen for genuine zero-cost testing
  headroom (free tier: 15 RPM / 1,000 requests per day, no credit card required at the time). The
  originally pinned version string (`gemini-2.5-flash-lite`) had already been deprecated for new
  users by the time it was actually called — fixed by switching to the `-latest` alias pattern,
  which is now the standing convention for any future Gemini model swap.

## 5. Code review (self-assessment, as of this snapshot)

**Structural strengths:**

- **Deny-by-default is enforced by code shape, not a runtime flag.** The only method that ever
  calls the cloud client (`_call_cloud_guarded`) is reached from exactly two call sites
  (`_route_cloud_first`, `_route_local_first`), and both are only reachable from the
  "segment is NOT sensitive" branch of `_route_segment`. A sensitive segment's code path
  (`force_local_reason is not None`) never touches `_call_cloud_guarded` at all — there is no
  `if`/`else` a future edit could silently flip, because the cloud call is structurally absent
  from that branch, not merely gated.
- **Fail-closed detector errors.** If Presidio itself throws, the router does not shrug and treat
  the prompt as clean — it manufactures a single whole-prompt sensitive segment and forces it
  local. A broken PII detector degrades to "more conservative," never "silently permissive."
  This was a deliberate design decision, not an accident, and it's tested
  (`test_detector_error_forces_local` — see test inventory below for the general pattern).
- **Real concurrency, not just async syntax.** The synchronous, CPU-bound Presidio call is run via
  `asyncio.to_thread` specifically because spaCy's Cython inner loops release the GIL — this was
  verified, not assumed, by a regression test (`FakeDetector(sleep_s=0.2)`) that fails if a future
  edit accidentally calls `.analyze()` directly on the event loop again.
- **The audit trail redacts, never stores raw sensitive text** — `_redact_for_audit()` writes only
  `[REDACTED {n} chars: {entity_types}]` for any segment flagged sensitive, so the compliance log
  can never become a second leak surface for the exact data it's supposed to be proving wasn't
  leaked.
- **Two independent circuit breakers, not one shared one** — found necessary by actually load
  testing: a dead local model and a dead cloud API have very different failure costs (a local
  connection-refused in this environment costs 2-4 seconds; a cloud timeout is a different shape
  entirely), and coupling them would let one arm's outage trip the breaker for the other.

**Known limitations (logged, not hidden):**

- **LOCATION entity over-flagging.** Presidio's LOCATION recognizer fires on any geographic
  mention ("Seattle" in a weather question), not just addresses — measured precision 0.500,
  6 predicted / 3 false positives, in `reports/pii_eval_baseline.md`. This only pushes *more*
  traffic to the (safe) local arm than strictly necessary — it never leaks anything — so it was
  deliberately deferred rather than patched with an unvalidated heuristic (a digit/street-suffix
  gate was considered and explicitly rejected as an untested precision/recall trade).
- **Ollama's own concurrency ceiling.** A single Ollama instance serving one 14B model on one GPU
  handles ~2 concurrent sessions cleanly, degrades sharply at 4, and is saturated by 8
  (`reports/load_test_baseline.md` part 1) — a real, measured architectural ceiling of the serving
  layer itself, not a bug in this project's routing code. Scaling past it would mean vLLM instead
  of Ollama, logged as a candidate, not implemented (legitimately out of scope for what this
  project needed to demonstrate).
- **The cloud rate limiter is in-process, not distributed.** `CloudResourceGuard`'s sliding window
  lives in one process's memory — correct for this single-instance deployment, would need a shared
  store (Redis, etc.) behind a real multi-instance deployment. Not a gap for what's being
  demonstrated here, but worth naming rather than letting it pass unremarked.
- **The executor pool sizing default.** The stub-cloud sweep's own throughput degrades (not just
  plateaus) past ~concurrency 100-150, traced to Python's default thread-pool executor
  (`min(32, cpu_count()+4)` = 20 threads on this machine) saturating under CPU-bound Presidio
  inference. A larger explicit executor or a process pool would extend this ceiling — logged as a
  candidate, not implemented, since the measured numbers already exceed the resume's stated target.

## 6. Test inventory (as of this snapshot)

**105 tests collected, all green, zero skips**: 94 unit + 11 integration (`tests/unit/`,
`tests/integration/`). Breakdown by area:

- `router/test_router.py` (8 tests) + `router/test_segmenter.py` (10 tests) — the routing state
  machine and span-merging logic, including the paranoid safety test pattern (e.g.
  `test_complexity_classifier_never_consulted_for_sensitive_segments`) that proves a guardrail
  can't accidentally leak into the wrong path, not just that it doesn't in the tested cases.
- `guardrails/test_circuit_breaker.py`, `test_rate_limiter.py`, `test_audit_trail.py` — breaker
  state transitions (CLOSED→OPEN→HALF_OPEN→CLOSED), sliding-window rate limiting +
  concurrency caps, and the SQLite schema/round-trip including the `error` column.
- `llm_clients/test_ollama_client.py`, `test_gemini_client.py`, `test_stub_cloud_client.py` —
  including `test_think_false_by_default` / `test_think_true_when_explicitly_requested`
  (regression tests for the 5-6x latency bug).
- `complexity/test_classifier.py` — TF-IDF/logistic-regression classifier correctness.
- `eval/test_f1.py`, `test_cost_report.py`, `test_dataset.py`, `test_resource_monitor.py` —
  including a regression test that spawns a real CPU-busy child process to catch the
  `psutil.Process`-identity bug found this session.
- `api/test_app.py` — FastAPI route behavior, CORS, `/stats` endpoints.
- `integration/test_pii_detector.py`, `test_ollama_live.py` — run against the **real** Presidio
  model and the **real** running Ollama server (not mocked), by design — the whole point of the
  project's "test extensively, don't fake it" requirement.

## 7. Measured results (all real, not estimated — full methodology in `reports/*.md`)

| Resume claim | Measured result |
|---|---|
| PII detection ~0.89 macro F1 floor | **0.921 macro F1**, **0.935 sensitivity F1** (48-example hand-labeled dataset, `reports/pii_eval_baseline.md`) |
| -28% median latency, ≤800ms p95 @ 120 RPS | **Local 30.6% faster than cloud** (2104.8ms vs 3034ms median, real Qwen3 vs real Gemini) **and** **547.9ms p95 @ 172 RPS** (stub-cloud sweep, concurrency 50) — both real measurements beat their respective targets (`reports/load_test_baseline.md`, `reports/gemini_validation.md`) |
| Lowered cloud cost + local CPU usage | **46.0% local fraction, $0.009159 estimated savings** vs. all-cloud counterfactual, from a run where every sensitive segment got a real local completion (zero `blocked`) (`reports/load_test_baseline.md` part 1) |
| Scaled to multiple concurrent users, consistent accuracy | **1.000 accuracy held at every concurrency level up to 300 concurrent stub-cloud sessions**, and **1.000 accuracy across the full real local+cloud mixed run** — the one guarantee that actually matters (no sensitive segment ever reaches cloud) never broke, even where raw throughput/availability genuinely degraded under saturation |

**Two tested scope expansions beyond the four resume bullets:**
- **Complexity-aware routing**: 0.950 five-fold cross-validated accuracy (40-example seed dataset),
  off by default, fully tested including the "never consulted for sensitive content" guarantee.
- **Live React dashboard**: Playwright-verified end to end (real backend, real Gemini calls), zero
  console errors, light+dark mode, caught one real data-completeness bug (audit trail silently
  discarding failure reasons) in the process of testing it.

## 8. The ten real bugs found this session (full detail: `DECISIONS.md`)

1. Test helper conflated `cloud_client=None` (a meaningful "no cloud arm") with "not provided."
2. A router test's PII finding span didn't cover its whole test prompt — the test's assumption was
   wrong, not the router.
3. The eval dataset used three placeholder SSNs Presidio's checksum recognizer explicitly
   blacklists as textbook examples.
4. The router called Presidio's synchronous, CPU-bound `analyze()` directly on the event loop,
   serializing every concurrent request behind each other.
5. The load test's own accuracy metric checked the wrong scope ("no cloud anywhere in the whole
   response" instead of per-segment), misreporting a correctly-behaving router as ~0% accurate.
6. The audit trail's SQLite schema never had an `error` column — the computed failure reason was
   silently discarded before it ever reached storage. Found via live Playwright dashboard testing.
7. The load test silently inherited `.env`'s real Gemini credentials (pydantic-settings reads
   `.env` directly regardless of process env vars) and made ~55 real API calls ($0.0011) before
   being fixed to force the stub explicitly via non-empty env var overrides.
8. `ResourceMonitor` watched the wrong OS process on Windows (missing that `python -m uvicorn`
   spawns a separate child doing the actual work), then still misreported 0% CPU due to a
   `psutil.Process` object-identity subtlety (fresh objects reset the internal delta baseline).
9. The pinned Gemini model name (`gemini-2.5-flash-lite`) had already been deprecated for new users
   by the time it was actually called — switched to the `gemini-flash-lite-latest` alias.
10. Qwen3 defaulted to a "thinking" mode generating ~170 reasoning tokens before a 2-token answer
    — a real 5-6x latency cost, fixed by sending `"think": false` by default.

All ten were found by *executing* the system (curl tests, live dashboard sessions, real load
tests) — none were found by static code review alone, which is the whole argument for why this
project's "test multiple times, don't just assert it works" requirement mattered in practice.

## 9. Money spent to date

**~$0.0032 cumulative real cloud spend** (12 real Gemini validation calls at $0.002774, plus
~55 real calls at $0.001106 from bug #7 above before the stub-forcing fix landed) against a
user-authorized $5 minimum-remaining budget on a $10 account. Negligible, and every real-money
call was either deliberate and paced (`scripts/run_gemini_validation.py`) or an accidentally-real
call that was immediately caught, fixed, and logged rather than left unremarked.

## 10. What comes next

This document is the "before" half of a two-part comparison. The next phase adds a
**quality-check-and-escalate cascade**: when the local model answers a non-sensitive, complexity-
routed-local segment, its own token-level confidence (via Ollama's real `logprobs` support,
confirmed empirically before building against it) is checked; a genuinely weak answer gets
escalated to the cloud arm instead of being accepted as-is — the same industry pattern used by
RouteLLM/FrugalGPT-style model cascades, applied here as a second, independent axis of
cost/quality optimization layered on top of (never instead of) the sensitivity guarantee already
proven above. See `SNAPSHOT_AFTER_ESCALATION.md` for the result.
