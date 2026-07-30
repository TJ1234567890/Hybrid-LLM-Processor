# Hybrid LLM Processor

A hybrid LLM routing system: parses incoming prompts, detects private/sensitive content, and
routes each segment independently — sensitive spans to a local model (Qwen3 14B via Ollama; any
LLaMA tag works identically, see DECISIONS.md for why Qwen3 was chosen instead), the remainder to
a cloud model — to balance privacy, cost, and latency.

For the full history of technology choices, scope decisions, and honest measurement results, see
[`DECISIONS.md`](DECISIONS.md). For exact current status and what's left, see
[`PROGRESS.md`](PROGRESS.md). Real, executed evaluation results live in [`reports/`](reports/).

## How it works

1. **Detect** ([`detector/`](src/hybrid_llm_processor/detector/)) — Microsoft Presidio
   (spaCy NER + regex/checksum recognizers + context-aware scoring) analyzes the prompt and
   returns per-entity findings with confidence scores. A detector failure is a hard error
   (`DetectionError`), never a silent empty result — the router treats that as fail-closed.
2. **Segment** ([`router/segmenter.py`](src/hybrid_llm_processor/router/segmenter.py)) — merges
   PII findings above the routing threshold into contiguous spans, splitting the prompt into
   alternating sensitive/non-sensitive segments (span-based, not sentence-based — see
   DECISIONS.md for why).
3. **Route** ([`router/router.py`](src/hybrid_llm_processor/router/router.py)) — each segment is
   routed independently. Deny-by-default: sensitive content, a detector error, or no cloud arm
   configured all force the local path; the cloud path is only reached when every guardrail
   explicitly agrees. If local is unavailable for sensitive content, the segment is **blocked** —
   never silently sent to cloud.
4. **Guard** ([`guardrails/`](src/hybrid_llm_processor/guardrails/)) — a circuit breaker on
   *each* arm (cloud and local independently) trips after repeated failures, a rate/concurrency
   limiter caps cloud usage, and every routing decision is written to a SQLite audit trail
   (redacted, never raw PII).
5. **(Optional) Complexity-aware routing** ([`complexity/`](src/hybrid_llm_processor/complexity/))
   — a scikit-learn (TF-IDF + logistic regression) classifier, off by default, that routes
   non-sensitive segments it calls "simple" to the local model first instead of cloud first,
   saving cloud cost/quota beyond what privacy alone requires. Enable with
   `HLP_ENABLE_COMPLEXITY_ROUTING=true`. 5-fold cross-validated accuracy: 0.950 (see
   `scripts/run_complexity_eval.py`).
6. **Serve** ([`api/`](src/hybrid_llm_processor/api/)) — a FastAPI service exposes `POST /process`
   for real HTTP-level load testing, plus `GET /stats/summary` and `GET /stats/recent` for the
   live dashboard.
7. **Observe** ([`frontend/`](frontend/)) — a React dashboard polling those stats endpoints:
   routing breakdown, latency percentiles, cost savings, circuit-breaker state, recent activity.

## Current status (read this before trusting any number)

- **PII detection is real**: Presidio + spaCy, measured macro F1 = 0.921, sensitivity F1 = 0.935
  on a 48-example labeled dataset (see `reports/pii_eval_baseline.md`).
- **The cloud arm is real Gemini 2.5 Flash-Lite** (approved 2026-07-29, see DECISIONS.md) when
  `HLP_CLOUD_API_KEY` is set — falls back to `StubCloudClient` (simulated, no network calls, no
  real cost) otherwise, logged loudly either way so nobody mistakes stub numbers for real ones.
- **Ollama is now installed** (`winget install Ollama.Ollama`) with **Qwen3 14B** pulled as the
  local model (see DECISIONS.md for why Qwen3 rather than a LLaMA variant). Real local-model
  latency/F1/load-test numbers are the next thing to measure and fold into
  `reports/EVALUATION_REPORT.md` — check there for whether that's happened yet.
- **The React dashboard is real and browser-tested.** Built, compiled clean, and driven
  end-to-end with a real headless-Chromium session (Playwright) against the real backend and real
  Gemini calls — light and dark mode both verified, zero console errors. Caught and fixed a real
  bug in the process (the audit trail was silently discarding failure-reason detail — see
  DECISIONS.md).

## Setup

Requires Python 3.11+. This repo was developed against Python 3.13 via a project-local venv:

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"          # Windows
# .venv/bin/pip install -e ".[dev]"            # macOS/Linux
.venv/Scripts/python -m spacy download en_core_web_lg
```

`pyproject.toml` is the curated, direct-dependency source of truth (what `pip install -e ".[dev]"`
reads). `requirements.txt` is a full exact-pinned freeze of the entire dependency closure for
byte-for-byte reproducibility (`pip install -r requirements.txt` also works, if preferred).

Optional, for the local model arm: install [Ollama](https://ollama.com) and pull a model —
`ollama pull qwen3:14b` (the default; researched-best pick for a 16GB-VRAM GPU, see DECISIONS.md)
or whatever `HLP_OLLAMA_MODEL` is set to, e.g. a LLaMA tag if you'd rather match the resume's
literal wording.

Optional, for the real cloud arm: get a free API key (no credit card required) at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey), copy `.env.example` to `.env`,
and paste it into `HLP_CLOUD_API_KEY`.

Optional, for the dashboard: install Node.js LTS, then:
```bash
cd frontend
npm install
npm run dev   # http://localhost:5173, proxies /process and /stats to :8000
```

## Running things

```bash
# Tests
.venv/Scripts/python -m pytest -m unit -v          # fast, no external services
.venv/Scripts/python -m pytest -m integration -v    # real Presidio; Ollama tests self-skip

# Real F1 evaluation against the labeled dataset
.venv/Scripts/python scripts/run_pii_eval.py

# Run the API server
.venv/Scripts/python -m uvicorn hybrid_llm_processor.api.main:app --port 8000

# Load test (starts/stops the server itself)
.venv/Scripts/python scripts/run_load_test.py

# Or drive it with Locust against an already-running server
.venv/Scripts/locust -f tests/load/locustfile.py --host http://127.0.0.1:8000 \
    --headless --users 50 --spawn-rate 10 --run-time 60s
```

## Configuration

All tunables are environment variables with the `HLP_` prefix (see
[`config.py`](src/hybrid_llm_processor/config.py) for the full list and defaults) — e.g.
`HLP_OLLAMA_HOST`, `HLP_PII_ROUTE_LOCAL_THRESHOLD`, `HLP_AUDIT_DB_PATH`.

## Project layout

```
src/hybrid_llm_processor/
  config.py         central Settings
  detector/          Presidio wrapper
  llm_clients/        Ollama client + Gemini client + stub cloud client, shared interface
  router/              segmenter + routing engine
  guardrails/           circuit breaker (x2), audit trail, rate limiter
  complexity/           task-complexity classifier (scikit-learn), opt-in
  eval/                 labeled dataset, F1 scorer, cost report, resource monitor, latency stats
  api/                   FastAPI service (process + stats endpoints)
frontend/             React dashboard (Vite + TS), polls the stats endpoints
tests/                mirrors src/, plus unit/integration/load test tiers
scripts/              run_pii_eval.py, run_load_test.py, run_cost_report.py, run_complexity_eval.py
reports/              real, executed evaluation output
```
