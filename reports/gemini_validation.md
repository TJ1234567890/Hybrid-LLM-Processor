# Real Gemini API Validation

**Run date:** 2026-07-30
**Command:** `.venv/Scripts/python.exe scripts/run_gemini_validation.py`
**Model:** `gemini-flash-lite-latest` (see below for why this alias, not a pinned version)
**Scope:** 12 real API calls, deliberately kept well under the free tier's 15 req/min and
1,000 req/day caps — this validates the integration works end-to-end for real, it is not a
load test of a paid API.

## A real bug found before this could even run

The originally-chosen model name, `gemini-2.5-flash-lite` (pinned, per the money-gate research),
returned a real, immediate failure the first time it was actually called:

```
404 NOT_FOUND: This model models/gemini-2.5-flash-lite is no longer available to new users.
Please update your code to use a newer model for the latest features and improvements.
```

Querying `client.models.list()` against the actual API key showed the model landscape had moved
on substantially since the money-gate research (current models available to this key include the
`gemini-3.x` family). Switched to **`gemini-flash-lite-latest`** — an alias Google provides that
always tracks whichever flash-lite-tier model is current — specifically so this class of failure
(a pinned model name aging out) can't recur without a code change. Updated in `.env`,
`.env.example`, `gemini_client.py`'s default, and `main.py`'s fallback default. Full reasoning in
`DECISIONS.md`.

## Results (12/12 requests, all real, all routed to cloud as expected)

```
Latency: min=476.3ms, max=4685.1ms, median=3034.5ms
Total tokens: 131 prompt + 6,901 completion
Total real cost: $0.002774
Avg cost per call: $0.000231
```

**Latency is highly variable** (476ms–4685ms) — much more than the stub client's simulated
200-600ms range. This is a real, honest finding: actual cloud LLM latency depends heavily on
response length (completion tokens here ranged widely per prompt, e.g. "write a haiku" vs.
"explain how a bill becomes a law") and on provider-side factors this project doesn't control.
This is exactly why the earlier load-test numbers (`reports/load_test_baseline.md`) were
explicitly labeled as characterizing routing/guardrail overhead against a *simulated* cloud
client, not real provider latency — this run is the real-provider data point those numbers were
missing, and it does not match the stub's simulated range.

**Cost is genuinely negligible**: $0.002774 for 12 calls generating ~6,900 completion tokens.
Cumulative real spend across all Gemini testing this session (this run + the direct validation
call + the live dashboard smoke test): approximately **$0.0032 total** — well within the user's
stated $5 maximum, using a small fraction of one cent of it.

## A second real bug found during this same testing pass

While live-testing the dashboard (see `DECISIONS.md`), a sensitive prompt's blocked segment
showed a generic `reason` string with no way to see *why* a call actually failed. Traced this to
`AuditRecord`/the audit trail schema never storing `RoutingDecision.error` at all — the real
failure message existed only in memory for the single request/response cycle and was discarded
before ever reaching the audit trail the dashboard reads from. Fixed: added an `error` column to
the schema and `AuditRecord`, wired `decision.error` through `HybridRouter._audit()`, exposed it
in the `/stats/recent` API and the dashboard's activity table (as an ⓘ indicator with the full
message on hover). Regression tests added at both the audit-trail and router level.
