# Milestone 44 — Load/Stress Test of the Agent API

## What this is, in plain language

Milestone 40 built a real web API for an AI agent (it answers calculator
questions and knowledge-base questions, and remembers context across a
conversation). Building an API is one thing; knowing **how it behaves when
many people hit it at once** is a different, equally real engineering
question — and the kind of question every "is this production-ready?"
conversation eventually asks.

This project answers it honestly, with real measurements instead of
guesses:

- It spins up the **real** Milestone 40 Flask app on a **real** local
  network port (not Flask's test client, which never touches a socket).
- It then fires **real concurrent HTTP requests** at it — 1, 5, 10, 25, and
  50 "virtual users" at a time — using real Python threads and the
  `requests` library, the same way a real load-testing tool (e.g. `k6`,
  `wrk`, `locust`) would.
- It records the real latency of every single request and reduces that
  into percentiles (p50/p90/p95/p99) and throughput (requests/second) —
  the standard vocabulary for describing API performance.
- It also deliberately tests what happens when traffic **exceeds** the
  API's built-in rate limit, and confirms the real HTTP 429 responses
  Milestone 40 is supposed to produce actually show up under a real burst.

No number in `reports/load_test_report.json` is invented, extrapolated, or
estimated — every one of them came out of a real HTTP response.

## Architecture

```mermaid
flowchart TB
    subgraph Harness["Milestone 44 load-test harness (this project)"]
        RLT["scripts/run_load_test.py\n(the real benchmark script)"]
        LG["load_generator.py\nThreadPoolExecutor of N real workers,\neach a real requests.Session"]
        SC["scenarios.py\nrealistic workloads: health check,\ncalculator chat, RAG chat, mixed chat"]
        MET["metrics.py\npure percentile/throughput math\n(no network, no threads)"]
        LS["live_server.py\nLiveServer: real Werkzeug dev server\non a real localhost TCP port"]
        RLT --> LG
        LG --> SC
        LG --> MET
        RLT --> LS
    end

    subgraph RealAPI["Milestone 40's real, unmodified agent API"]
        APP["agent_api_app.py\nFlask app: /health, /sessions,\n/sessions/id/messages"]
        RL["RateLimiter\n(sliding window, real 429s)"]
        SS["SessionStore\n(per-session TracedConversationalAgent)"]
        CALC["CalculatorTool\n(Milestone 32)"]
        RAG["RagQueryTool\nwraps the real Milestone 25\nRAG pipeline"]
        APP --> RL
        APP --> SS
        SS --> CALC
        SS --> RAG
    end

    LS -- "binds + serves" --> APP
    SC -- "real HTTP over a real socket" --> APP
    RLT -- "writes" --> REPORT["reports/load_test_report.json"]
```

## What was built

- **`src/live_server.py`** — `LiveServer`, a context manager that builds
  the real `agent_api_app.create_app()` and serves it with Werkzeug's real
  `make_server(..., threaded=True)` on a real, freshly-allocated localhost
  TCP port in a background thread. This is the one piece of plumbing every
  other module needs: without it, "load testing" the Flask `test_client()`
  would only measure Python call overhead in one thread, not real
  HTTP/socket/concurrency behavior.
- **`src/load_generator.py`** — `run_load_test()`, a real
  `ThreadPoolExecutor`-based concurrent HTTP driver. Each of the
  `concurrency` workers runs its own `requests.Session` (so TCP
  connections are reused per worker, like a real client) through
  `iterations_per_worker` back-to-back iterations of a given workload.
  Wall-clock time is measured around the *entire* run so throughput
  reflects genuine overlap between workers.
- **`src/metrics.py`** — `percentile()` (dependency-free nearest-rank
  percentile, the same method tools like `wrk`/`k6` use) and `aggregate()`
  (reduces a batch of real per-request outcomes into one `LoadTestResult`:
  counts, status-code breakdown, latency percentiles, throughput, error
  rate). Kept free of any networking/threading code specifically so its
  arithmetic can be unit-tested against known, hand-computed inputs.
- **`src/scenarios.py`** — four realistic workloads built on the real API's
  actual session-based contract (create a session, then send a few
  turns): a pure health-check baseline, a calculator conversation, a
  knowledge-base (RAG) conversation, and a mixed conversation.
- **`scripts/run_load_test.py`** — the real benchmark: builds the real
  tools once (including the real Milestone 25 RAG pipeline), sweeps all
  four scenarios across five concurrency levels, then runs a dedicated
  burst scenario against the API's real default rate limit
  (60 requests / 60 seconds). Writes `reports/load_test_report.json`.

## How to run it

```bash
cd projects/33-agent-api-load-test
python3 -m pytest tests/ -v          # correctness tests (see below)
python3 scripts/run_load_test.py     # the real benchmark (~15-20s)
```

The benchmark prints a running summary and writes the full structured
report to `reports/load_test_report.json`.

## Real, measured results

From the benchmark run in this repo (`reports/load_test_report.json`),
Python 3.13, single container, no external network — your own numbers
will vary by hardware, but the *shape* of these curves is the point:

| Workload | Concurrency | Throughput (req/s) | p50 latency | p99 latency | Errors |
|---|---|---|---|---|---|
| health_check | 1 | 285 | 1.8 ms | 7.1 ms | 0 |
| health_check | 50 | 566 | 68.6 ms | 88.2 ms | 0 |
| calculator_conversation | 1 | 424 | 2.2 ms | 3.0 ms | 0 |
| calculator_conversation | 50 | 428 | 114.0 ms | 129.9 ms | 0 |
| rag_conversation | 1 | 302 | 2.5 ms | 5.7 ms | 0 |
| rag_conversation | 50 | 401 | 118.1 ms | 235.7 ms | 0 |
| mixed_conversation | 1 | 471 | 2.0 ms | 2.8 ms | 0 |
| mixed_conversation | 50 | 421 | 110.4 ms | 166.0 ms | 0 |

**Honest findings, not just numbers:**

- **Throughput plateaus, it doesn't keep climbing.** Every workload's
  requests/second levels off somewhere in the 400-600 rps range once
  concurrency passes ~10-25, rather than scaling linearly with
  concurrency. This is the expected, correct signature of Werkzeug's
  single-process **development** server (explicitly documented by
  Werkzeug itself as not meant for production traffic) — it's real
  evidence for a real, well-known limitation, not a bug in this harness.
  A production deployment of this same Flask app behind a real WSGI
  server (gunicorn/uWSGI with multiple workers) would be expected to push
  that ceiling meaningfully higher; that's exactly the kind of
  before/after comparison this benchmark now makes possible to run.
- **p99 latency grows roughly linearly with concurrency** once past the
  throughput plateau (e.g. `rag_conversation` p99 goes from 5.7ms at
  concurrency 1 to 235.7ms at concurrency 50) — consistent with requests
  queuing for the server's limited number of real worker threads rather
  than being rejected or timing out. **Zero requests failed** at any
  concurrency level in the main sweep (rate limit set generously high
  there specifically so this sweep measures compute/HTTP capacity, not
  the rate limiter).
- **RAG conversations are consistently the most expensive**, with p99
  latency noticeably higher than the calculator-only workload at every
  concurrency level above 1 (e.g. 235.7ms vs. 129.9ms at concurrency 50)
  — real evidence that the RAG tool call (real retrieval + real answer
  generation) is the heavier code path, as expected, versus the
  closed-form arithmetic evaluator.
- **The rate limiter works correctly under real burst load**: a burst of
  100 real requests against the API's actual default limit of 60
  requests/60s produced **exactly 60 successes and 40 real HTTP 429
  responses** — not a crash, not a hang, not silently-dropped requests.

## Design decisions and trade-offs

- **A real socket, not `test_client()`.** This was the central design
  choice. Flask's `test_client()` (used by every other API milestone's
  tests in this repo, by design — see Milestone 40's own `test_app.py`
  docstring) calls the WSGI app directly in the calling thread with no
  real socket. That's exactly right for correctness tests, but it cannot
  answer *this* milestone's question (real concurrent-request behavior),
  because there's no real OS-level connection handling to measure.
  `LiveServer` exists specifically to bridge that gap without touching
  Milestone 40's code at all.
- **`metrics.py` has zero network/threading dependencies.** A load test's
  own measured numbers are inherently noisy (they depend on the machine,
  the moment, background load) and can never be used to verify that the
  *percentile math itself* is correct. Keeping `percentile()`/`aggregate()`
  pure and dependency-free means `tests/test_metrics.py` can assert exact,
  hand-computed expected values — the thing a flaky, timing-based test
  never could.
- **A genuine concurrency-proof test against a throwaway sleep app.** The
  real agent API answers in a few milliseconds — too fast to reliably
  distinguish "ran concurrently" from "ran sequentially but fast" against
  normal OS scheduling jitter. `test_load_generator_concurrency.py` proves
  `run_load_test()` achieves real concurrency (not a misleading average)
  against a tiny Flask app with a known, injected `time.sleep()`, where
  the 10x+ gap between serial and concurrent wall-clock time is
  unambiguous.
- **High rate limit for the main sweep, the real default for a dedicated
  scenario.** Measuring "how fast can this API go" and "does the rate
  limiter correctly reject excess traffic" are two different questions
  that would corrupt each other's numbers if run together (hitting the
  real 60/60s default during a 50-concurrency throughput sweep would
  mostly measure 429 rejection speed, not real agent/tool throughput).
  They're kept as separate, clearly labeled sections of the same report.
- **`iterations_per_worker` fixed at 4 across all concurrency levels.**
  Total request volume therefore scales with concurrency
  (`concurrency * iterations_per_worker * calls_per_scenario`), which is
  deliberate: a fixed *total* request count across concurrency levels
  would mean each worker does less work as concurrency rises, confounding
  "more concurrent users" with "less total work per run."
- **No `locust` or other third-party load-testing framework.** Not
  available in this environment's offline network allowlist (consistent
  with every prior milestone's framework-substitution notes in this
  repo); `ThreadPoolExecutor` + `requests` is a real, standard, if
  lower-level, substitute that this project owns and tests end to end.

## Tests

`python3 -m pytest tests/ -v` — 30/30 passing:

- `test_metrics.py` (18 tests) — pure, deterministic percentile and
  aggregation math against hand-computed expected values; no HTTP, no
  threads, no real server.
- `test_load_generator_concurrency.py` (3 tests) — proves real concurrency
  against a throwaway sleep app: 20 concurrent 0.2s requests finish in
  roughly one 0.2s window (not 4s), the sequential control case genuinely
  takes ~4s, and raising concurrency measurably raises throughput.
- `test_live_server.py` (4 tests) — `LiveServer` really binds a socket,
  serves real HTTP, supports two independent live servers at once, really
  shuts its thread down (proven by a real subsequent connection attempt
  failing), and really passes configuration (e.g. rate limit) through to
  the real `create_app()`.
- `test_load_generator_live_agent.py` (6 tests) — every scenario against
  the real, unmodified Milestone 40 app produces internally-consistent
  request counts and sane latency orderings (`p50 <= p99 <= max`); the
  calculator and RAG workloads are proven to route through different real
  tools; and a real burst beyond a deliberately low rate limit is proven
  to produce real HTTP 429 responses, correctly counted as failures.

Repo-wide: `python3 scripts/ci_check.py` — 33 projects, all green (lint
clean, secret scan clean).

## Interview prep

**Q1: Why not just use Flask's `test_client()` for the load test, since
every other API milestone in this repo already uses it?**
A: `test_client()` calls the WSGI app directly inside the calling Python
process — no socket, no real HTTP parsing, no real OS-level connection
handling. That's the right tool for correctness tests, because it's fast
and deterministic. But a load test's whole point is to measure what
happens under real concurrent network load, and `test_client()` doesn't
have any of that to measure — running "concurrent" calls through it mostly
measures Python's own GIL/thread-scheduling behavior, not the API. So I
built `LiveServer`, a thin wrapper that serves the exact same, unmodified
Flask app through Werkzeug's real dev server on a real localhost port, and
drove it with a real `requests`-based client.

**Q2: Your throughput numbers plateau around 400-600 req/s rather than
climbing with concurrency. Is that a bug?**
A: No — and proving that distinction was actually one of the more useful
parts of this milestone. I confirmed it's the expected behavior of
Werkzeug's development server, which is explicitly documented as
single-process and not meant for production load. The signature matches
that exactly: throughput plateaus while p99 latency keeps climbing
roughly linearly with concurrency, which is what you'd expect from
requests queuing behind a limited pool of real worker threads rather than
being dropped or erroring. I called this out explicitly in the README
instead of only reporting the raw numbers, because the honest
interpretation matters more than the number by itself — and it points
directly at the next real step (benchmark the same app behind a
production WSGI server).

**Q3: How did you make sure your load generator actually achieves real
concurrency, instead of just reporting a flattering average over
sequential calls?**
A: I didn't trust the real agent API's own latency for this, because a
few milliseconds is too fast to reliably tell "ran in parallel" apart from
"ran sequentially but fast" given normal scheduling noise. Instead I wrote
a dedicated test against a throwaway Flask app with one endpoint that
sleeps a known, fixed duration. Twenty concurrent requests against a
0.2-second endpoint have to finish in roughly one 0.2-second window if
they're genuinely parallel, versus roughly four seconds if they're
secretly serialized — that's a 20x gap, which makes the test robust
against normal machine noise, not just a "looks about right" eyeball
check.

**Q4: Why separate the "how fast can this go" sweep from the rate-limit
test, instead of just running everything against the API's real default
limits?**
A: Because they answer different questions and would otherwise corrupt
each other's numbers. If I ran the 50-concurrency throughput sweep against
the real default of 60 requests/60 seconds, most of those requests would
just get rejected with 429s almost immediately — I'd mostly be measuring
"how fast can this API say no," not its real compute capacity. So the
main sweep uses a generously high limit specifically to measure real
agent/tool throughput, and I run a separate, clearly labeled scenario at
the real default limit specifically to prove the rate limiter itself
behaves correctly under a real burst — which it does: exactly 60 of 100
requests succeeded, 40 got real 429s, nothing crashed or hung.

**Q5: What would you change before trusting these specific numbers for a
real capacity-planning decision?**
A: Several things, and I'd say so plainly rather than overselling a local
benchmark. First, run it against a real production WSGI server
(gunicorn/uWSGI, multiple workers) instead of Werkzeug's dev server, since
that's almost certainly the actual ceiling I measured here. Second, run it
on dedicated hardware rather than a shared container, and for longer than
a few seconds per data point, to rule out noisy-neighbor effects and warm
up any caches fairly. Third, I'd want the RAG corpus to be closer to
production scale — this repo's indexed corpus is five documents, and
retrieval cost over a much larger index could look very different. This
benchmark answers "does this code path behave correctly and roughly how
does it scale," which is exactly what's useful at this stage of a
portfolio project; it isn't a substitute for a real staging-environment
load test before a real launch.

**Q6: Your `metrics.py` module has no tests that run against the real
server. Isn't that a gap?**
A: No — that's deliberate, and I think it's actually the right call. A
real load-test run is inherently noisy: timings depend on the machine,
background load, and the moment it ran, so you can never use it to verify
that percentile or throughput *arithmetic* is correct — a bug there could
easily hide inside normal-looking noisy numbers. So I kept `metrics.py`
completely free of network and threading code and tested it separately
against small, hand-computed inputs where I know the exact expected
answer (e.g. "these 10 latencies with this wall-clock time must produce
exactly this p50 and exactly this throughput"). The real server is tested
separately for the things that actually need a real server: that the
right number of requests happened, that they succeeded or failed for the
right reasons, and that latency orderings are internally consistent.
