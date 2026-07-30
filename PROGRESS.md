# Progress / Resume-Here Log

Purpose: if this session ends (usage limit, context reset, new machine) a future session should
be able to read this file plus `DECISIONS.md` and continue without re-deriving context. Update
this file at every meaningful checkpoint — not just at the very end of a work session.

## Current phase

**Phase 7: in progress — quality-check-and-escalate cascade.** Phase 6 (below) is complete and
frozen as `SNAPSHOT_BEFORE_ESCALATION.md`. Now building a third routing dimension on top of it: the
local model's own token-level confidence (real Ollama `logprobs`, confirmed empirically) decides
whether to escalate a locally-answered segment to cloud. Code + 25 new tests done (119 unit+
integration passing, 3 consecutive clean runs, zero skips). Remaining: hand-curated weak/strong
eval dataset, real small-scale Qwen3+Gemini validation (budget: max $7, minimize actual spend,
uses only the already-authorized API key), then `SNAPSHOT_AFTER_ESCALATION.md` with the comparison.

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
3. Committing this work to git — nothing has been committed yet this session (all changes are
   untracked/working-tree). Only do this if/when the user explicitly asks.

## How to resume this session

1. Read this file, then `DECISIONS.md` (top entries = most recent), then `reports/
   EVALUATION_REPORT.md` for the final state of all four resume-relevant numbers.
2. Run `.venv/Scripts/python.exe -m pytest -m "unit or integration" -v` (94 unit + 11 integration
   expected, zero skips) to confirm nothing has regressed. Requires the venv, spaCy model, and a
   running Ollama with `qwen3:14b` pulled (`ollama serve` + `ollama list` to check).
3. `frontend/`: `npm run build` to confirm the dashboard still compiles (Node.js at
   `C:\Users\tejes\AppData\Local\Programs\Nodejs` or wherever winget placed it, not on PATH by
   default in a fresh shell — see DECISIONS.md for the exact pattern used all session).
4. Everything in "Not started yet" above is optional polish, not a blocker — the project satisfies
   its own Definition of Done as written.
5. Keep updating this file and `DECISIONS.md` if more work happens, and keep actually running
   things — ten real bugs this session were invisible to code review and only found by execution.
