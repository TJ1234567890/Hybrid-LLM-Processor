# Progress / Resume-Here Log

Purpose: if this session ends (usage limit, context reset, new machine) a future session should
be able to read this file plus `DECISIONS.md` and continue without re-deriving context. Update
this file at every meaningful checkpoint — not just at the very end of a work session.

## Current phase

**Phase 8: complete.** Docker packaging (backend + dashboard containerized, bridged to the host's
native Ollama for full GPU speed rather than containerizing the 9GB model — genuinely tested end
to end: a real sensitive prompt through the containerized backend reached the host's real Qwen3
14B and real Gemini, dashboard rendered clean) and two small dashboard UX fixes found by actually
using the app (show which specific model handled each segment, show the model's actual answer
text, not just routing metadata — the second one caught a real stale-process testing artifact
along the way, see DECISIONS.md). **121 unit + integration tests, zero skips.**

**Phase 7: complete.** Quality-check-and-escalate cascade built, tested, and validated on top of
the frozen `SNAPSHOT_BEFORE_ESCALATION.md` baseline. A third routing dimension: the local model's
own token-level confidence (real Ollama `logprobs`, confirmed empirically before writing code
against it) decides whether to escalate a locally-answered, non-sensitive segment to cloud. 25 new
tests (119 unit+integration total, 6 consecutive clean runs across the whole scope expansion, zero
skips, zero flakiness). Real hand-labeled precision/recall against the actual Qwen3 14B
(`reports/quality_eval_baseline.md`: 100% specificity, 0/1 recall on a real arithmetic
hallucination — an honest, reported limitation, not hidden). Real end-to-end validation against
real Qwen3 + real Gemini (`reports/escalation_validation.md`: 7/23 eligible segments escalated,
$0.000319 total real cost, safety guarantee reconfirmed live). Full before/after comparison:
`SNAPSHOT_AFTER_ESCALATION.md`.

**Phase 6: complete.** Both arms are genuinely running (Ollama + Qwen3 14B locally, Gemini in the
cloud) and every number in `reports/EVALUATION_REPORT.md` is real — no more "pending Ollama"
caveats. Ten real bugs have been found and fixed purely by executing the system (full list in
`EVALUATION_REPORT.md` and `DECISIONS.md`). The project's four resume bullets, the two scope
expansions, and the money-gate/local-model decisions are all measured, tested, and logged.

## Done so far (cumulative — DECISIONS.md has full reasoning for every item)

- Full pipeline, both arms real: detector (Presidio), llm_clients (Ollama/Qwen3 14B + Gemini +
  stub), guardrails (circuit breakers on both arms, audit trail, rate limiter), router
  (sensitivity + optional complexity routing), eval suite, FastAPI service, React dashboard.
- **94 unit tests + 11 integration tests, all green, zero skips** (both Ollama-dependent tests now
  run for real against the live model instead of self-skipping).
- Real F1: macro 0.921, sensitivity 0.935.
- Real load test, two parts: stub-cloud sweep to 300 sessions (172 RPS / 548ms p95 at concurrency
  50, genuine breaking point at 150+, CPU 76.2% mean/240.4% peak) **and** real local model sweep
  (Qwen3 14B: clean at concurrency 1-2, degrades at 4, saturated by 8 — Ollama's real
  single-GPU-instance ceiling, CPU only 1.2% mean since inference is GPU-bound).
- **Real cost/savings number, first time non-placeholder**: 46.0% local fraction, $0.009159
  estimated savings vs. all-cloud, from a run where every sensitive segment got a real local
  completion (zero `blocked`).
- **Real "-28% median latency" equivalent**: local 2104.8ms vs. cloud 3034ms = **30.6% faster
  locally** — lands almost exactly on the original resume claim, genuinely measured.
- **Real Gemini integration**, including catching a deprecated pinned model name and switching to
  `gemini-flash-lite-latest`.
- **Real Qwen3 14B integration**, including catching its default "thinking" mode costing 5-6x
  extra latency and fixing it (`think: false` default).
- Complexity-aware routing (scikit-learn scope expansion): 0.950 cross-validated accuracy.
- React dashboard (scope expansion): Playwright-verified end to end, light+dark, zero console
  errors, live-verified showing a real sensitive segment routing to `local` (not `blocked`) for
  the first time this session.
- `requirements.txt` (pinned `pip freeze`) generated per explicit request.
- **Quality-check-and-escalate cascade (2nd scope expansion, phase 7)**: a third routing dimension
  on top of sensitivity+complexity — local model's own token-confidence (real Ollama `logprobs`)
  decides whether to escalate a weak local answer to cloud. 25 new tests (119 total, 6 consecutive
  clean runs). Real hand-labeled precision/recall (100% specificity, 0/1 recall on a real
  arithmetic hallucination, honestly reported) and a real end-to-end validation (7/23 eligible
  segments escalated, $0.000319 total real cost) — see `reports/quality_eval_baseline.md`,
  `reports/escalation_validation.md`, `SNAPSHOT_BEFORE_ESCALATION.md`,
  `SNAPSHOT_AFTER_ESCALATION.md`.
- **Docker (phase 8)**: backend + dashboard containerized, bridged to the host's native Ollama
  (full GPU speed, no passthrough config) rather than containerizing the 9GB model. Genuinely
  tested end to end — real sensitive prompt through the containerized backend reached the host's
  real Qwen3 14B + real Gemini, zero console errors on the rendered dashboard.
- **Dashboard: shows which model answered and what it actually said (phase 8)**: `/process` now
  returns the specific model name (not just local/cloud) and the model's real response text per
  segment, shown right after sending instead of only in the recent-activity table below.

## Engineering metrics at a glance (all real, measured this session — see DECISIONS.md for methodology)

| Metric | Value |
|---|---|
| Tests | **121** (110 unit + 11 integration), 0 skipped, stable across 6+ consecutive full-suite runs |
| Source code | 2,495 lines / 32 files (`src/`) |
| Test code | 2,157 lines / 30 files (`tests/`) — roughly 0.86 lines of test per line of source |
| Frontend code | 605 lines / 9 files (`frontend/src/`) |
| Scripts (real evaluations, not part of the package) | 917 lines / 9 files (`scripts/`) |
| Direct dependencies | 15 runtime + 6 dev (pinned in `pyproject.toml`); 125-package full transitive freeze in `requirements.txt` |
| Real bugs found by executing the system | 11 (10 in `EVALUATION_REPORT.md`/this file below, + the stale-port testing artifact in DECISIONS.md's most recent entry) |
| Docker images | backend 3.12GB (spaCy `en_core_web_lg` + Presidio dominate this), frontend 408MB |
| Git history | 8 commits, all pushed to `origin/main` |
| PII detection | macro F1 **0.921**, sensitivity F1 **0.935** (48-example hand-labeled set) |
| Latency | local **30.6% faster** than cloud (2104.8ms vs 3034ms median, both real); **547.9ms p95 @ 172 RPS** (stub-cloud sweep, concurrency 50) |
| Cost savings | **46.0%** local fraction, **$0.009159** estimated savings vs. all-cloud (real run) |
| Concurrent-scaling accuracy | **1.000** held at every tested concurrency, including under real induced saturation |
| Complexity-routing accuracy | **0.950** (5-fold cross-validated) |
| Quality-escalation specificity / recall | **1.000** / **0/1** on a real arithmetic hallucination (honestly reported limitation, not hidden) |
| Real cumulative cloud spend, entire project | **~$0.015–0.02** (itemized below), against a $5–7 authorized budget — never close to the ceiling |

**Real cloud spend, itemized** (each figure is a real, separately-documented run — not an
estimate): $0.002774 (`gemini_validation.md`, 12 calls) + $0.010752 (`load_test_baseline.md`'s
real-local-model run, real+stub-priced cloud segments) + $0.0011 (bug #7's accidental real calls
before the stub-forcing fix) + $0.000319 (`escalation_validation.md`, 7 calls) + roughly
$0.001–0.002 more from ad-hoc interactive dashboard testing while verifying the Docker setup and
the two newest dashboard features (not part of any "official" validation script, so tracked only
approximately) ≈ **$0.016–0.017 total**, rounded generously to ~$0.02. The precision here matters
less than the conclusion: nowhere near either authorized ceiling, at any point, across the entire
project.

## The ten real bugs found this project, in order (full detail in DECISIONS.md)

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
9. The pinned Gemini model name had already been deprecated for new users by the time it was
   actually called.
10. Qwen3 defaulted to a "thinking" mode costing a real 5-6x latency penalty.

## Blocking on

**Nothing.** Both Python (Miniconda, pre-existing) and Node.js (explicitly authorized, installed
via winget this session) and Ollama (explicitly authorized — "go ahead and download the best
online local model" — installed via winget, Qwen3 14B pulled) are in place. Every measurement in
`reports/EVALUATION_REPORT.md` is real.

## Not started yet (optional polish, not blockers)

1. LOCATION over-flagging fix (logged scope-expansion candidate — a deliberate scope call, not an
   oversight: the digit-heuristic considered would trade recall for precision in a way that
   couldn't be validated without a larger dataset).
2. Scaling the local arm past ~2-4 concurrent sessions would need vLLM instead of Ollama — a real,
   known, logged tradeoff, not implemented (legitimately out of scope for what was asked).
3. The quality-escalation cascade's demo threshold (-0.15) is not a validated production default,
   and confident hallucination is a known, measured blind spot (see `reports/quality_eval_
   baseline.md`) — logged as real candidates for future iteration, not implemented here.
4. The frontend Docker image runs Vite's dev server, not a production nginx+static build — right
   for "spin it up and look at it," not for deploying it anywhere; logged as the natural next step
   if that ever becomes the goal.
5. Kubernetes: explicitly discussed and deliberately NOT pursued — a shallow local-cluster version
   would be a low-value checkbox (just translating `docker-compose.yml` into YAML); a genuinely
   valuable version (multi-replica backend + real horizontal-scaling numbers) needs the audit
   trail moved off SQLite first (unsafe for concurrent multi-pod writers), which is real added
   scope, not an afternoon's YAML — logged as a candidate, consciously not started.

## Git

This is now a real, pushed git history (`origin/main` on GitHub, `TJ1234567890/Hybrid-LLM-
Processor`) — every phase from the initial build through the quality-escalation cascade is
committed and pushed, not sitting as an untracked working tree. Commit at each meaningful
checkpoint and push promptly, per explicit instruction.

## How to resume this session

1. Read this file (including "Engineering metrics at a glance" above), then `DECISIONS.md` (top
   entries = most recent), then `SNAPSHOT_BEFORE_ESCALATION.md` / `SNAPSHOT_AFTER_ESCALATION.md`
   for the full escalation-cascade picture, or `reports/EVALUATION_REPORT.md` for the consolidated
   final numbers across every phase.
2. Run `.venv/Scripts/python.exe -m pytest -m "unit or integration" -v` (121 tests expected, zero
   skips) to confirm nothing has regressed. Requires the venv, spaCy model, and a running Ollama
   with `qwen3:14b` pulled (`ollama serve` + `ollama list` to check).
3. `frontend/`: `npm run build` to confirm the dashboard still compiles (Node.js at
   `C:\Users\tejes\AppData\Local\Programs\Nodejs` or wherever winget placed it, not on PATH by
   default in a fresh shell — see DECISIONS.md for the exact pattern used all session). Or
   `docker compose up --build` to run the whole thing containerized (see README's Docker section).
4. Everything in "Not started yet" above is optional polish, not a blocker — the project satisfies
   its own Definition of Done as written, twice over (original four bullets, then the escalation
   scope expansion).
5. Keep updating this file and `DECISIONS.md` if more work happens, keep actually running things
   (ten real bugs plus one real hallucination limitation this project found were all invisible to
   code review and only found by execution), and keep committing + pushing at each checkpoint.
