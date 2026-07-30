# Evaluation Report

This consolidates every real, executed measurement produced this project. Every number below was
actually run, not estimated — see `DECISIONS.md` for the eleven real bugs/findings found and fixed
along the way, and the individual `reports/*.md` files for full methodology. **All four
resume-relevant numbers are complete and real**, plus a third scope expansion (the quality-
escalation cascade, section 5) and a containerized deployment (section 6) on top of the original
scope. For the full before/after architecture and code-review writeup of the escalation cascade
specifically, see `SNAPSHOT_BEFORE_ESCALATION.md` / `SNAPSHOT_AFTER_ESCALATION.md`.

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
run** (`reports/load_test_baseline.md` part 1). **Real cumulative cloud spend across the entire
project, every phase combined: ~$0.016–0.02** (full itemized breakdown in `PROGRESS.md`,
"Engineering metrics at a glance") — against $5–7 authorized ceilings across the project's two
money-gated phases, never close to either.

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

## Beyond the four resume bullets: three tested scope expansions

**Complexity-aware routing** (`src/hybrid_llm_processor/complexity/`): a second routing dimension
— TF-IDF + logistic regression classifies non-sensitive segments as "simple" (routes local first,
saving cloud cost beyond what privacy alone requires) or "complex" (cloud first, as before).
**Measured: 5-fold cross-validated accuracy 0.950** on a 40-example seed dataset. Off by default,
fully tested including the "never consulted for sensitive content" guarantee.

**Live observability dashboard** (`frontend/`, React + TypeScript): reads the system's real audit
trail via two API endpoints. Driven end-to-end with Playwright against the real backend and real
Gemini calls — zero console errors, verified in both light and dark mode. Caught a real
data-completeness bug in the process: the audit trail was silently discarding the actual reason a
call failed, now fixed and regression-tested. Later extended twice more (see `DECISIONS.md`): to
show which specific model answered each segment, and to show the model's actual response text —
each verified live against the real backend, the second catching a real stale-process testing
artifact along the way, not a code defect.

## 5. Quality-check-and-escalate cascade (third scope expansion — the model-cascade pattern)

A third, independent routing dimension on top of sensitivity + complexity: when a non-sensitive,
complexity-routed-local segment's own answer looks weak — measured via the local model's own
token-level confidence (Ollama's real `logprobs`, confirmed empirically before building against
it, never assumed from docs) — it escalates to the cloud arm instead of being accepted as-is. The
same pattern used by production LLM-routing systems (RouteLLM, FrugalGPT).

**Real hand-labeled precision/recall** (`reports/quality_eval_baseline.md`, 20 real Qwen3 14B
responses, zero cloud cost): **100% specificity** (never wastes a cloud call on an
already-good answer), **0/1 recall** on a real arithmetic hallucination (347×289 answered
incorrectly, stated with near-zero uncertainty) — an honest, reported limitation of logprob-based
confidence, not smoothed over. Mean token log-probability measures linguistic predictability of the
model's own phrasing, not factual correctness — a real, demonstrated finding, not a theoretical
caveat.

**Real end-to-end validation** (`reports/escalation_validation.md`, full router, real
Presidio + real complexity classifier + real Qwen3 14B + real Gemini): **7 of 23 eligible segments
escalated (30.4%)** at a deliberately loosened demo threshold, **total real cost $0.000319**. The
safety guarantee (escalation structurally cannot reach a sensitivity-forced-local segment) held in
this live run — 3 real PII-forced segments were untouched, confirmed directly from the audit trail,
not just asserted. The same hallucination case, run again for real, again stayed un-escalated —
independently reproducing the limitation found in the hand-labeled sample.

Full architecture, code review, and before/after comparison: `SNAPSHOT_BEFORE_ESCALATION.md` /
`SNAPSHOT_AFTER_ESCALATION.md`. 25 new tests for this feature alone (121 total project-wide),
including a dedicated test proving sensitive content never escalates regardless of confidence.

## 6. Containerized deployment (Docker)

Backend + dashboard packaged as containers (`Dockerfile`, `frontend/Dockerfile`,
`docker-compose.yml`), bridged to the host's natively-running Ollama (`host.docker.internal`)
rather than containerizing the 9GB local model — a deliberate choice, not a shortcut: full native
GPU speed, no WSL2 GPU-passthrough configuration needed. **Genuinely tested, not just built**:
containers built and started healthy, a real sensitive prompt through the containerized backend
reached the host's real Qwen3 14B (8.7s latency confirms real inference, not a stub) and real
Gemini, the frontend container's proxy correctly reached the backend container over the Docker
network, and the dashboard rendered with zero console errors in a real headless-browser check.
Image sizes: backend 3.12GB, frontend 408MB. Full detail: `DECISIONS.md`.

## The eleven real findings from this project, purely by executing it (full detail: DECISIONS.md)

Ten are code bugs; the eleventh (found most recently) was a testing-environment artifact rather
than a code defect, included because it was found the same way and is worth knowing about:

1. Test helper conflated `cloud_client=None` with "not provided."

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
11. *(Testing artifact, not a code bug)* A stale backend process from earlier in a dev session
    kept holding port 8000 after code changes; a new instance silently failed to bind
    (`WinError 10048`) and every request kept hitting the old code. Found by checking
    `netstat`/`tasklist` instead of assuming the new code was broken — the same discipline as the
    ten bugs above, just pointed at the test environment instead of the application.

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
- The quality-escalation cascade's demo threshold (-0.15) is not a validated production default,
  and confident hallucination is a known, measured blind spot, not a general fact-checking
  capability — see `reports/quality_eval_baseline.md`.
- The Docker frontend image runs Vite's dev server, not an optimized production build.
- Kubernetes was explicitly scoped and deliberately not pursued: a shallow local-cluster version
  would mostly demonstrate translating `docker-compose.yml` into YAML (low resume signal for the
  effort); a genuinely valuable version — multi-replica backend with real horizontal-scaling
  numbers — needs the SQLite audit trail moved to something safe for concurrent multi-pod writers
  first, which is real added scope, consciously deferred rather than rushed.

## Engineering metrics at a glance

Full itemized breakdown (codebase size, dependency counts, Docker image sizes, exact real
cumulative cloud spend) lives in `PROGRESS.md`, "Engineering metrics at a glance," to avoid
maintaining the same numbers in two places. Headline figures: **121 tests / 0 skipped**, **2,495
lines of source / 2,157 lines of tests**, **11 real findings from execution**, **~$0.016–0.02
total real cloud spend across the whole project**, **8 commits, all pushed**.
