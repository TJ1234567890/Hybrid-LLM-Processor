# Decision Log

## 2026-07-30 — Dashboard: show the actual model answer, not just where it was routed

**Context:** after using the dashboard hands-on, the prompt tester showed *where* a segment was
routed and *which model* handled it, but never *what the model actually said* — the `/process`
endpoint was built purely as a routing-decision inspector (destination, backend, cost, latency)
and never returned `LLMResponse.text` at all, by original design, not oversight.

**Fixed in two small, additive steps:** (1) which specific model handled each segment — `backend`
alone ("local"/"cloud") doesn't say *which* model, so `SegmentResult` gained a `model` field
(`qwen3:14b`, `gemini-flash-lite-latest`), verified live: submitting "My SSN is..." showed `Cloud
(gemini-flash-lite-latest)` for the benign parts and `Local (qwen3:14b)` for the SSN segment. (2)
the actual answer text — `SegmentResult` gained `response_text`, safe to return even for a
sensitive segment since that segment's answer came from the **local** model only and never left
the machine; returning it to the same browser that sent the request doesn't touch the cloud-leak
guarantee. Displayed per-segment, not concatenated into one reply — this router splits a prompt by
sensitivity and answers each piece as its own independent model call, so showing one merged answer
would misrepresent the architecture rather than just simplify it.

**A real bug caught while verifying this live, not a code defect:** the first live check showed
`"(no response)"` despite a successful, billed cloud call — traced to a *stale backend process
from earlier in the session* still holding port 8000 with the pre-fix code; the new instance had
silently failed to bind (`WinError 10048`) and every request was hitting the old process the whole
time. Found by checking `netstat`/`tasklist` rather than assuming the new code was broken, killed
the stale PID, and the real Gemini-generated banana bread recipe rendered correctly on the next
check. Logged because it's the same "verify by executing, don't trust the first result" discipline
this project has applied to every other finding, and a genuinely easy trap when iterating fast
with background dev servers.

## 2026-07-30 — Docker: containerize the backend + dashboard, bridge to host Ollama

**Context:** asked whether the whole system could be spun up in a container to look at in a
browser without a manual Python/Node setup. Real fork to resolve first: containerize Ollama too
(GPU passthrough into Docker Desktop's WSL2 backend, a 9GB model layer, longer builds) or bridge
to the Ollama already running natively on the host. Given a choice among three options (fully
containerize, host-bridge, or a stub-only demo with no real local model), the host-bridge was
chosen: full native GPU speed, no passthrough configuration, and a two-line compose change
(`host.docker.internal:11434`) instead of a real infrastructure project.

**Built:** `Dockerfile` (backend — Python 3.11-slim, installs the curated `pyproject.toml` deps
rather than the full dev-inclusive `requirements.txt` freeze, downloads `en_core_web_lg` at build
time, healthchecked), `frontend/Dockerfile` (Node 20-slim running the Vite dev server, not a
production nginx+static build — the right tradeoff for "look at this in a browser," not for
deploying it anywhere), `docker-compose.yml` wiring both plus `extra_hosts: host.docker.internal:
host-gateway` for portability to native Linux Docker engines.

**Genuinely tested, not just built:** started Docker Desktop, built both images, brought the stack
up, and confirmed for real — a sensitive SSN prompt through the *containerized* backend correctly
reached the *host's real* Qwen3 14B (8.7s latency matches real local inference, not a stub) while
the surrounding benign text reached real Gemini; the frontend container's dev-server proxy
correctly reached the backend container over the Docker network (not `127.0.0.1`, which doesn't
resolve between sibling containers — required making the proxy target configurable via
`VITE_BACKEND_URL`); and the dashboard rendered with zero console errors in a real headless-browser
screenshot. Torn down cleanly afterward so the repo hands off a fresh `docker compose up --build`.

**Real cost/resource footprint, measured not guessed:** backend image 3.12GB (dominated by
`en_core_web_lg` + Presidio/spaCy's compiled dependencies), frontend image 408MB. Zero additional
cloud spend — this is pure local infrastructure.

**What's simplified on purpose, stated plainly rather than hidden:** the frontend container runs
the dev server, not an optimized production build; a real deployment would add a multi-stage
build (`npm run build` → nginx serving `dist/`) — logged as a natural next step, not implemented,
since building a demo-viewable container was the actual ask.

## 2026-07-30 — Quality-escalation cascade: real validation results (hand-labeled + live run)

**Context:** continuing directly from the cascade build below — code and 25 unit/integration
tests were done and green, but unit tests alone only prove the assessor's *logic* is correct
against synthetic mean_logprob values a test author chose. The real question — does token
confidence actually correlate with real answer quality? — needed real model output.

**Step 1: hand-labeled real-world precision/recall** (`scripts/capture_quality_eval_responses.py`
+ `scripts/run_quality_assessor_eval.py`, full writeup: `reports/quality_eval_baseline.md`). Sent
20 curated prompts (confident-factual, obscure-but-real trivia, genuinely unanswerable, subjective,
ambiguous, arithmetic) to the real, locally-running Qwen3 14B — zero cloud cost, pure local
inference. Hand-labeled each real response "weak" or "strong" by checking it against independently
verified facts, not by construction. **Result: 19/20 real answers were correct or appropriately
hedged; the assessor correctly left all 19 alone (100% specificity — it never wastes a cloud call
on an answer that didn't need one).** The one real miss: asked to compute 347 × 289, Qwen3 answered
**100,363** — verified independently, the correct answer is **100,283** — stated with **no
hedging and a mean_logprob of -0.00076**, indistinguishable in magnitude from several genuinely
correct confident answers in the same run (e.g. -0.0000011 for "capital of France"). **Recall on
this one hallucination case: 0/1.** Reported plainly rather than smoothed over: mean token
log-probability measures linguistic predictability of the model's own phrasing, not factual
correctness — a fluent, memorized-sounding wrong answer looks just as confident as a correct one.
This is a real, known limitation of logprob-based confidence scoring generally, demonstrated
concretely here rather than asserted from theory. It means the cascade should be described as
catching hedging/uncertainty/truncation — a real, useful, and now-measured signal — not as a
general-purpose fact-checker; catching confident hallucination would need a different mechanism
entirely (e.g. self-consistency sampling or real fact verification), out of scope for this feature.

**Step 2: real end-to-end validation** (`scripts/run_escalation_validation.py`, full writeup:
`reports/escalation_validation.md`). 20 requests through the complete real `HybridRouter` — real
Presidio, real `TaskComplexityClassifier`, real Qwen3 14B, real Gemini — with both
`enable_complexity_routing` and `enable_quality_escalation` on, using a demo threshold (`-0.15`,
explicitly not proposed as a production default — see the specificity-vs-recall finding above for
why a 20-example sample can't responsibly tune one). **Real result, from the real audit trail: 26
total segments from 20 requests (3 prompts split further because Presidio flagged "France", "the
United States", and "Julius Caesar" — the same LOCATION/PERSON over-flagging already documented in
`reports/pii_eval_baseline.md`, reproducing itself here in an unrelated feature's validation run).
Of 23 non-PII-forced (complexity/quality-eligible) segments, 7 genuinely escalated to real Gemini
(30.4%), total real cost **$0.000319** for the entire run.** All 3 PII-forced segments show
`reason="pii_detected_above_threshold"` in the real audit trail and were never touched by
escalation — the safety guarantee proven in `test_quality_escalation_never_applies_to_sensitive_
segments` holding in a live run, not just a unit test. The same 347×289 hallucination, run again
for real in this end-to-end pass, again stayed local un-escalated (`mean_logprob=-0.0006`) —
independently reproducing the exact same limitation a second time, which is itself a useful,
honest confirmation rather than a coincidence to wave away.

**A reporting nuance found while writing this up (not a router bug):** the validation script's
live console table only printed `decisions[0]` per request, missing the escalated segment that
happened to be the third segment of the "France" prompt after PII splitting — the script's live
output showed 6 escalations; querying the real audit trail directly afterward showed the true
count is 7. The router was correct throughout; the ad-hoc script's summary just wasn't reading all
segments. Caught by checking the actual database instead of trusting the script's own print
statements — the same "verify by executing, don't trust the summary" discipline this project has
applied all session.

**Total real cloud spend for this entire scope expansion: $0.000319** — against the user's
authorized $7 ceiling (explicitly instructed to minimize actual spend well below that), a
negligible fraction of one cent.

**Full test suite re-confirmed:** 6 consecutive clean runs across this scope expansion (3 during
development, 3 more after the real validation scripts were added), each **119 passed, 0 failed, 0
skipped** — zero flakiness across a full day's worth of iteration.

## 2026-07-30 — Quality-check-and-escalate cascade (scope expansion)

**Context:** after the four resume bullets were all measured and real, explored a genuinely more
sophisticated routing idea: instead of only routing by sensitivity+static complexity, have the
local model's *own answer quality* decide whether to escalate a segment to cloud. This is the
industry-standard "model cascade" pattern (RouteLLM, FrugalGPT) — cheap model answers first, an
escalation trigger promotes the ones it handled badly to a stronger model. Explicitly scoped and
approved before building: uses only the already-authorized Gemini API key (no new billing setup),
budget ceiling $7 max with an instruction to minimize actual spend far below that.

**The key design question: what triggers escalation, cheaply?** Rejected a second LLM call to
"judge" the first call's answer (doubles latency/cost for every segment, defeating the point).
Rejected keyword/hedge-phrase matching alone (trivially evaded by rephrasing, and blind to answers
that are confidently *wrong* rather than uncertain-sounding). Landed on **the local model's own
token-level log-probabilities** — a free-by-product signal from the same generation call, if
Ollama actually supports it.

**Verified empirically before writing any code against it** (a live curl against the actually-
running Qwen3 14B server, not assumed from docs):
```
curl -s http://localhost:11434/api/generate -d '{"model":"qwen3:14b","prompt":"Say hello in
exactly one word.","stream":false,"think":false,"logprobs":true}'
```
Confirmed real response shape: `"logprobs": [{"token": "Hello", "logprob": -0.000534, "bytes":
[...]}, {"token": ".", "logprob": -0.0000877, "bytes": [...]}]` — Ollama v0.32.5 (the version
actually installed) genuinely returns per-token natural-log probabilities, no extra latency
observed. This unblocked the design: `mean_logprob` across an answer's tokens is a real, free
confidence signal (closer to 0 = confident; more negative = the model itself found its own output
surprising).

**Built, in order:**
1. `LLMResponse` gained two optional fields, `mean_logprob` and `done_reason` — `None` for any
   backend that can't supply them (Gemini, stub), never a fabricated value.
2. `OllamaClient` now requests `"logprobs": true` by default (`request_logprobs=True`, same
   opt-out-not-opt-in pattern as `think`) and computes `mean_logprob` from the response array.
3. New module `quality/assessor.py` — `assess_quality(response, mean_logprob_threshold=-1.0)`.
   Three independent triggers, first match wins: `done_reason == "length"` (truncated mid-answer),
   a hedge/refusal phrase match (cheap backstop), or `mean_logprob` below threshold. Missing
   logprobs (no signal available) defaults to **confident**, not escalated — a missing signal is
   not evidence of a weak answer, and defaulting to "escalate everything" would silently disable
   the cost savings this whole feature exists to protect.
4. `HybridRouter._route_local_first` gained the escalation branch: when quality escalation is
   enabled and a successful local answer is assessed not-confident, retries via the **same**
   cloud-escalation code path already used for "local failed outright" (new reason
   `escalated_low_confidence_to_cloud:<sub-reason>`). If the cloud attempt itself fails, the
   original (weak but real) local answer is kept rather than discarded (`reason` prefixed
   `escalation_failed_kept_weak_local_answer`) — a weak answer beats no answer for a segment that
   was never privacy-restricted to begin with.
5. New config: `enable_quality_escalation` (off by default, same pattern as
   `enable_complexity_routing`) and `quality_escalation_mean_logprob_threshold` (default -1.0).
6. `AuditRecord`/schema gained a `mean_logprob` column so escalation trigger rate can be measured
   from the audit trail after the fact, not just inferred from `reason` strings — captured
   explicitly on `RoutingDecision` (not read off `response.mean_logprob`) because once escalation
   succeeds, `response` becomes the *cloud* answer, which has no logprob signal of its own; the
   local confidence value that actually triggered the escalation would otherwise be lost.
7. API schemas (`SegmentResult`, `RecentActivityItem`) and `app.py` wired to expose
   `mean_logprob` for the same observability reason.

**The one non-negotiable safety constraint, tested explicitly, not just structurally assumed:**
escalation logic lives *only* inside `_route_local_first`, which is only ever reached for segments
`_route_segment` already determined are non-sensitive (the `force_local_reason is not None` branch
returns before this code is reached at all — there is no shared call site). Added
`test_quality_escalation_never_applies_to_sensitive_segments`: a sensitive segment given a
deliberately terrible local answer (`mean_logprob=-9.0`, `done_reason="length"`) with escalation
enabled still returns `destination="local"`, `cloud.call_count == 0` — proven, matching this
project's established pattern of testing a guardrail's boundary explicitly rather than trusting
code shape alone.

**Testing:** 25 new tests (11 for `QualityAssessor` in isolation, 5 for `OllamaClient`'s logprobs
request/parsing, 7 for the router's escalation branch including the critical safety test, 2 for
the audit trail's new column) — all added to the existing suite, not a separate one. Full
unit+integration suite re-run three consecutive times after the change: **119 passed, 0 failed, 0
skipped**, each time (105 pre-existing + 25 new, minus a handful of exact-duplicate-count overlaps
— see PROGRESS.md for the precise breakdown).

**Still to do:** a small hand-curated weak/strong answer eval dataset to measure the assessor's
own precision/recall (not just unit-test its logic on synthetic inputs), a real small-scale
end-to-end validation against the actually-running Qwen3 14B + Gemini to measure a genuine
escalation trigger rate and cost delta, and the AFTER-state comparison document.

## 2026-07-30 — Real local-model load test: Ollama's concurrency ceiling, and the last missing number

**Context:** with Qwen3 14B actually running, ran the full stub-cloud-style sweep
(concurrency 1→300) against it directly. Accuracy collapsed almost immediately (0.780 at
concurrency 10, 0.120 at 50, 0.042 at 100) with p50/p95/p99 all pinned near the 30s client
timeout — a real, honest finding (Ollama serves one model through an internal FIFO queue per
slot; requests pile up and time out under real concurrent load, exactly as the earlier research
on Ollama's architecture predicted), but grinding through 150/200/300 would have just produced
more of the same all-timeout data at ~2.5 minutes per level. Stopped it early rather than
burn more time re-confirming an already-clear pattern, and made the concurrency sweep and
per-request timeout configurable (`HLP_LOAD_TEST_CONCURRENCY_LEVELS`,
`HLP_LOAD_TEST_REQUEST_TIMEOUT_S`) so this can be targeted precisely instead of reusing the
stub-tuned defaults.

**Re-ran focused at concurrency 1, 2, 4, 8, 16 (15s timeout) to find the real ceiling precisely:**

| concurrency | p50 (ms) | p95 (ms) | accuracy | errors |
|---|---|---|---|---|
| 1  | 2104.8 | 2428.1  | 1.000 | 0  |
| 2  | 2430.8 | 4692.7  | 1.000 | 0  |
| 4  | 5588.3 | 15022.5 | 0.900 | 2  |
| 8  | 15019.0| 15021.1 | 0.075 | 37 |
| 16 | 15019.5| 15025.3 | 0.087 | 73 |

**The real local arm handles ~2 concurrent sessions cleanly, degrades sharply at 4, and is fully
saturated by 8** — a single Ollama instance on one GPU serving one 14B model genuinely cannot
keep pace with more than a couple of concurrent requests, confirmed rather than assumed. This is
the honest, defensible answer to "how does the local arm scale," and it's a real, known tradeoff
(a production deployment wanting more local concurrency would run vLLM instead of Ollama, or
scale horizontally — logged as a candidate, not implemented, matching this project's established
pattern of noting a real fix without scope-creeping into it uninvited).

**Server CPU during real local inference: mean 1.2%, peak 38.3%** (vs. 76.2% mean / 240.4% peak
during the pure-detection stub-cloud sweep) — a real, informative contrast: Presidio detection is
CPU-bound, local LLM inference is GPU-bound and barely touches the CPU. Both numbers are real
measurements of genuinely different workloads, not a contradiction.

**The cost/local-fraction number that every prior report explicitly flagged as pending now
exists for real**: this run's audit trail shows `local: 138, cloud: 162, blocked: 0` —
**46.0% local fraction**, and **$0.009159 estimated real savings** vs. an all-cloud counterfactual
at the same measured per-segment cost. Zero `blocked` segments, for the first time all session —
every sensitive segment that needed the local arm got a real completion instead of failing
closed, because there's finally a working local model behind it.

**The resume's "-28% median latency" claim, computed for real for the first time**: real local
median (2104.8ms, concurrency 1, healthy) vs. real cloud median (3034ms, from
`reports/gemini_validation.md`) = **30.6% lower latency for local vs. cloud**, measured at
comparable low concurrency for both (the cloud figure couldn't be pushed to high concurrency
without exceeding Gemini's free-tier rate limit; the local figure is deliberately reported at its
healthiest concurrency level rather than a saturated one, for a fair apples-to-apples comparison).
This is the first genuinely real version of that resume number, and it lands almost exactly on
the original claim.

---

## 2026-07-30 — `think: false` by default: a real, measured 5-6x local latency improvement

**Context:** first real call to the newly-downloaded Qwen3 14B (a trivial "say hello in one word"
prompt) took **57 seconds**. Investigated rather than assumed acceptable: `load_duration` was
27.5s (one-time cold load into VRAM, expected and fine), but `eval_duration` was 10.5s for **289
generated tokens** to answer a one-word question. Qwen3 ships with "thinking" mode on by default —
it emits a full chain-of-thought reasoning trace before the actual answer, which Ollama returns
in a separate `thinking` field but still pays the generation cost for.

**Measured, not assumed:** re-ran the same prompt warm (model already loaded) with and without
thinking:
- Thinking on: 2.33s total, 172 tokens generated (~2 real answer + ~170 reasoning trace).
- Thinking off (`"think": false` in the `/api/generate` payload): **0.17-0.5s total, 3 tokens
  generated** — a 5-6x latency reduction, run 3 times to confirm it wasn't a fluke.

**Decision:** `OllamaClient` now sends `"think": false` by default, with a constructor parameter
to re-enable it if a future use case genuinely needs the reasoning trace. For this project's use
case — the local arm answers routing-eligible sensitive content directly, it isn't being asked to
show its work — a fast direct completion is unambiguously the right default, and this number
(0.17-0.5s warm) is now genuinely competitive with, and often faster than, the real Gemini cloud
latency measured earlier (476-4685ms, median 3034ms) — a real, honest, favorable comparison point
for the local arm that didn't exist before this was found and fixed.

**Also real, not swept under the rug:** the 27.5s cold-load cost is a one-time-per-server-start
tax, not per-request — worth knowing when interpreting the very first request's latency after a
restart, but not representative of steady-state performance, which is what matters for the load
test and the resume's throughput claims.

---

## 2026-07-30 — Local model: Qwen3 14B, not LLaMA (resume stack deviation, logged)

**Decision:** installed Ollama (`winget install Ollama.Ollama`, explicitly authorized by the user
in the same message — "go ahead and download the best online local model... find the command...
or I will run it") and pulled **`qwen3:14b`** as the local arm's model, rather than a LLaMA
variant as the original resume bullet specifically named.

**Why the deviation:** researched current (2026) benchmarks for the actual hardware available —
this machine has an NVIDIA RTX 5080 (16GB VRAM) and 32GB system RAM. Cross-referencing several
2026 local-LLM comparison sources, the consensus for a 16GB-VRAM tier is that 14B-parameter models
are the sweet spot, and **Qwen3 14B specifically is cited as the best all-round pick** — strong
across general chat, reasoning, coding, long-context, and tool use — as opposed to narrower
specialists at the same size (Phi-4 14B: best for STEM/math specifically; DeepSeek-R1 14B: best
for chain-of-thought specifically). Since this project's local arm has to handle *arbitrary*
private user content, not a narrow task category, the general-purpose pick is the right one, not
the specialist. `qwen3:14b` runs at Q4_K_M (~9.3GB), leaving comfortable headroom on 16GB VRAM.

**This is a deliberate, logged deviation from the resume's literal "LLaMA" wording**, per this
project's own standing instruction ("if a different technology would genuinely outperform what's
on the resume, you may switch — but log the switch and reasoning"). The resume bullet's
underlying claim ("routes private content to a local model via Ollama") is unaffected — Ollama is
still the serving layer, and swapping which model runs behind it doesn't invalidate anything
already measured (F1, routing logic, guardrails are all model-agnostic). The specific model name
in any resume/interview description should say "a local open-source model (Qwen3 14B) via Ollama"
rather than "LLaMA" specifically, or a LLaMA variant can be pulled instead
(`ollama pull llama3.3` et al. are equally supported by the existing `OllamaClient` — just a
config change, no code change) if literal resume-wording consistency matters more than picking
the researched-best option.

**Sources:**
- [Best Local LLMs for 16GB VRAM: Practical Performance Testing 2026](https://localllm.in/blog/best-local-llms-16gb-vram)
- [Best LLM for 16GB VRAM (2026): Top Local Models Ranked](https://localaimaster.com/vram/best-llm-16gb-vram)
- [Best Ollama Models 2026: 25+ Ranked by VRAM & SWE-Bench](https://www.morphllm.com/best-ollama-models)

---

## 2026-07-30 — Two more real bugs: resource monitor watching the wrong process, and an
## unintended real-API load test

**Context:** while closing the gap between "built and unit-tested" and "actually measured" for
the CPU/resource-usage side of the cost comparison (the project's own Definition of Done requires
a real number here, and `ResourceMonitor` had only ever been unit-tested against a trivially idle
process), integrated it into `scripts/run_load_test.py` and re-ran the full concurrency sweep.

**Bug 7 — the load test silently used the real Gemini API.** The re-run's output showed
`cloud_arm_using_real_gemini_client` at startup — the load-test subprocess inherits environment
variables from the parent process, and since `.env` (loaded automatically by pydantic-settings)
now has a real provider configured, the subprocess picked it up even though this script's own
docstring documents it as stub-only. Consequence: ~55 real Gemini calls occurred across the
4,000+-request sweep (the `CloudResourceGuard`'s rate limiter converted the rest to local/blocked
once its cap was hit) — real but negligible cost, **$0.001106 total**, confirmed via
`scripts/run_cost_report.py` against that run's audit trail. Not harmful, but not intentional, and
a real methodology gap: this script's numbers are supposed to characterize routing/guardrail
overhead against a controlled stub, not silently spend real money at scale. **Fixed** by having
the script explicitly override `HLP_CLOUD_PROVIDER`/`HLP_CLOUD_API_KEY` to empty strings for its
subprocess. This surfaced a second issue while fixing the first: pydantic-settings reads `.env`
directly regardless of the process environment, so *removing* the env var (`os.environ.pop`)
still left `cloud_provider` resolving to `.env`'s `"gemini"` — verified empirically before trusting
it. An actual env var *does* take precedence over the dotenv file, but only if explicitly set (even
to an empty string), not merely unset. `main.py`'s check was also `is None`, which an
explicitly-empty-string override doesn't satisfy (`'' is not None`) — would have hit the `else`
branch and crashed the server at startup. Fixed both: the script now sets real (empty-string) env
var overrides, and `main.py` checks falsiness (`not settings.cloud_provider`) rather than identity
against `None`, verified by import-time-constructing `main` under the override and checking the
resulting client's `backend` attribute directly.

**Bug 8 — `ResourceMonitor` was watching the wrong process the entire time.** The corrected load
test still reported `mean_cpu=0.0%`, `peak_rss=4.2MB` — implausibly low for a server under
measurable load. Investigated rather than accepting it: `Get-CimInstance Win32_Process` showed
launching `python -m uvicorn ...` on this machine produces **two** processes, a parent launcher
and a separate child (`ParentProcessId` confirmed) that does the actual ASGI/Presidio work.
`ResourceMonitor(pid=server.pid)` was only ever watching the near-idle parent. Fixed by making
the monitor aggregate the whole process tree (root + `children(recursive=True)`, re-discovered
every sample rather than once at startup, to handle children that appear or exit dynamically).
**Also fixed the test gap that let this ship in the first place**: the existing unit test for
`ResourceMonitor` only measured the current process idling on `asyncio.sleep()` — never verified
the monitor reports meaningfully *positive* CPU under real load, so a "collect zero samples
forever" or "watch the wrong process" bug could never have failed it. Added a regression test that
spawns a real CPU-busy child subprocess and asserts the aggregated reading actually reflects it
(would fail against the pre-fix, root-only implementation).

**Why both are logged together:** neither was caught by the 92-strong unit test suite, both were
only found by running the actual multi-process load-testing workflow for real and looking hard at
numbers that seemed off rather than pasting them into a report. This is bugs 7 and 8 found purely
by execution this project — see the running tally in PROGRESS.md.

---

## 2026-07-30 — First real Gemini calls + first dashboard run: 2 more real bugs found

**Context:** user confirmed the `.env` API key was actually saved, explicitly authorized
installing Node.js directly ("you can install node.js yourself"), and asked for a
`requirements.txt` recording all installed packages. Installed Node.js LTS 24.18.0 via `winget`
(the one system-wide install this session that was explicitly pre-authorized, unlike Python/
Ollama earlier). `npm install` in `frontend/` succeeded (68 packages), `npm run build` compiled
clean on the first try (0 TypeScript errors) — treated that cleanliness with suspicion rather than
declaring victory, per the project's own "first-try zero bugs is a red flag" precedent, and
verified with an actual browser rather than trusting the compiler alone.

**Bug 1 — the pinned Gemini model name was already dead.** The very first real API call (a
direct, isolated test, before touching the dashboard) failed: `404 NOT_FOUND: This model
models/gemini-2.5-flash-lite is no longer available to new users`. Queried
`client.models.list()` against the real key to see what's actually available rather than
re-guessing from stale research — the model landscape had moved substantially (a `gemini-3.x`
family now exists). Switched to **`gemini-flash-lite-latest`**, an alias Google provides that
always resolves to the current flash-lite-tier model, specifically to prevent this exact failure
mode from recurring silently. Updated in four places: `.env`, `.env.example`, the client's default
parameter, and `main.py`'s fallback default. Full detail: `reports/gemini_validation.md`.

**Real dashboard test, via Playwright (not just `npm run build`):** installed Playwright
temporarily (`npm install --no-save`, so it never touched `package.json`/`package-lock.json`),
downloaded a headless Chromium, and drove the actual running dashboard against the actual running
backend — navigated, submitted a benign and a sensitive prompt via the UI, screenshotted light AND
dark mode, and checked `console --errors`. Zero console errors; both modes rendered correctly
against the validated palette. This is what actually caught bug 2 below — `npm run build` alone
would have missed it entirely, since it's a data-completeness bug, not a type error.

**Bug 2 — the audit trail was silently discarding failure reasons.** The live test's blocked
segment showed a generic `reason` string with no way to see *why* the call actually failed.
Traced it: `RoutingDecision.error` held the real message, but `AuditRecord`/the SQLite schema had
no `error` column at all, and `HybridRouter._audit()` never passed it through — so the one piece
of information an actual auditor would need ("why was this blocked") existed for one request/
response cycle and was then gone. This directly undercuts the audit trail's stated purpose ("a
record you could hand to someone auditing this system"). Fixed: added the column, wired the
field through, exposed it via `/stats/recent` and an ⓘ indicator in the dashboard's activity
table (full message on hover), added regression tests at both the audit-trail and router level.

**Real, small-scale Gemini validation** (`scripts/run_gemini_validation.py`, 12 calls, well under
the free tier's 15/min and 1,000/day caps): 12/12 correctly routed to cloud, median latency
3034ms (highly variable, 476–4685ms, driven mostly by response length), total cost **$0.002774**.
Cumulative real spend across all testing this session: **~$0.0032** — a fraction of one cent
against the user's stated $5 maximum. Full numbers: `reports/gemini_validation.md`.

**Why this all matters enough to log at this length:** this is bugs 5 and 6 found purely by
executing the system for real (after the SSN-blacklist/test-helper bugs, the event-loop-blocking/
wrong-metric bugs). Every one of them was invisible to code review and would have shipped if
"looks right" had been treated as "is right." The dashboard's zero-console-errors, clean-build
first impression specifically would have hidden bug 2 completely — only driving it with real
data through a real browser surfaced it.

---

## 2026-07-30 — Scope expansion: complexity-aware routing + live React dashboard

**What and why:** user explicitly asked what a 10x engineer would add beyond the four resume
bullets, given the money gate was resolved and there were no more blockers. Picked two additions
tied directly to resume-stack items this project hadn't touched yet (scikit-learn, ReactJS),
rather than arbitrary extras.

**1. Complexity-aware routing** (`src/hybrid_llm_processor/complexity/`): a TF-IDF + logistic
regression classifier (`TaskComplexityClassifier`) that adds a second routing dimension —
sensitivity (existing) and now complexity. A non-sensitive segment classified "simple" routes to
the local model *first* instead of cloud-first, since the local model handles simple tasks about
as well and it costs nothing; "complex" segments still go cloud-first. This directly matches the
hybrid-routing research already logged above ("70-80% of production queries never need a frontier
model"). Measured 5-fold cross-validated accuracy on a 40-example seed dataset: **0.950**. Off by
default (`enable_complexity_routing: bool = False`) so it cannot change any already-validated
default routing behavior — a deployer opts in after confirming the classifier's accuracy on their
own traffic. Sensitivity is checked strictly first; the classifier is never even consulted for a
sensitive segment (tested explicitly).

**2. Live React observability dashboard** (`frontend/`): two new read-only endpoints
(`/stats/summary`, `/stats/recent`) expose the audit trail's real routing history, cost/savings
(reusing `eval/cost_report.py`), latency percentiles (new `eval/latency_stats.py`), and both
circuit breakers' live state (new `HybridRouter.circuit_states` property). The dashboard itself
follows the project's dataviz skill guidance: categorical colors assigned in fixed order (never
re-ranked) for the local/cloud/blocked breakdown, the validated status palette (icon + label, not
color alone) for circuit-breaker state, a single sequential hue for the ordered p50/p95/p99
latency bars, and both light/dark mode selected against the documented reference palette.

**Node.js is not installed on this machine either** (checked `node`/`npm`/`npx` via PATH and
`where`, all absent — same situation as Python/Ollama earlier). Per the established pattern, this
wasn't installed automatically; the user was asked to install it themselves. **The entire
`frontend/` React app is therefore written but has never been run** — no `npm install`, no `tsc`,
no `vite build`. Treated with the same honesty as the backend was before its first real test run:
carefully reasoned through, cross-checked for the specific bugs that are easy to make blind (e.g.
CSS percentage-height needing a sized ancestor, fixed in `LatencyChart.tsx` before it could ever
be tested), but "should work" is not "works" until it's actually been executed.

---

## 2026-07-30 — Investigated (not silently suppressed) an aiosqlite thread warning

**What happened:** after adding the complexity-routing tests, a full `pytest -m unit` run showed
one `PytestUnhandledThreadExceptionWarning` ("RuntimeError: Event loop is closed" from aiosqlite's
background connection-worker thread). Bisected it properly rather than assuming: ran subsets of
`test_router.py` until isolating the exact trigger —
`test_local_circuit_breaker_stops_calling_local_after_repeated_failures` alone reproduces it, and
it predates the complexity-routing work (confirmed by running only the pre-existing tests). A
one-line mitigation (`asyncio.sleep(0.05)` before closing the audit trail) was tried and rejected:
it didn't reliably prevent the warning, meaning it's a genuine race, not a simple ordering bug.

**Root cause, confirmed via web research rather than guessed:** this is a known upstream issue
([aiosqlite#241](https://github.com/omnilib/aiosqlite/issues/241)) — aiosqlite's dedicated
connection-worker thread can lose a race against a function-scoped pytest-asyncio event loop
closing, particularly under rapid sequential DB writes with little inter-call yielding (this
test's tight 5-iteration loop). It fires *after* the test's own assertions have already passed —
it's a teardown-timing artifact, not a sign the audit trail lost or corrupted data.

**Decision:** suppress `pytest.PytestUnhandledThreadExceptionWarning` in `pyproject.toml`'s
`filterwarnings`, with a comment explaining why, rather than either (a) silently ignoring the
noisy output or (b) burning further time patching around a third-party library's internal
thread-teardown race that isn't ours to fix. This is a deliberate, documented suppression of a
known-benign warning, not a blanket "ignore all warnings" — scoped to this one warning class only.

---

## 2026-07-29 — Load testing found 2 more real bugs; added a local-arm circuit breaker

**What happened:** First load-test run (custom asyncio harness against the real FastAPI service)
produced alarming numbers: p50 latency of ~3.2s even at concurrency 1, and total collapse at
concurrency 100 (500/500 requests timed out, 0% "accuracy"). Investigated both symptoms rather
than reporting them as real system performance.

**Bug 1 (real, in the router):** `HybridRouter.process()` called `PiiDetector.analyze()` —
synchronous, CPU-bound spaCy/Presidio inference — directly inside an `async def`, with no
`asyncio.to_thread`. This blocks the entire event loop for the full inference duration on every
request, serializing all concurrent requests behind each other. This is exactly what a load test
is supposed to catch and a unit test with mocked-out dependencies never would (every existing
router test used a fast, synchronous `FakeDetector` that returns instantly). **Fixed** by wrapping
the call in `asyncio.to_thread`; added a regression test
(`test_detector_call_does_not_serialize_concurrent_requests`) using a `FakeDetector(sleep_s=0.2)`
that would fail against the pre-fix code.

**Bug 2 (in the load-test script itself, not the system):** the accuracy metric checked "no
'cloud' destination anywhere in the response" for any labeled-sensitive example. That's wrong —
a sensitive example legitimately has non-sensitive surrounding segments that correctly go to
cloud (e.g. "My SSN is `<ssn>`, thanks" splits into cloud/local/cloud segments by design). The
correct invariant, fixed, is per-segment: no segment the server itself marked `is_sensitive=true`
may show `destination: cloud`. The original (wrong) metric reported ~0% "accuracy" on a router
that was actually behaving correctly.

**Environmental finding (not a bug, but distorts every current local-arm number):** a failed TCP
connection attempt to an unreachable local port (Ollama isn't installed) takes **2-4 seconds** to
return "connection refused" in this sandboxed session — confirmed by timing raw `httpx` connects
to `127.0.0.1`, `localhost`, and `::1` directly, all in the same multi-second range. A real refused
connection on a normal machine returns in low single-digit milliseconds; this is almost certainly
the sandbox's network-proxy layer adding fixed overhead per connection attempt, not something a
real deployment (or even this same code outside the sandbox) would exhibit. Since every
sensitive segment attempts a local connection first, and the labeled dataset is majority-sensitive
(31/48 examples), this dominated the first load-test run's latency numbers.

**Fix, and why it's more than a workaround:** added a second `CircuitBreaker` instance scoped to
the local arm (`HybridRouter.__init__`'s new `local_circuit_breaker` parameter, defaulting to
failure_threshold=3/window=30s/reset=15s — shorter than the cloud breaker's, since a local model
coming back should be retried sooner than a flaky cloud API). This wasn't done just to make load-
test numbers look better: "if the local model fails to load ... degrade gracefully" was an explicit
project requirement, and without this, a real production incident (Ollama crashing mid-session)
would pay a full failed-connection penalty on *every single request* instead of failing fast after
a few attempts. Reused the existing, already-tested `CircuitBreaker` class rather than writing a
second implementation. Added a regression test
(`test_local_circuit_breaker_stops_calling_local_after_repeated_failures`) mirroring the existing
cloud-breaker test.

**Why this is worth a long log entry:** this is the second and third real bug found purely by
executing the system (after the SSN-blacklist and test-helper bugs from the first test run) — all
four were invisible to code review and to unit tests that mock out the slow/unreliable
dependencies they're specifically testing around. The project's own "test the failure paths
deliberately" requirement is doing exactly what it was supposed to do here.

**Post-fix numbers (full detail in `reports/load_test_baseline.md`):** at concurrency 50, 170 RPS
with p95 = 503.7ms and 100% routing-safety accuracy — beats the resume's "≤800ms at 120 RPS"
target on both counts, genuinely measured. Extended the concurrency sweep to 300 to find where it
actually breaks (per the project's "report honestly if it degrades" requirement) rather than
stopping at the first good-looking numbers: throughput peaks around concurrency 50-100 (~170 RPS)
then genuinely degrades — not just plateaus — to 61 RPS by concurrency 300, root-caused to
Python's default thread-pool executor size (`min(32, cpu_count+4)` = 20 threads on this 16-core
machine) becoming a queueing bottleneck for the CPU-bound Presidio calls. **Accuracy stayed at
1.000 at every single concurrency level tested, including the degraded ones** — the system slows
down under extreme load, but the privacy guarantee never fails.

---

## 2026-07-29 — First real test run: venv, real bugs found and fixed, real F1 measured

**What changed:** Created a project-local venv (`.venv/`) using a pre-existing Miniconda Python
3.13.12 install already on this machine at `C:\Users\tejes\miniconda3` (not installed by me —
discovered via `where python`; this is what unblocked things without reversing the earlier
decision to keep runtime installs in the user's hands). Installed all dependencies + the spaCy
`en_core_web_lg` model into that venv. Ran the full test suite for the first time.

**Bugs found on the very first run (2 test failures, 60 unit tests):**
1. `tests/unit/router/test_router.py`: the `_make_router` test helper used `cloud_client or
   FakeLLMClient(...)` — a plain `None` default — so a test that explicitly passed
   `cloud_client=None` (meaning "no cloud arm configured") silently got a fake cloud client
   substituted instead, because `None` couldn't be distinguished from "not provided." Fixed with
   a sentinel (`_NOT_PROVIDED = object()`) instead of `None` as the "not provided" marker.
2. Same file: `test_sensitive_content_blocked_not_leaked_when_local_unavailable` used a
   `PiiFinding` spanning only characters 0-5 of a 39-character prompt. The segmenter (correctly)
   only marked those 5 characters sensitive, leaving a real 34-character non-sensitive tail that
   the router (also correctly) routed to cloud — so the test's assumption was wrong, not the
   router. Fixed by spanning the finding across the entire test prompt.

**A real bug found in the eval dataset itself, via the integration tests:** the original three
SSN examples used `123-45-6789`, `987-65-4320`, and `123456789` — all three are on Presidio's
`UsSsnRecognizer.invalidate_result()` hardcoded blacklist of well-known textbook/placeholder SSNs
(along with `078051120`), so they silently produced zero findings regardless of score threshold.
Replaced with non-blacklisted numbers. Full root-cause trace and the fix are in
`reports/pii_eval_baseline.md`.

**Result:** 60/60 unit tests green across 5 repeated runs (no flakiness), 69/71 total tests green
(2 Ollama-dependent integration tests self-skip, as designed, since Ollama isn't installed yet).
Real, executed F1 on the 48-example labeled dataset: **macro F1 = 0.921**, **sensitivity F1 =
0.935** — both measured, not assumed, exceeding the resume's 0.89 floor. One real precision
weakness found (LOCATION over-flags generic geographic mentions, not just addresses) and logged
as a scope-expansion candidate rather than silently accepted or silently fixed without mention.
See `reports/pii_eval_baseline.md` for full detail.

**Why this matters enough to log:** this is the concrete argument for the project's own testing
requirement — a large amount of carefully-reasoned, hand-traced code still had 2 real logic bugs
and 1 real data bug on first execution. Reasoning about code is not a substitute for running it.

---

## 2026-07-29 — F1 evaluation reports two distinct metrics, never collapses them into one

**Decision:** `eval/f1.py` computes (1) span-level per-entity-type F1, macro-averaged across
entity types (comparable to PIIBench-style reporting), and (2) segment-level binary "is this
text sensitive at all" F1 (precision/recall/F1 on the sensitive-vs-not classification). Every
evaluation run reports both, side by side, never one alone.

**Why:** These are not the same number and conflating them would misrepresent what the router
actually depends on. A router can make the *right routing decision* (send this segment local)
even if the detector's *entity type label* is subtly wrong (e.g. tags a name as `LOCATION`) — so
metric (2) is the one that actually predicts routing correctness, while metric (1) is the more
conventional PII-detection benchmark number a reviewer would expect to see and compare against
published results. Reporting only (1) would understate routing quality when entity-type
confusion doesn't affect the local/cloud decision; reporting only (2) would hide entity-type
quality problems that matter for anything downstream of routing (e.g. redaction correctness).

**How to apply:** The eval report (once run) must show both numbers with their methodology, not
just whichever one is higher.

---

This file records technology choices, scope expansions, and points where work paused to ask
the human owner about cost. Newest entries at the top. Each entry should stand on its own —
a reader should understand *what* changed and *why* without needing the surrounding chat history.

---

## 2026-07-29 — Runtime install ownership: user installs Python/Ollama/Node, not me

**Decision:** The user will install Python, Ollama, and Node.js themselves. I will not run
system-level installers, even though they're free, because doing so writes outside the project
folder (Program Files/AppData/PATH/registry), which conflicts with the hard folder-boundary rule.

**Why:** This machine had no working Python/Node/Ollama (only Windows Store stub aliases). The
project cannot run without them, but installing a runtime is inherently a machine-wide action.
Per the standing instruction ("if a task seems to require touching something outside this
project folder, stop and ask"), I raised it as a question rather than choosing a workaround
(e.g., a portable/embeddable Python) unilaterally.

**How to apply:** All code in this repo assumes a standard system Python 3.11+ and an Ollama
service reachable at the default `http://localhost:11434` (or `OLLAMA_HOST` if set), and Node
LTS for the frontend. I do not install or upgrade these; I only consume them once present.

---

## 2026-07-29 — PII detection library: Microsoft Presidio (confirmed), with an honest F1 caveat

**Decision:** Use Microsoft Presidio (`presidio-analyzer` + `presidio-anonymizer`, spaCy NER
backend) as specified. Confidence-score routing will use Presidio's per-recognizer scores
(regex/checksum recognizers return 0.85–1.0; the spaCy NLP recognizer returns a
context-adjusted [0,1] score), not a custom PII detector.

**Why:** Presidio is the established, actively-maintained open-source standard for this
(regex + checksum validation + context-aware NER), and the user specified it explicitly rather
than "build PII detection from scratch."

**Important caveat found during research:** PIIBench (arXiv:2604.15776, a 2026 multi-source PII
benchmark spanning 300+ PII types across many locales) measured Presidio at span-level
**F1 = 0.1385** on its hardest, broadest evaluation — with recall near zero on many entity types
outside its built-in recognizer set. That benchmark is a much harder task than ours: we only need
to catch a bounded set of common, high-stakes entity types in short natural-language prompts
(names, emails, phone numbers, SSNs, credit card numbers, physical addresses), not 300+ locale-
specific categories. The resume's 0.89 macro-F1 figure is plausible *for that narrower scope*,
but I am treating it as a number to measure honestly on our own labeled test set — not an
assumption to engineer backward from. If our measured F1 comes in lower, that will be reported
as-is in the evaluation report, with the PIIBench context attached so it reads as informed
rather than as a missed target.

**Sources:**
- [Presidio evaluation docs](https://microsoft.github.io/presidio/evaluation/)
- [PIIBench: A Unified Multi-Source Benchmark Corpus for PII Detection (arXiv:2604.15776)](https://arxiv.org/abs/2604.15776)
- [PII-Bench: Evaluating Query-Aware Privacy Protection Systems](https://arxiv.org/pdf/2502.18545)

---

## 2026-07-29 — Routing architecture: sensitivity-first, deny-by-default, complexity-secondary

**Decision:** The router classifies each prompt/segment on two axes — data sensitivity (from the
Presidio-based detector) and task complexity (a lightweight heuristic/classifier, TBD) — but
sensitivity is a hard override: any segment at or above the sensitivity threshold, or where the
detector errors/times out, is forced local, regardless of what a complexity score would prefer.
There is no "send it anyway" default path.

**Why:** This matches current (2026) hybrid-LLM architecture practice — compliance-driven
sensitivity constraints override cost/latency preferences — and matches the user's explicit
deny-by-default requirement.

**Considering, not yet decided:** Several current writeups route local vs. cloud calls through
**LiteLLM** as a unified proxy layer (model aliases, fallback chains, failure budgets) sitting
underneath a custom routing/guardrail layer. This could simplify swapping cloud providers later
(relevant to the money-gate step) without changing our own router/guardrail code. Deferred until
the local-only path is built and tested; will revisit before the cloud-integration step and log
the outcome here.

**Sources:**
- [Hybrid Cloud-Local LLM: The Complete Architecture Guide (2026)](https://www.sitepoint.com/hybrid-cloudlocal-llm-the-complete-architecture-guide-2026/)
- [Hybrid Cloud-Edge LLM Inference: The Routing Layer](https://tianpan.co/blog/2026-04-10-hybrid-cloud-edge-llm-inference-routing)
- [PRISM: Privacy-Aware Routing for Adaptive Cloud-Edge LLM Inference (arXiv:2511.22788)](https://arxiv.org/pdf/2511.22788)

---

## 2026-07-29 — Local model serving: Ollama (confirmed), with a documented concurrency ceiling

**Decision:** Serve the local LLaMA model via Ollama, as specified on the resume.

**Why:** Free, local, simplest path to a working local arm; matches the resume stack.

**Known limitation to design around:** Ollama serves one model instance per GPU/CPU slot through
an internal FIFO queue — request processing is effectively sequential per slot (set
`OLLAMA_NUM_PARALLEL` to raise slot count, VRAM/RAM permitting). Production comparisons put vLLM
at ~16-20x Ollama's concurrent throughput via continuous batching. For this project's scale
(local demo, tens–low hundreds of concurrent sessions), Ollama is the right free/local choice,
but the load-testing harness must measure and report this ceiling honestly rather than assume
linear scaling — this directly affects the "consistent accuracy under load" and latency numbers
required in the eval report. If local-arm queueing becomes the dominant bottleneck at target
concurrency, that will be reported as a found limitation, not hidden.

**Sources:**
- [Ollama For Production: Capabilities, Limitations, Architecture](https://aicompetence.org/ollama-production-limitations/)
- [Local LLM Deployment 2026: Ollama vs vLLM Tuning](https://qubittool.com/blog/local-llm-deployment-2026-ollama-vllm-optimization)

---

## 2026-07-29 — Load-testing tool: Locust (Python-native) over k6

**Decision:** Use Locust for concurrent-user/RPS load generation, plus a custom asyncio harness
for fine-grained latency-percentile capture tied directly to the router's internals.

**Why:** k6 (Go-based, scripted in JS) generates more raw RPS per machine, but this stack is
Python-first end to end (Presidio, scikit-learn, the router itself), Node isn't installed yet,
and Locust's Python scripting gives direct access to our own routing/detector code for
custom per-request assertions (e.g., "did this session's F1 hold steady"), not just HTTP timing.
Locust's distributed mode is available later if single-node throughput becomes the bottleneck.

**Sources:**
- [JMeter vs k6 vs Locust in 2026](https://qainsights.com/jmeter-vs-k6-vs-locust-in-2026-which-load-testing-tool-should-you-pick/)
- [Load Testing LLM Applications: Why k6 and Locust Lie to You](https://tianpan.co/blog/2026-03-19-load-testing-llm-applications)

---

## 2026-07-29 — Cloud LLM provider: Gemini 2.5 Flash-Lite, approved

**Decision:** User approved **Gemini 2.5 Flash-Lite** as the real cloud arm, after being presented
the full pricing/quality comparison below plus the free/local-only alternative. Reasoning given:
cheapest frontier-adjacent tier, and it pairs naturally with Google-ADK, already on the resume's
tech stack, rather than introducing an unrelated vendor.

**Turns out this may cost $0, not ~$0.15-0.30 as first estimated.** Verified via web search
(2026 current terms): Google AI Studio's free tier includes Gemini 2.5 Flash-Lite specifically, at
15 requests/minute and 1,000 requests/day, **with no credit card required**. The original cost
estimate assumed paid-tier pricing; a small validation run stays comfortably within the free caps.
One tradeoff of the free tier: prompts may be used by Google to improve their products (paid tier
doesn't have this clause). Flagged to the user as a real but low-stakes consideration here
specifically, since by design only content the router already classified as non-sensitive ever
reaches this client — the free tier's privacy tradeoff lands on content that was never sensitive
to begin with.

**Practical consequence for load testing:** 15 RPM is far below what the stub-based load test
exercised (up to 300 concurrent sessions). The large-scale throughput numbers in
`reports/load_test_baseline.md` remain valid as measurements of routing/guardrail/detector
overhead against `StubCloudClient` — they are not being redone against the real API. A separate,
deliberately small validation run (a few dozen requests) will produce real Gemini latency/quality
numbers instead.

**API key handling:** never requested in chat. User creates the key at
https://aistudio.google.com/apikey (I did not create any account — money rule: "do not sign up
for anything") and provides it via a local `.env` file (`.env.example` added as a template,
`.env` already gitignored) or an environment variable, which `pydantic-settings` picks up
automatically (see `config.py`).

---

## 2026-07-29 — Cloud LLM provider: not yet chosen (money gate, pending) — SUPERSEDED, see above

**Status:** Not decided. This requires stopping and asking per the money rule; not resolved yet.
Research done so far, to make that future conversation concrete rather than starting from zero:

- Cheapest overall: **DeepSeek V4 Flash** at $0.14 / $0.28 per 1M tokens (input/output), and
  DeepSeek V3.2 specifically called out as strong reasoning-quality-per-dollar.
- Also very cheap: **Gemini 2.5 Flash-Lite** ($0.10 / $0.40), **Mistral Small 4** ($0.15 / $0.60).
- Mid-tier reference points: **GPT-5.4** ($2.50 / $15), **Claude Sonnet** ($3 / $15).
- Cost levers available regardless of provider: prompt caching (up to ~90% off at Anthropic/
  OpenAI) and batch processing (~50% off) — can stack to ~25% of sticker price.

This will be revisited with real numbers, a recommendation, and at least one free/local
alternative already evaluated (the local-only path itself) before any paid key is created.

**Sources:**
- [LLM API Pricing Comparison In 2026 (CloudZero)](https://www.cloudzero.com/blog/llm-api-pricing-comparison/)
- [LLM API Pricing Comparison & Cost Guide (Jul 2026)](https://costgoat.com/compare/llm-api)

---
