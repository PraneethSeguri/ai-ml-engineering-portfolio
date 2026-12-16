# Milestone 25: RAG API Service (Production Hardening)

Wraps Milestone 19's imperative RAG pipeline *and* Milestone 21's LCEL RAG
chain behind one hardened HTTP API — rate limiting, request-size limits,
and structured JSON logging — the same production hardening Milestone 3's
classical-ML API got from Milestones 12 and 14, now applied to the RAG
side of this repo.

## What this is, in plain language

Milestone 19 built a real, working RAG pipeline and put a small Flask API
in front of it (`/health`, `/query`). But that API's own README said
plainly it was leaving out three things on purpose — no rate limiting, no
structured logging, no request-size limits — and pointed at this milestone
(25) as where that hardening would land. This project is that hardening,
delivered as its own API service rather than an edit to Milestone 19's
project (same "don't edit a finished milestone's files" discipline every
project in this repo has followed since Milestone 8):

- **Rate limiting** — a sliding-window limiter (Milestone 12's
  `RateLimiter`, imported unchanged) keyed per client IP. Exceeding the
  budget returns `429` with a `Retry-After` header; every `/query`
  response carries `X-RateLimit-Limit` / `X-RateLimit-Remaining` so a
  well-behaved client can back off before being throttled.
- **Request-size limits** — a hard ceiling on request body size
  (`MAX_CONTENT_LENGTH`), enforced by Flask/Werkzeug at the WSGI layer
  before the body is even fully read into memory. An oversized body gets
  `413`.
- **Structured JSON logging** — one JSON log line per request (Milestone
  14's `configure_logging`, imported unchanged), with a request ID echoed
  back as `X-Request-ID`. Crucially: **the raw question text and the
  generated answer are never logged.** A real RAG deployment answers
  questions over private or proprietary documents, so logging full request
  bodies the way a naive implementation would is a real anti-pattern —
  this is tested explicitly (`test_successful_query_emits_one_info_log
  _line_without_leaking_content`), not just documented.
- **Two engines behind one API** — the milestone is explicitly "wrap
  Milestone 19/21", not just Milestone 19. A `/query` request can select
  `"engine": "imperative"` (Milestone 19's hand-written `RagPipeline.ask`)
  or `"engine": "lcel"` (Milestone 21's `|`-piped LangChain-style chain),
  so both are reachable and directly comparable behind the exact same
  hardened surface.

## Why a new project instead of editing Milestones 19/21's files

Every milestone since 8 in this repo only *imports* earlier milestones'
modules, never edits them — the whole point is that Milestone 19's and
21's own test suites (82 tests between them) keep proving those pipelines
are still correct, completely independent of whatever this project does
to the API layer in front of them. `src/engine_access.py` does the
`sys.path` wiring (the same flat-module-name convention Milestones 19–24
already use) and re-exports exactly what this project needs: Milestone
19's `RagPipeline`, Milestone 21's `LangChainRagApp`/`build_default`,
Milestone 12's `RateLimiter`, and Milestone 14's `configure_logging`.

## Framework note (same substitution as Milestones 3 and 19)

This environment's Bash network access doesn't reach PyPI (`pip install`
is refused), so FastAPI — what the roadmap names for this milestone — is
still not installable. Checked again this session: `python3 -c "import
fastapi"` → `ModuleNotFoundError`. (`uvicorn` happens to already be
installed from some earlier environment setup, but it's an ASGI server
with nothing to serve without FastAPI or another ASGI app, so it isn't
used here either.) Flask and Pydantic are installed, so this service is
built on Flask with Pydantic request validation — a like-for-like
substitution, exactly as Milestones 3 and 19 already established, not a
reduced one. Flask's `test_client()` plays the role FastAPI's
`TestClient` would.

## Architecture

```mermaid
flowchart TD
    Client[HTTP client] -->|"POST /query<br/>{question, n_results, engine}"| RL

    subgraph "Milestone 25: hardened Flask API (src/app.py)"
        RL["Rate limiter check<br/>(Milestone 12 RateLimiter,<br/>keyed per client IP)"]
        RL -->|over budget| R429["429 + Retry-After"]
        RL -->|ok| SZ["Request-size check<br/>(Flask MAX_CONTENT_LENGTH)"]
        SZ -->|too large| R413["413"]
        SZ -->|ok| VAL["Pydantic validation<br/>(api_schemas.QueryRequest)"]
        VAL -->|invalid| R422["422 with field errors"]
        VAL -->|valid| ROUTE{engine field}
        ROUTE -->|imperative| ENG1["Milestone 19<br/>RagPipeline.ask()"]
        ROUTE -->|lcel| ENG2["Milestone 21<br/>LangChainRagApp.ask()<br/>(LCEL '|' chain)"]
        ENG1 --> LOG["Structured JSON log line<br/>(Milestone 14 configure_logging)<br/>-- metadata only, never raw text"]
        ENG2 --> LOG
        LOG --> RESP["200 JSON response<br/>+ X-Request-ID<br/>+ X-RateLimit-* headers"]
    end

    ENG1 -.imports unchanged.-> M19["Milestone 19/17/08<br/>vector store + extractive generator"]
    ENG2 -.imports unchanged.-> M21["Milestone 21/17/08<br/>same vector store + generator,<br/>composed as an LCEL chain"]

    R429 --> Client
    R413 --> Client
    R422 --> Client
    RESP --> Client
```

## Endpoints

- `GET /health` → `200 {"status": "ok", "engines": ["imperative", "lcel"]}`
  once both engines are built and the imperative one's index is populated;
  `503` otherwise. Deliberately exempt from rate limiting (a liveness
  check must always work).
- `POST /query` → body:
  ```json
  {"question": "What is overfitting?", "n_results": 3, "engine": "imperative"}
  ```
  `n_results` (1–10, default 3) and `engine` (`"imperative"` | `"lcel"`,
  default `"imperative"`) are both optional. Returns:
  ```json
  {
    "question": "...", "answer": "...", "sources": ["..."],
    "supporting_sentences": ["..."], "grounded": true, "engine": "imperative"
  }
  ```
  `400` on a non-JSON/empty body, `422` on a missing/blank/oversized
  question or an invalid `n_results`/`engine`, `429` on rate limit, `413`
  on an oversized body.

**Documented quirk:** Milestone 21's `LangChainRagApp` retrieves with a
`k` fixed at build time (its whole point of comparison is composition
style, not configurability), so `n_results` is accepted but silently
ignored when `engine="lcel"` — a caller switching engines to compare them
shouldn't have to also strip fields from the request. Asserted directly in
`tests/test_app.py::test_query_lcel_engine_ignores_n_results_without_erroring`.

## Implementation guide

### Running it

```bash
cd projects/14-rag-api-service
python3 -m pytest tests/ -v              # run the test suite
python3 scripts/run_rag_api_demo.py      # real end-to-end demo (see below)
python3 -c "from sys import path; path.insert(0, 'src'); from app import create_app; create_app().run(port=8002)"
```

Then, with the server running:
```bash
curl -s localhost:8002/health
curl -s -X POST localhost:8002/query -H 'Content-Type: application/json' \
  -d '{"question": "What is overfitting?", "engine": "lcel"}'
```

### Real test output

```
36 passed in 1.18s
```

36 tests across `tests/test_api_schemas.py` (validation: defaults, both
engines accepted, unknown engine rejected, blank/missing/oversized
question, `n_results` bounds) and `tests/test_app.py` (real end-to-end
Flask `test_client()` requests: health, both engines answering real
questions, every validation failure mode, rate-limit headers/429/retry-
after/per-IP isolation/window-sliding, the 413 size limit, and structured-
logging assertions that parse real emitted JSON and confirm the raw
question text never appears in it).

Repo-wide check after adding this project (`bash scripts/check.sh` from
the repo root): **all 14 projects' lint + tests green (605 total project
tests passing across the repo), secret scan clean.**

### Real demo output (`python3 scripts/run_rag_api_demo.py`)

```
=== Milestone 25: RAG API service demo ===
Questions answered per engine: 16
imperative: 16/16 grounded, 0.029s wall-clock
lcel:       16/16 grounded, 0.027s wall-clock

Rate limiting: sent 5 requests at budget 3
  real status codes: [200, 200, 200, 429, 429] (2 throttled)

Request-size limit: sent 2,000,000 bytes -> 413

Structured logging: 3 JSON log line(s), events=['engines_loaded', 'query_answered', 'request']
  raw question text leaked into logs: False
```

(Full numbers also written to `reports/api_demo_report.json`.) Both
engines answer all 16 of Milestone 17's hand-labeled eval questions as
grounded, through the real hardened endpoints — not a mocked call. The
rate limiter genuinely throttles the 4th and 5th request of a 5-request
burst against a 3-request budget. A 2 MB body against the default 1 MiB
ceiling is genuinely rejected with `413`. A question containing invented
"unreleased Q4 roadmap" text is sent through `/query` and confirmed byte-
for-byte absent from the emitted log stream.

### Key design decisions and trade-offs

1. **One Flask app, two engines, one request field** — rather than two
   separate services (`/imperative/query`, `/lcel/query`) or two separate
   processes. A single `engine` field keeps the hardening (rate limiting,
   logging, size limits) in exactly one place instead of duplicating it,
   and makes an apples-to-apples comparison a one-line change in the
   request body rather than pointing a client at a different host.
2. **`n_results` is accepted-but-ignored for `lcel`, not rejected** — the
   alternative (422 if `n_results` is set with `engine="lcel"`) would
   force every caller comparing engines to conditionally strip a field.
   Accepting it and documenting the no-op is the smaller surprise, and is
   asserted by a named test rather than left as an undocumented quirk.
3. **Logging is metadata-only, enforced by a schema of fields, not a
   redaction step** — the logger is never handed the question or answer
   string in the first place (see `_log_request`'s `extra={...}` dict in
   `app.py`); there's no "strip the sensitive field" logic to get wrong.
   This is the same decision Milestone 14 made for Milestone 3's API
   (never logging the 30 raw medical features), carried forward here for
   a different kind of sensitive payload (proprietary document content).
4. **Rate limiting is per-process, in-memory** (Milestone 12's
   `RateLimiter`, a Python object, not a shared Redis/Memcached store) —
   correct for this milestone's single-process local deployment, and
   explicitly *not* correct for a real multi-instance deployment behind a
   load balancer (each instance would track its own, looser, budget). This
   is the same documented limitation Milestone 12 already carries for
   Milestone 3's API; a real fix (a shared external store) is out of scope
   for a free/local/no-billing environment.
5. **Reused Milestone 12/14's middleware and logging modules by import,
   not by copy-paste** — `engine_access.py` imports `RateLimiter` and
   `configure_logging` directly from `01-classical-ml-pipeline/service/`.
   One bug fix or behavior change to either module benefits every API in
   this repo that uses it, instead of three independently-drifting copies.

## Interview prep

**Q: Milestone 19 already had a working `/query` endpoint. Why build a
second API instead of just adding rate limiting to that one?**
A: Milestone 19's own README explicitly scoped rate limiting, logging, and
size limits out, so it could stay focused on "is the pipeline itself
correct" without re-testing hardening concerns Milestone 12 and 14 already
proved on a different API. I kept that discipline — this project imports
Milestone 19's `RagPipeline` unchanged and adds the hardening in a new
layer, so Milestone 19's 39 tests keep verifying the pipeline is still
correct no matter what I do to the API in front of it.

**Q: How does your rate limiter actually work, and what's its real
weakness?**
A: It's a sliding-window counter per client IP — every request's
timestamp is kept in a deque, and a request is only allowed if fewer than
`max_requests` timestamps fall in the trailing `window_seconds`. That
avoids the classic fixed-window bug where a client can send two full
bursts back-to-back across a window boundary. The real weakness is that
it's in-process memory: if I ran this behind a load balancer with three
instances, each one enforces its own budget independently, so the
*effective* limit a client experiences is roughly 3x what I configured.
Fixing that for real needs a shared store like Redis, which I didn't stand
up here since this environment has no free, local option for it beyond
what I already built for Milestone 24's cache.

**Q: Why log structured JSON instead of just printing to the console?**
A: Because a real deployment ships logs to an aggregator — CloudWatch
Logs, GCP Cloud Logging, an ELK stack — and those tools parse one JSON
object per line, not free-text. I reused Milestone 14's `JSONFormatter`
rather than rebuild it, and the one rule I actually test for, not just
document, is that the request/answer text itself never ends up in a log
line — logging a user's literal question in a system that might index
confidential documents is a real production mistake, and I wrote a test
(`..._without_leaking_content`) that fails if a future change
accidentally logs it.

**Q: Why expose both an "imperative" and an "lcel" engine instead of
picking one?**
A: Milestone 21 built the LCEL version specifically to compare composition
styles against Milestone 19's hand-written one — same retriever, same
generator, same corpus, different control flow. If this API only exposed
one of them, that comparison would stop being reachable over HTTP. Putting
both behind one `engine` field means a caller — or my own demo script —
can hit the identical question against both and compare real grounded/
ungrounded outcomes and timing side by side.

**Q: What would you change before putting this in front of real traffic?**
A: Three things, in order of priority: (1) move the rate limiter to a
shared store (Redis) so the limit is enforced correctly across multiple
instances; (2) add authentication — right now anyone who can reach the
service can call `/query`, and the only throttle is per-IP, which is easy
to defeat with rotating IPs; (3) swap the extractive generator for a real
hosted LLM call behind the same `LangChainRagApp`/`RagPipeline` interfaces
— nothing about the API layer would need to change, since both engines
already return the same `{question, answer, sources, ...}` shape
regardless of what's actually generating `answer`.

**Q: Your API returns both engines' answers through the same JSON shape.
How did you make that work given they're built so differently?**
A: I normalized at the boundary instead of trying to make the two
internal classes share an interface. `_ask_imperative` and `_ask_lcel` in
`app.py` are two small adapter functions that each take their engine's
native return type (`RagPipeline`'s `RagAnswer` dataclass vs.
`LangChainRagApp.ask()`'s plain dict) and produce the same
`{question, answer, sources, supporting_sentences, grounded, engine}`
dict. That kept both Milestone 19 and 21's own return types completely
untouched — the normalization lives entirely in this new project.

## Blockers

None. FastAPI remains uninstallable in this offline environment (checked
again this session), documented and substituted with Flask + Pydantic per
this repo's established pattern (Milestones 3, 19).
