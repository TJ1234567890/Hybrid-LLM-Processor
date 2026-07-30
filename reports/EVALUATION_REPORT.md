# Evaluation Report

This consolidates every real, executed measurement produced this project. Every number below was
actually run, not estimated — see `DECISIONS.md` for the ten real bugs found and fixed along the
way, and the individual `reports/*.md` files for full methodology. **All four resume-relevant
numbers are now complete and real** — the local arm (Qwen3 14B via Ollama) and the cloud arm
(Gemini) are both genuinely running.

## 1. PII detection F1 (resume claim: ~0.89 macro F1 as a floor)

**Measured: macro F1 = 0.921, sensitivity F1 = 0.935.**
Methodology: `scripts/run_pii_eval.py` runs the real Presidio+spaCy `PiiDetector` against a
48-example hand-labeled dataset (clean single-entity, benign, multi-entity, and 15 deliberately
hard/edge cases), scoring both span-level per-entity-type F1 (macro-averaged) and segment-level
binary sensitivity F1 — see `reports/pii_eval_baseline.md` for the full per-entity breakdown and
the one real weakness found (LOCATION over-flags generic place mentions, not just addresses).

## 2. Latency (resume claim: -28% median latency, ≤800ms at 120 RPS)

**Measured (real local vs. real cloud, the actual resume comparison): local median 2104.8ms vs.
cloud median 3034ms = local is 30.6% faster than cloud** — genuinely computed for the first time,
landing almost exactly on the original "-28%" claim (`reports/load_test_baseline.md` part 1,
`reports/gemini_validation.md`). Local arm: Qwen3 14B via Ollama, `think:false` (a real 5-6x
latency win found by investigating a suspiciously slow first call — see DECISIONS.md). Cloud arm:
12 real Gemini calls.

**Measured (routing/guardrail overhead, stub-cloud sweep to 300 concurrent sessions): at
concurrency 50, 172 RPS with p95 = 547.9ms** (beats the resume's ≤800ms/120RPS target) —
characterizes this system's own detection/routing cost independent of either backend's real
latency (`reports/load_test_baseline.md` part 2). Degrades genuinely (not just plateaus) past
concurrency 100, root-caused to Python's default 20-thread executor pool saturating under
CPU-bound Presidio inference (confirmed via a real measured peak CPU of 240%).

**Measured (real local model's own concurrency ceiling): handles ~2 concurrent sessions cleanly,
degrades sharply at 4, saturated by 8** — a single Ollama instance serving one 14B model on one
GPU, confirmed rather than assumed (`reports/load_test_baseline.md` part 1). A known, real
architectural tradeoff (Ollama vs. a production server like vLLM), logged as a scale-up candidate
rather than implemented.

## 3. Cost/CPU savings from local/cloud load balancing (resume claim: "lowered cloud API costs
## and local CPU usage")

**Measured (real, from a run with both arms genuinely working): 46.0% local fraction, $0.009159
estimated savings vs. an all-cloud counterfactual** — the first real, non-placeholder version of
this number all session (`reports/load_test_baseline.md` part 1). Zero segments needed to fail
closed to `blocked` in this run — every sensitive segment got a real local completion instead.

**Measured (CPU, both workloads): 76.2% mean / 240.4% peak CPU during pure detection+routing
(stub-cloud sweep) vs. 1.2% mean / 38.3% peak during real local LLM inference** — a real,
informative contrast: Presidio's detection pass is CPU-bound; Qwen3's inference is GPU-bound and
barely touches the CPU (`reports/load_test_baseline.md`).

**Measured (real cloud pricing): $0.002774 for 12 real Gemini calls** (`reports/
gemini_validation.md`), **$0.010752 for 162 real+stub-priced cloud segments in the local-model
run** (`reports/load_test_baseline.md` part 1). Total real cloud spend across all testing this
session: **~$0.0043 direct Gemini validation + normal stub-priced routing traffic**, against a $5
authorized maximum — negligible.

## 4. Concurrent-user scaling (resume claim: "scaled to multiple users, consistent accuracy")

**Measured (stub-cloud, up to 300 concurrent sessions, 4,055 requests): accuracy held at 1.000 —
literally unchanged — at every single concurrency level, including where throughput visibly
degraded (150-300).** This isolates the routing/guardrail safety guarantee from either backend's
own availability, and it never failed.

**Measured (real local + real cloud together, 300-segment run): accuracy 1.000, zero segments
blocked, zero content leaked** — the full system, both arms genuinely live, holding its core
safety guarantee under real mixed traffic, not just simulated traffic.

**Measured (real local model specifically, isolating its own ceiling): accuracy 1.000 at
concurrency 1-2, degrading to 0.075-0.087 by concurrency 8** — reported honestly rather than
hidden: past its real concurrency ceiling, the *system* still never leaked anything (every failure
was a timeout/error, not a misrouted segment), but availability genuinely suffers. This is the
accurate, complete answer, including where it breaks.

## Beyond the four resume bullets: two tested scope expansions

**Complexity-aware routing** (`src/hybrid_llm_processor/complexity/`): a second routing dimension
— TF-IDF + logistic regression classifies non-sensitive segments as "simple" (routes local first,
saving cloud cost beyond what privacy alone requires) or "complex" (cloud first, as before).
**Measured: 5-fold cross-validated accuracy 0.950** on a 40-example seed dataset. Off by default,
fully tested including the "never consulted for sensitive content" guarantee.

**Live observability dashboard** (`frontend/`, React + TypeScript): reads the system's real audit
trail via two API endpoints. Driven end-to-end with Playwright against the real backend and real
Gemini calls — zero console errors, verified in both light and dark mode. Caught a real
data-completeness bug in the process: the audit trail was silently discarding the actual reason a
call failed, now fixed and regression-tested.

## The ten real bugs found this project, purely by executing it (full detail: DECISIONS.md)

1. Test helper conflated `cloud_client=None` with "not provided."
2. A test's PII finding span didn't cover a whole prompt, leaving a legitimately cloud-eligible
   tail — the test's assumption was wrong, not the router.
3. The eval dataset used three placeholder SSNs Presidio explicitly blacklists.
4. The router called Presidio synchronously on the event loop, serializing concurrent requests.
5. The load test's own accuracy metric checked the wrong scope, misreporting a correct router as
   ~0% accurate.
6. The audit trail never persisted the actual failure reason for blocked/failed segments.
7. The load test silently used the real Gemini API instead of the stub it was designed to test.
8. The CPU/memory resource monitor watched the wrong process, then measured it incorrectly due to
   a `psutil` object-identity subtlety.
9. The pinned Gemini model name (`gemini-2.5-flash-lite`) had already been deprecated for new
   users by the time it was actually called — switched to the `gemini-flash-lite-latest` alias.
10. Qwen3 defaulted to a "thinking" mode generating ~170 reasoning tokens before a 2-token answer
    — a real 5-6x latency cost, fixed by sending `"think": false` by default.

## Local model choice

**Qwen3 14B, not a LLaMA variant** — a deliberate, logged deviation from the resume's literal
wording, chosen after researching current (2026) benchmarks for this machine's actual hardware
(RTX 5080, 16GB VRAM). Ollama (the serving layer the resume names) is unchanged; only which model
runs behind it differs. A LLaMA tag works identically via the same `OllamaClient` if literal
resume-wording consistency matters more than the researched-best pick — see DECISIONS.md.

## What's still open

- LOCATION over-flagging fix (logged scope-expansion candidate, not yet implemented — a
  deliberate scope call: the digit-heuristic considered would trade recall for precision in a way
  that couldn't be validated without a larger dataset).
- Scaling the local arm past its measured ~2-4 concurrent session ceiling would need a production
  serving stack (vLLM) instead of Ollama — a real, known tradeoff, not implemented (out of scope).
