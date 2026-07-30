# Hybrid LLM Processor

A hybrid LLM routing system: parses incoming prompts, detects private/sensitive content, and
routes each segment independently to a local model (private, free) or a cloud model (better
quality, costs money) — with a third, optional dimension that escalates a weak local answer to
cloud when it's worth the cost. Every decision is logged, guarded by circuit breakers and rate
limits, and observable through a live dashboard.

**Start here for the full history and real measured numbers:**
[`DECISIONS.md`](DECISIONS.md) (every technical decision and its reasoning, chronological, newest
first), [`PROGRESS.md`](PROGRESS.md) (current status, what's left), [`SNAPSHOT_BEFORE_ESCALATION.md`](SNAPSHOT_BEFORE_ESCALATION.md)
/ [`SNAPSHOT_AFTER_ESCALATION.md`](SNAPSHOT_AFTER_ESCALATION.md) (full before/after architecture +
code review + comparison), [`reports/`](reports/) (raw evaluation output).

---

## Architecture

```mermaid
flowchart TD
    A["Prompt in"] --> B["PiiDetector\n(Presidio + spaCy)"]
    B -->|"findings (char spans)"| C["segment_prompt()\nmerge spans, split prompt"]
    C --> D{"HybridRouter._route_segment\nper segment"}

    D -->|"sensitive, OR detector\nerrored, OR no cloud\nconfigured"| E["force local\n(deny-by-default)"]
    E --> F["_call_local()"]
    F -->|"ok"| Z["destination = local"]
    F -->|"fails"| ZB["destination = BLOCKED\n(never falls open to cloud)"]

    D -->|"not sensitive"| G{"complexity classifier\nenabled? label=simple?"}
    G -->|"no / complex"| H["_route_cloud_first()"]
    H --> I["_call_cloud_guarded()\ncircuit breaker + rate limiter"]
    I -->|"ok"| ZC["destination = cloud"]
    I -->|"fails"| J["_call_local() fallback"]
    J -->|"ok"| ZD["destination = local\n(fallback)"]
    J -->|"fails"| ZE["destination = BLOCKED"]

    G -->|"yes / simple"| K["_route_local_first()"]
    K --> L["_call_local()"]
    L -->|"fails"| H
    L -->|"ok"| M{"quality escalation\nenabled? weak answer?"}
    M -->|"no / confident"| ZF["destination = local"]
    M -->|"yes, weak"| N["_call_cloud_guarded()\n(escalate)"]
    N -->|"ok"| ZG["destination = cloud\n(escalated)"]
    N -->|"fails"| ZH["destination = local\n(keep weak answer)"]

    Z & ZB & ZC & ZD & ZE & ZF & ZG & ZH --> O["AuditTrail (SQLite)\ndestination, reason, cost,\nlatency, mean_logprob, error"]
    O --> P["FastAPI /stats/summary\n/stats/recent"]
    P --> Q["React dashboard"]
```

Two independent circuit breakers (one per arm), a sliding-window rate limiter on the cloud arm
only, and the audit trail sit alongside every path above — omitted from the diagram for
readability, detailed in the guardrails section below.

**The one guarantee the whole system exists to prove:** there is no code path from "segment is
sensitive" into any cloud call. Not a flag, not a runtime check — the cloud client is structurally
absent from that branch. Measured at 1.000 accuracy (never leaked) across every load test, failure
simulation, and real run this project has done — see `reports/` for the numbers.

## Repository tour — what each file does, and when you'd touch it

### `src/hybrid_llm_processor/`

| File | What it does | When you'd touch it |
|---|---|---|
| `config.py` | Central `Settings` (pydantic-settings), reads `HLP_*` env vars / `.env`. Defines the curated 10-entity PII list (not Presidio's full ~30 — avoids over-triggering on low-value entities like `DATE_TIME`). | Adding a new tunable, changing a threshold's default, adding/removing a PII entity type. |
| `detector/pii_detector.py` | Wraps Presidio's `AnalyzerEngine` (spaCy NER + regex/checksum recognizers + context scoring). Raises `DetectionError` on failure — never a silent empty result, so the router can fail closed. | Changing which entities are detected, or the detector backend entirely. |
| `router/segmenter.py` | Merges overlapping/adjacent PII findings into contiguous spans, splits the prompt into alternating sensitive/non-sensitive `Segment`s (span-based, not sentence-based). | Changing how a prompt gets cut into pieces. |
| `router/decision.py` | The `RoutingDecision` data shape: destination, reason, the actual model response, `mean_logprob`. Pure data, no logic. | Adding a new field to what gets returned/audited per segment. |
| `router/router.py` | **The decision engine — read this file to understand the whole system.** `HybridRouter._route_segment` picks one of three paths per segment: force-local (sensitive/no-cloud/detector-error), cloud-first (default for non-sensitive), or local-first (complexity routing, opt-in) with an optional quality-escalation check layered on top. | Changing routing logic, adding a new routing dimension. |
| `quality/assessor.py` | `assess_quality()` — scores a local answer's confidence from its own token log-probabilities (+ truncation/hedge-phrase backstops). Three checks, first match wins; missing signal defaults to "confident," never to escalate-everything. | Tuning what counts as a "weak" answer. |
| `complexity/classifier.py` | TF-IDF + LogisticRegression, "simple" vs "complex" — deliberately not an LLM call (has to run inline, in-process, in single-digit ms on every non-sensitive segment). | Retraining/expanding the complexity dataset. |
| `complexity/dataset.py` | The 40-example seed dataset defining what "simple" vs "complex" means for this classifier. | Adding more labeled examples. |
| `llm_clients/base.py` | Shared `LLMClient` interface + `LLMResponse` (text, backend, latency, cost, optional `mean_logprob`/`done_reason`). This shared shape is what lets the router/tests/load-tester work identically against any backend. | Adding a new field every backend should be able to report. |
| `llm_clients/ollama_client.py` | Local backend — calls a running Ollama server's `/api/generate`. `think=False` by default (a real 5-6x latency fix), requests `logprobs=true` by default (feeds the quality-escalation cascade for free). | Pointing at a different local model/serving stack. |
| `llm_clients/gemini_client.py` | Real cloud backend via the `google-genai` SDK. Uses the `-latest` model alias pattern (a pinned version already aged out once this session — see DECISIONS.md). | Swapping cloud providers, or the specific Gemini model. |
| `llm_clients/stub_cloud_client.py` | Deterministic, free, no-network double for load tests and cost sweeps that shouldn't hit a real paid API. | Adjusting simulated latency/cost/failure-rate ranges for load testing. |
| `guardrails/circuit_breaker.py` | CLOSED → OPEN → HALF_OPEN breaker, async context manager so a caller can't forget to report the outcome. Two independent instances exist (cloud, local) because they fail differently. | Tuning failure thresholds/reset timeouts. |
| `guardrails/rate_limiter.py` | Sliding-window rate limit + concurrency cap, composed into `CloudResourceGuard`. Non-blocking by design — hitting a limit fails fast toward local rather than silently queuing. | Changing the cloud arm's rate/concurrency ceiling. |
| `guardrails/audit_trail.py` | Async SQLite (aiosqlite, WAL) log of every routing decision — the compliance record *and* the dashboard's/eval harness's data source. Stores `redacted_text`, never raw sensitive text. | Adding a new column to what gets persisted per decision. |
| `eval/dataset.py`, `eval/f1.py` | The 48-example hand-labeled PII dataset and the F1 scorer (span-level per-entity macro-F1, plus segment-level binary sensitivity F1 — two different metrics, conflating them would misstate what matters). | Adding eval examples, changing scoring methodology. |
| `eval/cost_report.py`, `eval/latency_stats.py`, `eval/resource_monitor.py` | Read the *real* audit trail (never an assumed split) to compute cost savings, latency percentiles, and CPU/memory usage (psutil, correctly aggregating a Windows process tree). | Changing how savings/latency/resource numbers are computed. |
| `api/main.py` | Builds the real app from `Settings` — the module `uvicorn` actually serves. Picks Gemini vs. the stub cloud client based on config, loudly logging which one so stub numbers never get mistaken for real ones. | Wiring a new setting into the real router instance. |
| `api/app.py` | `create_app(router, audit_trail)` — takes already-built objects (so tests can inject fakes cheaply) and exposes `POST /process`, `GET /health`, `GET /stats/summary`, `GET /stats/recent`. | Adding a new API endpoint. |
| `api/schemas.py` | Pydantic request/response models for the API. | Changing the API's JSON shape. |

### `frontend/src/`

| File | What it does |
|---|---|
| `App.tsx` | Top-level layout: polls `/stats/summary` + `/stats/recent` every 4s, renders the prompt tester, stat tiles, circuit-breaker badges, charts, and the recent-activity table. |
| `api.ts` | Typed fetch wrappers, hand-kept in sync with `api/schemas.py` (the API surface is small and stable enough that codegen wasn't worth it). |
| `components/StatTile.tsx` | A single headline number — sometimes the right visualization isn't a chart at all. |
| `components/DestinationBreakdownChart.tsx` | Horizontal bar chart, local/cloud/blocked split. |
| `components/LatencyChart.tsx` | p50/p95/p99 bars on a single sequential ramp (they're ordered views of one metric, not independent categories). |
| `components/CircuitBreakerBadge.tsx` | Colored status badge (closed/open/half-open) for each arm's circuit breaker. |
| `components/RecentActivityTable.tsx` | The live feed of individual routing decisions, redacted text and all. |
| `components/PromptTester.tsx` | The input box you actually type prompts into, with three one-click example prompts (benign, sensitive, complex). |

### `tests/`, `scripts/`, `reports/`

- `tests/` mirrors `src/` exactly (`tests/unit/router/test_router.py` tests `router/router.py`,
  etc.), plus `tests/integration/` (real Presidio, real Ollama) and `tests/load/locustfile.py`.
  `tests/fakes.py` holds the shared test doubles (`FakeDetector`, `FakeLLMClient`,
  `FakeComplexityClassifier`) every router test builds on.
- `scripts/` are one-off runnable evaluations, not part of the package:
  `run_pii_eval.py` (F1), `run_load_test.py` (concurrency/latency/accuracy sweep),
  `run_cost_report.py`, `run_complexity_eval.py`, `run_gemini_validation.py` (real cloud API,
  paced), `capture_quality_eval_responses.py` / `run_quality_assessor_eval.py` (real hand-labeled
  precision/recall for the escalation cascade), `run_escalation_validation.py` (real end-to-end
  escalation run).
- `reports/` is real, executed output from the scripts above — never hand-written numbers.

## Current status (read this before trusting any number)

- **PII detection is real**: Presidio + spaCy, measured macro F1 = 0.921, sensitivity F1 = 0.935
  on the 48-example labeled dataset (`reports/pii_eval_baseline.md`).
- **Both model arms are real**: Qwen3 14B via Ollama locally, Gemini (`gemini-flash-lite-latest`)
  in the cloud when `HLP_CLOUD_API_KEY` is set — falls back to a stub cloud client (no network, no
  cost) otherwise, logged loudly either way.
- **The React dashboard is real and browser-tested** — Playwright-driven end to end (and, most
  recently, through the Dockerized version too — see below), zero console errors, light and dark
  mode both verified.
- **The quality-check-and-escalate cascade is real and validated**: a local answer's own token
  confidence (real Ollama `logprobs`) decides whether to give a weak answer a second shot on cloud.
  Real hand-labeled precision/recall: 100% specificity, 0/1 recall on a genuine arithmetic
  hallucination (reported honestly, not hidden — `reports/quality_eval_baseline.md`). Real
  end-to-end validation: 7/23 eligible segments escalated for **$0.000319** total
  (`reports/escalation_validation.md`). Full before/after writeup: `SNAPSHOT_AFTER_ESCALATION.md`.
- **The dashboard shows which model answered and what it actually said**, not just the routing
  destination — added after using the app hands-on and noticing the gap (see `DECISIONS.md`).
- **121 unit + integration tests, all green, zero skips**, re-confirmed across 6+ consecutive runs.
  Full engineering-metrics rollup (codebase size, dependency counts, real cumulative cloud spend,
  Docker image sizes): `PROGRESS.md`, "Engineering metrics at a glance," or `reports/
  EVALUATION_REPORT.md` for the consolidated evaluation numbers.

## Setup (native, no Docker)

Requires Python 3.11+. Developed against Python 3.13 via a project-local venv:

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"          # Windows
# .venv/bin/pip install -e ".[dev]"            # macOS/Linux
.venv/Scripts/python -m spacy download en_core_web_lg
```

`pyproject.toml` is the curated direct-dependency source of truth. `requirements.txt` is a full
exact-pinned freeze of the whole dependency closure for byte-for-byte reproducibility
(`pip install -r requirements.txt` also works).

Optional, for the local model arm: install [Ollama](https://ollama.com) and pull a model —
`ollama pull qwen3:14b` (the default; researched-best pick for a 16GB-VRAM GPU, see DECISIONS.md)
or whatever `HLP_OLLAMA_MODEL` is set to.

Optional, for the real cloud arm: get a free API key (no credit card required) at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey), copy `.env.example` to `.env`,
and paste it into `HLP_CLOUD_API_KEY`.

Optional, for the dashboard: install Node.js LTS, then `cd frontend && npm install`.

## Opening the app and actually testing it

**Native (no Docker):**
```bash
# Terminal 1 — backend
.venv/Scripts/python -m uvicorn hybrid_llm_processor.api.main:app --port 8000

# Terminal 2 — dashboard
cd frontend && npm run dev
```
Open **http://localhost:5173**. You should see: a prompt box with three example buttons, four stat
tiles (all zero on first load), two circuit-breaker badges (both "Closed (healthy)"), a routing
breakdown chart, a latency chart, and an empty recent-activity table.

Click the **"My SSN is 234-56-7890, please help with my taxes."** example and hit Send. Within a
few seconds the recent-activity table should show 2-3 rows (the prompt gets split around the SSN):
a `local` row with redacted text like `[REDACTED 11 chars: US_SSN]`, and `cloud` rows for the
surrounding benign text. The stat tiles and circuit badges update on the next poll (every 4s).
Try the other two example prompts to see a pure-cloud response (benign) and a complexity-routed
one (if `HLP_ENABLE_COMPLEXITY_ROUTING=true` is set).

## Docker

Spins up the backend + dashboard so you can look at it in a browser without setting up a
Python/Node environment by hand. **Deliberately does not containerize Ollama** — the backend
connects to Ollama running natively on your machine (`host.docker.internal:11434`) instead. This
was a real decision, not an oversight: containerizing a 9GB model needs GPU passthrough configured
correctly inside Docker Desktop's WSL2 backend, which is real setup complexity for no benefit here
— Ollama already runs at full native GPU speed on the host, and bridging to it is a two-line
compose config instead.

**Prerequisite:** Ollama running on the host with the model pulled (`ollama serve` in one window,
confirm with `ollama list`). The backend and dashboard run in containers; Ollama does not.

```bash
cp .env.example .env    # fill in HLP_CLOUD_API_KEY for the real Gemini arm,
                         # or leave blank to use the stub cloud client (no cost)
docker compose up --build
```

Open **http://localhost:5173** — same dashboard, same walkthrough as above. `docker compose down`
to stop it.

This was tested end-to-end while building it: both containers build and start healthy, a real
sensitive prompt through the containerized backend correctly reached the host's real Qwen3 14B
(confirmed by real ~8.7s local-inference latency, not a stub) while the surrounding benign text
reached real Gemini, the frontend container's dev-server proxy correctly reached the backend
container over the Docker network, and the dashboard rendered with zero console errors in a real
headless-browser check.

**What's simplified here, on purpose:** the frontend container runs the Vite *dev* server (hot
reload, not optimized), not a production nginx+static build — right for "spin this up and look at
it," not for deploying it somewhere. A production image would add a multi-stage build (`npm run
build` → serve `dist/` via nginx) — not implemented, since it wasn't what was being asked for here.

## Running the tests

```bash
.venv/Scripts/python -m pytest -m unit -v          # fast, no external services
.venv/Scripts/python -m pytest -m integration -v    # real Presidio; real Ollama if running
.venv/Scripts/python -m pytest -m "unit or integration" -v   # both (121 tests)
```

Real evaluations (each writes a report into `reports/`):
```bash
.venv/Scripts/python scripts/run_pii_eval.py
.venv/Scripts/python scripts/run_load_test.py
.venv/Scripts/python scripts/run_cost_report.py
.venv/Scripts/python scripts/run_complexity_eval.py
.venv/Scripts/python scripts/run_gemini_validation.py            # real API calls, paced, small
.venv/Scripts/python scripts/run_escalation_validation.py        # real API calls, paced, small
```

Or drive the API with Locust against an already-running server:
```bash
.venv/Scripts/locust -f tests/load/locustfile.py --host http://127.0.0.1:8000 \
    --headless --users 50 --spawn-rate 10 --run-time 60s
```

## Configuration

All tunables are environment variables with the `HLP_` prefix (see
[`config.py`](src/hybrid_llm_processor/config.py) for the full list and defaults) — notably
`HLP_OLLAMA_HOST`, `HLP_PII_ROUTE_LOCAL_THRESHOLD`, `HLP_ENABLE_COMPLEXITY_ROUTING`,
`HLP_ENABLE_QUALITY_ESCALATION`, `HLP_QUALITY_ESCALATION_MEAN_LOGPROB_THRESHOLD`,
`HLP_AUDIT_DB_PATH`.

## Project layout

```
src/hybrid_llm_processor/
  config.py              central Settings
  detector/               Presidio wrapper
  router/                 segmenter + routing engine + decision shape
  quality/                confidence-based escalation assessor
  complexity/             task-complexity classifier (scikit-learn), opt-in
  llm_clients/            Ollama client + Gemini client + stub cloud client, shared interface
  guardrails/             circuit breaker (x2), audit trail, rate limiter
  eval/                   labeled dataset, F1 scorer, cost report, resource monitor, latency stats
  api/                    FastAPI service (process + stats endpoints)
frontend/                 React dashboard (Vite + TS), polls the stats endpoints
tests/                    mirrors src/, plus unit/integration/load test tiers
scripts/                  one-off real evaluations, not part of the installed package
reports/                  real, executed evaluation output
Dockerfile, docker-compose.yml, frontend/Dockerfile   containerized backend + dashboard
```
