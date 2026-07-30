# Load Test — Baseline Results

Two separate, purpose-built runs live in this report: (1) the **real local model** (Qwen3 14B via
Ollama) at low concurrency, which is what actually answers the resume's local-arm claims, and (2)
the **stub-cloud** sweep up to 300 concurrent sessions, which characterizes this system's own
routing/guardrail/detector overhead independent of any specific backend's latency. Read both —
they measure different things and neither substitutes for the other.

## 1. Real local model (Qwen3 14B via Ollama) — the numbers that answer the resume claims

**Run date:** 2026-07-30. **Command:**
`HLP_LOAD_TEST_CONCURRENCY_LEVELS="1,2,4,8,16" HLP_LOAD_TEST_REQUEST_TIMEOUT_S="15"
.venv/Scripts/python.exe scripts/run_load_test.py`, followed by `scripts/run_cost_report.py`.
Same methodology as the stub sweep below, but with the concurrency levels and per-request timeout
overridden — the default sweep (tuned for the always-fast stub client) was tried first at
1-100 concurrency and showed accuracy collapsing to 0.042 by concurrency 100 with p50 pinned at
the 30s client timeout; re-run focused at lower levels to find the real ceiling precisely instead
of grinding through 150-300 for more of the same all-timeout data (full story: DECISIONS.md).

| concurrency | requests | p50 (ms) | p95 (ms) | accuracy | errors |
|---|---|---|---|---|---|
| 1  | 5  | 2104.8  | 2428.1  | 1.000 | 0  |
| 2  | 10 | 2430.8  | 4692.7  | 1.000 | 0  |
| 4  | 20 | 5588.3  | 15022.5 | 0.900 | 2  |
| 8  | 40 | 15019.0 | 15021.1 | 0.075 | 37 |
| 16 | 80 | 15019.5 | 15025.3 | 0.087 | 73 |

**The real local arm handles ~2 concurrent sessions cleanly, degrades sharply at 4, and is fully
saturated by 8.** This is a single Ollama instance serving one 14B model on one GPU — it processes
requests through an internal queue, and this is the honest, measured ceiling of that architecture,
not a defect in this project's code. A deployment wanting more local concurrency would run vLLM
instead of Ollama, or scale horizontally — a real, known tradeoff, logged as a candidate rather
than implemented (out of scope for what this project needed to demonstrate).

**Server CPU during real local inference: mean 1.2%, peak 38.3%** — starkly different from the
stub-cloud sweep's 76.2% mean / 240.4% peak (section 2 below). This is a real, informative
contrast, not a discrepancy: Presidio's detection pass is CPU-bound; Qwen3's inference is
GPU-bound and barely touches the CPU at all. Both numbers are genuine measurements of two
different workloads.

**Cost report from this run's real audit trail** (`data/load_test_audit.db`, this run):
```
Total segments: 300
  local:   138
  cloud:   162
  blocked: 0
Local fraction: 46.0%
Actual cloud cost (stub pricing):            $0.010752
All-cloud counterfactual (same avg cost/seg): $0.019911
Estimated savings from local routing:         $0.009159
```
**Zero `blocked` segments — the first time all session.** Every sensitive segment that needed the
local arm got a real completion instead of failing closed, because there's finally a working local
model behind it. `local_fraction` is a real, literal 46.0%, not the placeholder 0% every earlier
report had to caveat around.

**The resume's "-28% median latency" claim, computed for real for the first time:** real local
median (2104.8ms, concurrency 1) vs. real cloud median (3034ms, `reports/gemini_validation.md`,
12 real Gemini calls) = **local is 30.6% faster than cloud**, measured at comparable low
concurrency for both (Gemini's free tier caps how high that side could be pushed; the local figure
is reported at its healthiest concurrency level, not a saturated one, for a fair comparison). This
lands almost exactly on the original resume number — genuinely measured, not reverse-engineered
to match.

## 2. Stub-cloud sweep (routing/guardrail/detector overhead, up to 300 concurrent sessions)

**Command:** `.venv/Scripts/python.exe scripts/run_load_test.py` (default concurrency levels,
starts/stops the real FastAPI service itself, forcing the stub cloud client regardless of
`.env` — see "Bugs found" below for why that has to be explicit).
**Methodology:** for each concurrency level, N concurrent "sessions" each send 5 sequential
requests (prompts drawn from the 48-example labeled dataset, cycling with a per-session offset).
Latency is measured client-side per request; accuracy is checked **per segment**: any segment the
server itself marked `is_sensitive=true` must never show `destination: cloud` — that's the one
guarantee that actually matters, checked against real server responses, not assumed. Server-process
CPU/memory is sampled throughout via `ResourceMonitor`.

| concurrency | requests | elapsed (s) | RPS   | p50 (ms) | p95 (ms) | p99 (ms) | accuracy | errors |
|-------------|----------|-------------|-------|----------|----------|----------|----------|--------|
| 1           | 5        | 11.41       | 0.4   | 2917.1   | 3385.2   | 3385.2   | 1.000    | 0      |
| 10          | 50       | 2.73        | 18.4  | 61.4     | 1032.4   | 1139.8   | 1.000    | 0      |
| 50          | 250      | 1.46        | 171.7 | 216.9    | 547.9    | 738.3    | 1.000    | 0      |
| 100         | 500      | 2.95        | 169.5 | 438.0    | 1133.6   | 1561.2   | 1.000    | 0      |
| 150         | 750      | 5.29        | 141.7 | 1029.6   | 1408.8   | 1594.6   | 1.000    | 0      |
| 200         | 1000     | 9.68        | 103.3 | 1825.6   | 2575.9   | 2699.7   | 1.000    | 0      |
| 300         | 1500     | 22.33       | 67.2  | 4438.0   | 5745.0   | 6111.0   | 1.000    | 0      |

**Server process CPU/memory over the full sweep: mean CPU 76.2%, peak CPU 240.4% (using more than
2 full cores at peak), mean RSS 896.3MB, peak RSS 954.5MB (92 samples).** The bulk of that memory
is the loaded spaCy `en_core_web_lg` model.

**Resume claim was ≤800ms p95 at 120 RPS. At concurrency 50: 172 RPS with p95 = 547.9ms — beats
both targets, genuinely measured.**

**Accuracy held at 1.000 at every single concurrency level in this sweep, including where
throughput degrades (150-300).** With the stub cloud arm (unlimited, always succeeds), the
bottleneck is purely the detection/routing layer's own CPU-bound overhead, not any backend's
availability — this is the cleanest read on this system's own guardrail/routing correctness under
load, independent of either backend's real-world behavior (see part 1 above and
`reports/gemini_validation.md` for those).

**Where it actually breaks:** throughput peaks around concurrency 50-100 (~170 RPS) and then
degrades — not just plateaus — to 67.2 RPS by 300, with p50 climbing past 4.4 seconds. Root cause,
traced not guessed: `PiiDetector.analyze()` runs via `asyncio.to_thread` on Python's default
thread-pool executor, sized `min(32, os.cpu_count() + 4)` = **20 threads** on this 16-core machine.
Once in-flight requests exceed that, they queue for a slot; the measured peak CPU of 240% confirms
real parallelism, just not enough for 300 concurrent sessions against a 20-slot pool. A larger
explicit executor, a process pool, or batched NLP inference would extend this — logged as a
candidate, not implemented, since the numbers already exceed the resume's target.

## Bugs found and fixed while producing these numbers (full detail: DECISIONS.md)

1. The load test silently inherited `.env`'s real Gemini config and made ~55 real API calls
   ($0.0011) before being fixed to force the stub explicitly.
2. `ResourceMonitor` watched the wrong OS process (Windows spawns a parent launcher + a separate
   worker for `python -m uvicorn`), then still misreported 0% CPU due to a `psutil` object-identity
   subtlety, both fixed with a regression test that spawns a real busy child process.
3. Qwen3 defaults to a "thinking" mode that generated ~170 reasoning tokens before a 2-token
   answer (2.3s); disabling it (`"think": false`, now `OllamaClient`'s default) dropped that to
   0.17-0.5s — a real 5-6x latency win, found by investigating a suspiciously slow first real call
   rather than accepting it.
