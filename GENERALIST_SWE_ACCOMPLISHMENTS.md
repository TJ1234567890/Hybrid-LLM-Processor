# Generalist Software Engineering Accomplishments

This project is described elsewhere (`README.md`, `DECISIONS.md`, `reports/EVALUATION_REPORT.md`)
as an "LLM routing" project, and the resume bullets it supports are ML-flavored (PII detection F1,
routing accuracy, model latency). **This document deliberately ignores all of that.** Strip away
every ML-specific number, and what's left is a real, non-trivial distributed system: an async
service with two independent unreliable upstreams, its own reliability layer, a persistence layer,
an observability stack, a containerized deployment, and a test suite that actually proves things
rather than just running. Every skill catalogued below is one a backend engineer, platform
engineer, or generalist SWE would be evaluated on in a role that has nothing to do with machine
learning — the LLMs here are just two examples of "an external dependency that can be slow, can
fail, and costs money if misused," which is a category backend engineers deal with constantly
(payment processors, third-party APIs, search indices, email providers).

Every claim below points at a real file, a real bug, or a real measurement already documented in
this repo — nothing here is aspirational.

---

## 1. Concurrent & asynchronous programming

**What's actually hard about async code** isn't writing `async def` — it's knowing which parts of
a call graph are actually non-blocking, and catching the parts that quietly aren't.

- **Found and fixed a real event-loop-blocking bug**: `HybridRouter.process()` originally called
  `PiiDetector.analyze()` — synchronous, CPU-bound spaCy inference — directly on the event loop.
  This is the single most common async Python mistake: the code *looks* async (it's inside an
  `async def`), but a blocking call inside it serializes every concurrent request behind it,
  exactly as if the whole service were single-threaded. Caught by load testing, not by reading the
  code (`router/router.py`, fixed via `asyncio.to_thread`, regression-tested with
  `FakeDetector(sleep_s=0.2)` in `tests/unit/router/test_router.py::
  test_detector_call_does_not_serialize_concurrent_requests` — a test specifically written to fail
  if this exact regression ever comes back).
- **Semaphore-bounded concurrency**, not unbounded fan-out: `OllamaClient` caps in-flight requests
  with `asyncio.Semaphore(max_concurrent_calls)` rather than firing every request immediately and
  letting a downstream service queue them invisibly — a load test needs to *see* that queueing as
  latency, not have it hidden behind an unbounded client (`llm_clients/ollama_client.py`).
  Regression-tested (`test_concurrency_semaphore_caps_in_flight_requests`).
- **`asyncio.Lock` protecting genuinely shared mutable state** across concurrent coroutines in
  both the circuit breaker and the rate limiter (see §2) — recognizing that "async" doesn't mean
  "thread-safe by default," and a `deque` mutated from multiple coroutines without a lock is a real
  race condition, not a hypothetical one.
- **Async context managers used specifically to make a class of bug structurally impossible**: the
  circuit breaker and resource guard are both `@asynccontextmanager`-based (`guard()`), not a bare
  `allow()` / `record_failure()` pair — the code comment in `circuit_breaker.py` states the reason
  directly: "a bare allow()/record_failure() API is one dropped `except` away from getting stuck."
  This is an API-design decision about making misuse hard, not just making correct use possible.
- **`asyncio.gather` for real concurrent load simulation** (`scripts/run_load_test.py`) — N
  simulated "sessions" each issuing sequential requests, all sessions running truly concurrently,
  used to produce real p50/p95/p99 latency and throughput numbers under actual concurrent load.

## 2. Distributed-systems reliability patterns

These are textbook resilience-engineering patterns (the kind covered in *Release It!* and
Google's SRE book), implemented from first principles rather than imported from a library —
demonstrating an understanding of *why* each pattern works, not just how to call one.

- **A real three-state circuit breaker** (`guardrails/circuit_breaker.py`): CLOSED → OPEN →
  HALF_OPEN → CLOSED, with a sliding-window failure count (a `deque` of failure timestamps, pruned
  to the configured window on every check — not a simple "N failures ever" counter, which would
  never recover from a historical blip), a reset timeout before attempting recovery, and a
  half-open state that allows *exactly one* trial call at a time (`_half_open_trial_in_flight`) so
  a recovering-but-still-flaky dependency doesn't get hit with a thundering herd of trial requests
  the moment the timeout expires.
- **Two independent breaker instances, not one shared one** — a real architectural judgment call,
  not a default: the local model (Ollama) and the cloud model (Gemini) fail in different ways and
  at different costs (a local connection-refused in this environment costs 2–4 seconds; a cloud
  timeout is a different shape entirely), and sharing one breaker between them would let one arm's
  outage trip the breaker for the *other*, healthy arm. This was found necessary by load testing,
  not designed in from a diagram.
- **A sliding-window rate limiter plus a separate concurrency limiter, composed behind one guard**
  (`guardrails/rate_limiter.py`): `SlidingWindowRateLimiter` (calls-per-minute, deque-based) and
  `ConcurrencyLimiter` (in-flight cap) are independent, testable units, combined by
  `CloudResourceGuard` — a composition pattern that lets each piece be reasoned about and tested
  alone, then combined without either implementation needing to know about the other.
- **Non-blocking-by-design failure semantics, deliberately**: hitting a rate limit or full
  concurrency slot raises immediately (`ResourceExhaustedError`) rather than queuing the caller —
  the code comment states why: silently queuing would mask an overload condition behind inflated
  latency instead of surfacing it as a fast, honest failure the caller (the router) can react to.
  This is the same reasoning behind "fail fast" service design in any high-throughput system.
- **Deny-by-default / fail-closed as a *structural* guarantee, not a runtime check**: the router's
  cloud-call function is only reachable from code paths that have already established a segment is
  safe to send there — there is no `if`/`else` a future edit could silently flip, because the
  unsafe path is missing the call entirely, not merely guarded by a flag. This is a real security-
  architecture principle (secure-by-construction, not secure-by-convention) that generalizes far
  beyond privacy — it's the same shape as "the payments service can't accidentally call the
  refund API from the wrong code path" in a fintech backend.
- **Graceful degradation with an explicit, deliberate exception**: a failed cloud call for
  non-sensitive content falls back to local (no correctness reason to block it); a failed local
  call for *sensitive* content is **blocked**, never silently sent to cloud — the one case where
  degrading gracefully would violate the system's core guarantee, and the code treats it
  differently on purpose. Recognizing which failures are safe to degrade past and which aren't is
  a judgment call, not a mechanical rule.

## 3. API design & service architecture

- **Dependency injection for testability**: `api/app.py`'s `create_app(router, audit_trail)` takes
  already-constructed objects rather than building them itself — `main.py` is the only place that
  wires up the *real* Presidio/Ollama/Gemini stack from config, while every test builds the app
  against fakes with zero spaCy/Ollama startup cost. This is the same dependency-inversion
  principle behind Spring's `@Autowired` or any DI container, applied without needing a framework
  for it.
- **Clean separation of observability from action**: `POST /process` (does work) is architecturally
  separate from `GET /stats/summary` / `GET /stats/recent` (reads history) — the stats endpoints
  read from the audit trail, not from in-memory state, so they reflect *everything* the system has
  ever done, not just the current process's lifetime. This is the same shape as separating a
  write-path API from a read-path/reporting API in any real service.
- **Backward-compatible schema evolution**: `SegmentResult` grew three fields over the project's
  life (`model`, `response_text`, `mean_logprob`), each added as an optional field with a safe
  default, verified against the existing test suite each time — the API never broke an existing
  consumer while gaining new capability, the same discipline as versioning a public API in
  production.
- **CORS configured deliberately, with the security tradeoff stated in a comment**, not copy-pasted
  blindly: `api/app.py` allows `"*"` origins with an explicit note that a real multi-tenant
  deployment would restrict this — showing the decision was made with eyes open, not defaulted.
- **A typed contract shared (by convention, not codegen) between backend and frontend**:
  `frontend/src/api.ts`'s TypeScript interfaces are hand-kept in sync with `api/schemas.py`'s
  Pydantic models — a deliberate choice documented in-line, reasoned as "the API surface is small
  and stable enough that codegen wasn't worth it," which is itself a real engineering judgment call
  (recognizing when a tool would be overhead, not default virtue).

## 4. Testing engineering & quality discipline

- **A real test pyramid, enforced by tooling, not just convention**: pytest markers
  (`unit`, `integration`, `load`) separate fast/no-dependency tests from tests requiring a real
  spaCy model or a real running Ollama server, from load/stress tests run explicitly — `pyproject.
  toml`'s `addopts = "-ra --strict-markers"` makes an unregistered marker a hard error, not a silent
  typo.
- **A proper test-double architecture** (`tests/fakes.py`): `FakeLLMClient`, `FakeDetector`,
  `FakeComplexityClassifier` all implement the same interface as their real counterparts, each
  independently configurable (fail after N calls, simulate blocking latency, return a scripted
  response) — this is textbook dependency-inversion for testability, letting 110 unit tests run in
  under 3 seconds with zero external services.
- **Tests that prove a *guarantee*, not just a *case***: the pattern used throughout — most
  visibly `test_quality_escalation_never_applies_to_sensitive_segments` and
  `test_sensitive_content_blocked_not_leaked_when_local_unavailable` — deliberately constructs the
  worst-case input (a sensitive segment given a maximally bad, could-plausibly-tempt-escalation
  local answer) and asserts the guarantee still holds, rather than testing only the inputs the
  author expected. This is the difference between "tests that exercise the code" and "tests that
  falsify a claim," and it's the harder, more valuable kind to write.
- **A sentinel-object idiom to disambiguate meaningful `None` from "not provided"**:
  `tests/unit/router/test_router.py`'s `_NOT_PROVIDED = object()` exists because `cloud_client=None`
  is a real, meaningful test input ("no cloud arm configured") that must be distinguishable from "the
  caller didn't pass this argument, use the default." A plain `None` default would have silently
  conflated the two — this is a genuinely subtle Python API-design trap, and recognizing it (found
  as a real bug, not designed in from the start — see §5) is a sign of real language fluency,
  applicable to any Python codebase and unrelated to ML: it's a known, general solution to Python's
  "optional argument with a meaningful null" problem.
- **Regression tests written *from* production-shaped bugs**, not invented cases: essentially
  every one of the eleven real findings in `DECISIONS.md` has a dedicated test named after the bug
  it prevents (e.g. `test_error_field_round_trips`, `test_mean_logprob_field_round_trips`) — the
  test suite is, in effect, an executable changelog of every mistake this project actually made.
- **Flakiness treated as a real risk to rule out, not assumed away**: the full suite was re-run 6+
  consecutive times specifically to catch nondeterministic failures (timing-sensitive circuit-
  breaker tests, async scheduling) before trusting the numbers — a discipline distinct from "the
  tests passed once."
- **Zero tests self-skip to fake a green build**: Ollama-dependent integration tests run for real
  against a live model rather than silently skipping when Ollama isn't reachable and still
  reporting "passed" — avoiding the specific, common anti-pattern where a CI badge says green while
  a whole test tier quietly never ran.

## 5. Debugging & root-cause methodology

**Eleven real findings this project surfaced were found by executing the system and investigating
with tools, never by guessing** — the specific investigative techniques used are themselves the
generalist skill, independent of what the bug happened to be about:

| Technique used | What it found |
|---|---|
| `curl` against a raw HTTP API, bypassing every abstraction layer | Confirmed Ollama's real `/api/generate` response shape (including `logprobs`) before writing any code against an assumption |
| `client.models.list()` queried against a real API key | A pinned Gemini model name had silently been deprecated for new users — found before it could fail in front of anyone else |
| `netstat -ano` + `tasklist` cross-referenced by PID | A stale backend process from an earlier dev session was still holding a port, silently serving pre-fix code while a *new* process failed to bind and nobody noticed the bind failure in the log until it was actually read |
| Reading a library's actual source behavior instead of its docs | `psutil.Process.cpu_percent()`'s delta baseline lives on the *object instance*, not the OS pid — recreating the Process object every sample (an initial, reasonable-looking fix) silently reset the baseline every time, producing a plausible-but-wrong "0% CPU" reading |
| Direct process-tree inspection | `python -m uvicorn` spawns a parent launcher *and* a separate worker child on this OS — monitoring only the root pid measured the idle parent while the real work happened in an unmonitored child |
| Reading a load test's own accuracy-checking logic against what it actually measured | The load test's own correctness check was scoped wrong (whole-response instead of per-segment), making a *correctly behaving* router look ~0% accurate — the bug was in the test oracle, not the system under test, and only careful reading (not re-running) found it |

The common thread: every one of these required **treating the system's actual observed behavior as
ground truth over an assumption**, whether the assumption was "the docs describe the real API,"
"this library call is idempotent," "the OS runs one process per command," or "the test I wrote is
checking the right thing." That instinct — verify with a tool, don't reason from memory — is a
core professional debugging skill with zero ML content.

## 6. Data persistence & storage engineering

- **SQLite chosen deliberately for the deployment shape it actually has** (single-instance, one
  writer), not as a placeholder for "a real database later" — and its limitation named explicitly
  and in advance: `PROGRESS.md` documents that scaling the API to multiple replicas (e.g. behind
  Kubernetes) would need the audit trail moved off SQLite first, since it isn't safe for concurrent
  multi-process writers without a shared, lock-aware setup. Knowing a technology's real limits
  *before* they become an incident is the difference between a design decision and a landmine.
- **WAL mode enabled explicitly** (`PRAGMA journal_mode=WAL`) specifically so a write never blocks
  concurrent reads — a real understanding of SQLite's locking model, not a default left untouched.
- **Async DB access via `aiosqlite`, not stdlib `sqlite3`**, specifically because a blocking DB
  call on every request would corrupt the very latency numbers the load test exists to measure
  honestly — the choice of library was driven by what the system needed to prove about itself.
- **Schema evolution handled the way a real production system has to**: new columns (`error`,
  `mean_logprob`) were added to an existing table over the project's life, each with a safe
  default and a round-trip test proving old rows and new rows both read back correctly.
- **A genuine data-governance pattern**: the audit trail stores `redacted_text`
  (`[REDACTED 11 chars: US_SSN]`), never the raw sensitive input — meaning the compliance log
  itself can never become a second copy of the exact data it exists to prove wasn't mishandled.
  This is a real pattern used in any regulated-data system (finance, healthcare), independent of
  what's generating the data.

## 7. Configuration management

- **Twelve-factor-style config**: a single `Settings` object (`config.py`, pydantic-settings),
  every tunable an environment variable with one consistent prefix (`HLP_`), nothing
  hardcoded/scattered through the codebase.
- **A real, non-obvious precedence bug found and documented**: pydantic-settings reads a `.env`
  file directly, regardless of the process's actual environment — meaning *unsetting* an env var
  does **not** suppress a value already set in `.env`; only an explicit override (even an empty
  string) takes precedence. This was found the hard way (a load test silently inherited real cloud
  credentials from `.env` and made real, unintended paid API calls) and fixed by understanding the
  library's actual precedence rules, not by trial and error — documented in
  `scripts/run_load_test.py` and `DECISIONS.md` so the exact fix pattern (`HLP_CLOUD_PROVIDER: ""`,
  not omitted) is preserved for the next person who hits it.
- **Loud, explicit logging of which mode a dependency is running in** (`main.py` logs a warning
  naming exactly which cloud client — stub or real — is active and why) specifically so simulated
  numbers can never be mistaken for real ones by someone skimming a log.

## 8. Containerization & deployment engineering

- **A real architectural tradeoff decision, not "containerize everything because Docker exists"**:
  explicitly chose to bridge the backend container to Ollama running natively on the host
  (`host.docker.internal`) rather than containerize the local model, after weighing GPU-passthrough
  complexity inside Docker Desktop's WSL2 backend against the near-zero cost of a host bridge —
  documented as a real fork with two other options considered and rejected (`DECISIONS.md`).
- **Build-context hygiene**: dependency manifests (`pyproject.toml`) copied before source code in
  the `Dockerfile` specifically for Docker layer-cache efficiency (a source change doesn't
  invalidate the expensive `pip install` layer); `.dockerignore` files on both the backend and
  frontend contexts excluding `.venv`, `node_modules`, `.env`, and test artifacts from ever
  entering a build context or image.
- **Container-to-container networking correctly reasoned about, not cargo-culted**: the frontend's
  dev-server proxy originally pointed at `127.0.0.1:8000`, which doesn't resolve between sibling
  containers — fixed by making the proxy target configurable (`VITE_BACKEND_URL`) and pointing it
  at the Compose service name (`http://backend:8000`) instead, understanding *why* localhost means
  something different inside a container network.
- **Cross-platform portability considered explicitly**: `extra_hosts:
  host.docker.internal:host-gateway` added specifically because that hostname resolves
  automatically on Docker Desktop (Windows/Mac) but not on native Linux Docker engines — a detail
  that would otherwise only surface as a confusing failure for a teammate on Linux.
- **A health check wired into the container itself** (`HEALTHCHECK` hitting `/health`), not just
  assumed from "the process is running."
- **Actually tested, not just built**: `docker build` succeeding is not evidence a multi-container
  system works — the stack was brought up for real, a genuine sensitive prompt was sent through the
  *containerized* backend and confirmed to reach the *host's* real local model (verified via the
  real ~8.7s inference latency, not a stub response), and the dashboard was checked in a real
  headless browser for console errors before calling it done.

## 9. Frontend engineering

- **A real component architecture**, not one monolithic file: `StatTile`, `CircuitBreakerBadge`,
  `DestinationBreakdownChart`, `LatencyChart`, `RecentActivityTable`, `PromptTester` are each
  small, single-purpose, independently reasoned-about components (`frontend/src/components/`).
- **Proper TypeScript usage**, not `any`-typed escape hatches: every API response shape has a
  matching interface, and state (`useState<SummaryStats | null>`) is typed to make the "data hasn't
  loaded yet" case a compile-time-checked branch, not a runtime surprise.
- **Right-sized state management**: hooks (`useState`, `useCallback`, `useEffect`) and nothing
  more — no Redux/Zustand/context-provider machinery pulled in for an app with a handful of
  screens' worth of state. Recognizing when a heavier tool would be pure overhead is itself a
  skill, not a gap.
- **Real accessibility/data-visualization engineering**, not default chart-library colors: a
  validated, colorblind-safe categorical palette (checked with a script, not eyeballed), light and
  dark mode both implemented and verified, direct labels instead of relying on color alone to
  convey identity.
- **Genuine browser-based verification**, not "it compiles so it must work": the dashboard was
  driven end-to-end with a real headless Chromium session (Playwright) multiple times across the
  project — checking for actual console errors and actual rendered output, in both light and dark
  mode, catching one real data-completeness bug (§5/§6) in the process that unit tests alone never
  would have surfaced.
- **An honest information-architecture decision**: when asked to show "the message returned," the
  per-segment answers are displayed *separately*, not concatenated into one string — because this
  router genuinely answers each split segment independently rather than reassembling one
  conversational reply, and presenting it as a single merged answer would misrepresent what the
  system actually does. Choosing accurate-but-slightly-more-complex UI over simple-but-misleading
  UI is a real product-engineering judgment call.

## 10. Security & compliance-minded engineering

- **Secure-by-construction routing**, covered in depth in §2 — the generalizable lesson is
  building a safety property into the *shape* of the code so it can't be disabled by a stray
  runtime flag, which is exactly the standard raised in security code review for anything handling
  regulated data (payment details, health records, credentials).
- **No secrets ever committed**: `.env` excluded via `.gitignore` from the start, `.env.example`
  provided as the onboarding template, verified explicitly before every commit this session
  (`git status` reviewed for anything suspicious before staging, per this project's own stated
  process discipline).
- **Redaction at the point of persistence**, not as an afterthought bolted onto reads (§6) — the
  raw sensitive text is never written to durable storage in the first place, which is a stronger
  guarantee than redacting on the way out.
- **A least-privilege mindset applied to guardrail failure modes**: every failure path was
  designed by asking "what's the safe direction to fail in," not just "how do I handle this
  exception" — a blocked segment is inconvenient; a leaked one is not recoverable, and the code
  treats those two outcomes with visibly different weight throughout.

## 11. Documentation, decision records & engineering communication

- **`DECISIONS.md` is a real Architecture Decision Record (ADR) log**, the same practice used at
  companies with mature engineering cultures — every non-trivial choice recorded with its
  reasoning, alternatives considered and rejected, and (critically) the actual measured outcome,
  not just the intention. This is a durable, hire-relevant artifact independent of the project's
  subject matter: it demonstrates the habit of writing decisions down instead of letting them live
  only in one person's head.
- **Honest reporting of negative results**, not just wins: `reports/quality_eval_baseline.md`
  documents a real 0-out-of-1 recall failure (a confidently-wrong answer the system's own
  confidence signal didn't catch) as prominently as any success metric, with a plain-language
  explanation of *why* it happened and what it does and doesn't mean for the feature. Reporting
  what doesn't work, clearly, is a rarer and more valuable communication skill than reporting what
  does.
- **Comments that justify *why*, explicitly avoided when they'd just restate *what***: the
  codebase's own stated convention (visible throughout `router/router.py`, `guardrails/*.py`) is to
  comment only where a hidden constraint or a subtle invariant would otherwise be invisible to a
  future reader — not to narrate obvious code.
- **A living, two-document system (`DECISIONS.md` + `PROGRESS.md`) built explicitly for session
  continuity** — designed so a different engineer (or the same one, much later) could pick the
  project back up with zero re-derived context, which is exactly the problem real onboarding
  documentation and runbooks solve at any company with more than one engineer or more than one
  workday between touches on a project.

## 12. Version control & process discipline

- **Every phase of this project is a real, pushed commit history** (`origin/main`), not an
  untracked working tree kept "for later" — commits are scoped to one coherent piece of work each,
  with messages that explain *why* a change was made, not just what changed.
- **Staged changes reviewed before every commit**, specifically to catch anything that shouldn't
  be there (a stray secret, an accidental debug artifact) before it becomes part of history —
  applied consistently, not just when explicitly reminded.
- **`.gitignore` maintained as a real safety mechanism**, covering virtual environments, node
  modules, local databases, build artifacts, and secrets from the start of the repository, not
  patched in reactively after something leaked.

## 13. Cost, resource engineering, and pragmatic judgment (knowing when *not* to build something)

Generalist engineering seniority shows up as much in what was deliberately **not** built as in what
was:

- **A cheap, in-process classifier chosen over a second LLM call**, specifically because the
  complexity/quality checks have to run on every request, inline, in low single-digit
  milliseconds — using an LLM call to decide whether to use an LLM call would have doubled the
  latency and cost the whole feature exists to reduce. Recognizing that "smarter tool" and "right
  tool" aren't the same thing is a real engineering-judgment skill.
- **Kubernetes explicitly scoped, costed, and declined** — not out of unfamiliarity, but after
  concluding that a shallow local-cluster deployment would mostly demonstrate "can translate
  `docker-compose.yml` into YAML" (low signal for real effort), while a genuinely valuable version
  (multi-replica backend with real horizontal-scaling numbers) has a real prerequisite (moving the
  audit trail off SQLite) that constitutes its own project — logged as a conscious deferral, not a
  gap. Knowing when a trendy technology is the *right* next step versus resume-padding is a mark of
  real seniority, not the absence of skill with the technology.
- **Real dollar-cost tracking treated as a first-class engineering constraint**, not an
  afterthought: every real paid-API run in this project has a documented, itemized real cost
  (`reports/gemini_validation.md`, `reports/escalation_validation.md`, the itemized total in
  `PROGRESS.md`) measured against an explicit authorized budget, with "minimize actual spend" taken
  as a real design constraint influencing validation-run sizing (12 calls, then 20, then 7 real
  escalations — never "run it until the budget runs out just because it was authorized").
- **A static, more "impressive-sounding" N-tier model router was explicitly scoped, evaluated for
  resume value against its added complexity, and rejected** in favor of the quality-escalation
  cascade — a real cost/benefit call made before writing code, not after discovering the simpler
  option was already built.

## 14. Performance engineering & load testing

- **A real load-testing harness built from scratch**, not a wrapper around a single benchmark
  number: `scripts/run_load_test.py` sweeps concurrency levels, measures p50/p95/p99 latency and
  real throughput (RPS), and separately measures *accuracy under load* (does the safety guarantee
  still hold when the system is saturated) — three distinct questions, each answered with its own
  measurement, not conflated into one "it works" claim.
- **A real performance regression root-caused to a specific, nameable mechanism**: throughput
  degrading past concurrency 100 was traced to Python's default thread-pool executor size
  (`min(32, os.cpu_count() + 4)` = 20 threads on this machine) saturating under CPU-bound Presidio
  inference — confirmed with a real measured peak CPU of 240% (more than two full cores), not
  inferred from the symptom alone.
- **CPU-bound vs. GPU-bound workloads correctly distinguished and explained**, not just measured
  side by side: the stub-cloud sweep's 76.2% mean CPU (Presidio, CPU-bound) versus the real local
  model sweep's 1.2% mean CPU (Qwen3 inference, GPU-bound) is presented as a real, informative
  *contrast between two different kinds of work*, not an unexplained discrepancy.
- **A real system's real breaking point measured and reported honestly**, including where it
  breaks: Ollama's own concurrency ceiling (clean at 1–2 sessions, degrading sharply by 4,
  saturated by 8) is presented as a genuine architectural limit of the serving layer, not smoothed
  over or hidden from the final numbers.

## 15. Cross-platform / OS-level systems knowledge

- **Windows-specific process-tree behavior understood and handled** (§5, §6): `python -m uvicorn`
  spawning a parent-plus-child process pair, and Windows port-binding failures being silent unless
  the process log is actually read, are both OS-level facts this project ran into and solved
  correctly rather than working around blindly.
- **Cross-shell tooling fluency**: this entire project was built across PowerShell and POSIX
  bash tooling on Windows, including package-manager-based installs (`winget`), PATH quirks across
  fresh shells, and Docker Desktop's WSL2-backed engine lifecycle (starting it, waiting for it to
  become ready, confirming via `docker info` before proceeding) — all real, unglamorous systems
  knowledge that a pure "I only write application code" background would not surface.

---

## Why this matters for a non-ML role

Every section above maps directly onto language that shows up in backend/platform/generalist SWE
job postings, independent of any AI/ML requirement:

| Job-posting language | Where it's demonstrated here |
|---|---|
| "Experience building resilient, fault-tolerant services" | §2 — circuit breakers, rate limiting, graceful degradation, two independent failure domains |
| "Strong debugging and root-cause analysis skills" | §5 — eleven real findings, each traced with a named tool/technique, not guessed |
| "Comfortable with async/concurrent programming" | §1 — a real event-loop-blocking bug found and fixed, semaphore-bounded concurrency, async locks |
| "API design experience" | §3 — dependency injection, backward-compatible schema evolution, observability/action separation |
| "Strong testing discipline / TDD-adjacent practices" | §4 — test pyramid, fakes architecture, guarantee-proving tests, flakiness ruled out by repetition |
| "Experience with containerization / Docker" | §8 — a real multi-service Compose deployment, tested end to end, with a documented architectural tradeoff |
| "Full-stack capability" | §9 — a typed, tested, accessible React/TypeScript frontend |
| "Security-conscious engineering" | §10 — secure-by-construction routing, no secrets committed, redaction at persistence time |
| "Clear technical communication / documentation" | §11 — a real ADR log, honest negative-result reporting |
| "Cost-consciousness / engineering judgment" | §13 — Kubernetes explicitly declined, a cheaper classifier chosen deliberately over an LLM call, real budget discipline |
| "Performance engineering / load testing experience" | §14 — a real load harness, a root-caused throughput regression, honestly reported breaking points |

The ML framing gets this project its resume bullets. The generalist engineering underneath it is
what would hold up in a systems-design interview, a code review at a company with no AI product at
all, or a debugging session on a service that has never touched a model in its life.
