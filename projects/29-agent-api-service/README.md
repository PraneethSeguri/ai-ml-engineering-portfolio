# Milestone 40 — API layer for the Phase 3 agent (session-based, hardened Flask API)

## What this is, in plain language

Every agent built in Phase 3 (Milestones 31-39) is a Python object you call
from inside a script. That's fine for testing, but nobody deploys an AI
agent as "a Python object someone imports" -- a real product calls it over
HTTP, the same way Milestone 25 wrapped the Phase 2 RAG pipeline in a Flask
API instead of leaving it as a Python-only `RagPipeline` class. This
milestone does the equivalent thing for the agent: it puts a real,
hardened, tested web API in front of Milestone 37's conversational agent
(the one that remembers "that"/"it" across turns) and Milestone 38's
tracing layer (the one that records exactly which tool was called, with
what arguments, and what came back), so a client anywhere can:

1. `POST /sessions` to start a brand-new conversation,
2. `POST /sessions/<id>/messages` once per turn, getting back both the
   agent's reply *and* a structured trace of what it actually did to
   produce that reply, and
3. `GET /sessions/<id>` at any point to see the full conversation history
   and what the agent currently remembers.

Because a real API serves many users at once, this had to actually solve a
problem no earlier milestone faced: Milestone 37's `ConversationalAgent`
and Milestone 38's `ObservableAgent` were each built assuming *one*
conversation. This project's own new code --
`TracedConversationalAgent`/`SessionStore` -- gives *every session its own*
conversational memory and trace, while still building the expensive part
(Milestone 20's `RagQueryTool`, which builds the real Milestone 25 RAG
pipeline) exactly once per process and sharing it across every session, the
same way a real production service would share one loaded model across
many users' requests.

## Architecture

```mermaid
flowchart TD
    CLIENT["HTTP client"]

    subgraph API["Milestone 40 (this project) — Flask API"]
        direction TB
        HEALTH["GET /health"]
        CREATE["POST /sessions"]
        GET["GET /sessions/&lt;id&gt;"]
        DEL["DELETE /sessions/&lt;id&gt;"]
        MSG["POST /sessions/&lt;id&gt;/messages"]
        RL["RateLimiter<br/>(Milestone 12, unchanged)"]
        LOG["structured JSON logger<br/>(Milestone 14, unchanged)"]
        STORE[("SessionStore<br/>session_id -> TracedConversationalAgent")]
    end

    subgraph PERTURN["Per session — built once by SessionStore.create()"]
        direction TB
        TRACER[("Tracer<br/>append-only trace events")]
        TT1["TracedTool(CalculatorTool)"]
        TT2["TracedTool(RagQueryTool)"]
        PA["PlanningAgent<br/>(Milestone 36, unchanged)"]
        CA["ConversationalAgent<br/>(Milestone 37, unchanged)<br/>+ its own ConversationMemory"]
    end

    subgraph SHARED["Process-wide — built once at startup"]
        direction TB
        CALC["CalculatorTool()"]
        RAG["RagQueryTool()<br/>(builds the real Milestone 25<br/>RAG pipeline once)"]
    end

    CLIENT -->|"JSON over HTTP"| HEALTH & CREATE & GET & DEL & MSG
    CREATE --> RL
    MSG --> RL
    MSG --> STORE
    STORE -->|"one TracedConversationalAgent<br/>per session_id"| CA
    CA --> PA
    PA -->|"tool.call(args)"| TT1 & TT2
    TT1 -.->|"wraps (shared)"| CALC
    TT2 -.->|"wraps (shared)"| RAG
    TT1 & TT2 -->|"live tool_call event"| TRACER
    TRACER -->|"this turn's trace slice"| MSG
    MSG -->|"{turn, trace}"| LOG
    LOG --> CLIENT
```

The key design decision, worth stating plainly: **no agent, graph, tool, or
memory code from Milestones 31-38 was changed.** Two existing, documented
seams were chained together instead: `build_default_planning_agent(tools,
max_retries)` (Milestone 36) accepts caller-supplied tools, and
`ConversationalAgent(planning_agent=...)` (Milestone 37) accepts a
caller-supplied `PlanningAgent`. `TracedConversationalAgent` wraps tools in
`TracedTool` (Milestone 38) and threads them through both seams, so every
session gets a fully independent `ConversationMemory` *and* `Tracer`
without a single line of Milestones 31-38 being touched.

## Implementation guide

### Running it

```bash
cd projects/29-agent-api-service
python3 src/agent_api_app.py          # serves on http://127.0.0.1:8003
```

```bash
# Start a session
curl -s -X POST http://127.0.0.1:8003/sessions
# {"session_id": "..."}

# Send a message
curl -s -X POST http://127.0.0.1:8003/sessions/<id>/messages \
     -H 'Content-Type: application/json' \
     -d '{"message": "what is 12 + 8"}'

# Follow up, using the conversation's memory
curl -s -X POST http://127.0.0.1:8003/sessions/<id>/messages \
     -H 'Content-Type: application/json' \
     -d '{"message": "multiply that by 3"}'

# See the full history + current memory
curl -s http://127.0.0.1:8003/sessions/<id>
```

### Running the tests

```bash
cd projects/29-agent-api-service
python3 -m pytest tests/ -v
```

### Running the demo script

```bash
cd projects/29-agent-api-service
python3 scripts/run_agent_api_demo.py
```

Writes a full real-request/real-response trace to
`reports/agent_api_demo_report.json`.

### Key design decisions and trade-offs

- **Framework: Flask + Pydantic, not FastAPI.** Checked again this
  session: `import fastapi` still raises `ModuleNotFoundError` and this
  environment has no PyPI access to install it. Same substitution every
  API milestone in this repo (3, 19, 25) has made, for the same reason.
- **Session-based, not stateless.** Milestone 25's RAG API is stateless by
  design (one question, one answer). This agent has conversational memory
  (Milestone 37), which only makes sense across multiple requests, so this
  API introduces the session concept Milestone 25 never needed:
  `POST /sessions` creates state, every later request references it by ID.
- **Shared tools, per-session agents.** `RagQueryTool` builds the entire
  Milestone 25 RAG pipeline (vector index + generator) in its constructor
  -- real, measured cost (~tens of milliseconds, not free). Building it
  once per *session* instead of once per *process* would make a 1,000-user
  service rebuild the whole RAG pipeline 1,000 times for no reason. This
  project's `agent_api_app.py` builds `CalculatorTool`/`RagQueryTool` once
  at `create_app()` time and threads the *same* instances into every
  session's `TracedConversationalAgent` -- only the lightweight per-session
  parts (`Tracer`, `TracedTool` wrappers, the `PlanningAgent`/
  `ConversationalAgent` wiring, none of which do real I/O) are rebuilt per
  session.
- **In-process session store, documented as such.** `SessionStore` is a
  plain dict behind a lock -- it does not survive a process restart and is
  not shared across multiple server processes. This is an explicit,
  intentional scope limit for a portfolio milestone, not an oversight; see
  "Known limitations" below for what a production version would need.
- **The trace never logs raw conversation content.** Following Milestone
  14/25's own logging principle, `agent_api_app.py`'s structured request
  log records metadata only (`tool_name`, `reply_length`,
  `trace_event_count`, `was_reference_resolved`) -- never the user's
  message text or the agent's reply. `tests/test_agent_api_app.py::
  test_structured_logs_never_contain_the_raw_message_or_reply_text` proves
  this directly, with a canary string planted in a real request and
  asserted absent from the real log output.
- **Hardened exactly like Milestone 25.** Sliding-window rate limiting
  (Milestone 12's `RateLimiter`, unchanged), a request-size ceiling
  (Werkzeug's `MAX_CONTENT_LENGTH`), and structured JSON request logging
  (Milestone 14's `configure_logging`, unchanged) are all reused verbatim,
  applied to the new session-based routes instead of Milestone 25's
  stateless `/query`.
- **Module-naming collision, found and fixed this milestone.** This
  project's dependency chain (via Milestones 26 -> 25 -> 24 -> ... -> 20)
  reaches modules in Milestone 20 named `agent_access.py`, and Milestone
  14's RAG API module is named `app.py` with a schema module named
  `api_schemas.py`. This repo's cross-project imports are flat
  module-name `sys.path` inserts (see `conversational_api_access.py`'s own
  docstring) -- Python caches imported modules by bare name *process-wide*,
  so a second file sharing one of those exact names anywhere in the import
  graph silently shadows the first one already in `sys.modules`,
  regardless of `sys.path` order. This surfaced as a real,
  reproducible `ImportError` while building this project (see git history
  for the exact traceback) and was fixed by giving every new module in
  this project a name no other project in the repo uses:
  `conversational_api_access.py` (not `agent_access.py`),
  `agent_api_app.py` (not `app.py`), `agent_api_schemas.py` (not
  `api_schemas.py`). Documented here because it's a real, non-obvious
  trap of this repo's own import convention that a future milestone could
  hit again.

### Known limitations (documented, not fixed, out of this milestone's scope)

- **Sessions are in-process, single-process, and unbounded.** No
  persistence across a restart, no sharing across multiple server
  processes, and no automatic expiry of idle sessions (a long-running
  deployment would eventually accumulate memory for abandoned sessions).
  A production version would move `SessionStore`'s backing dict to a
  shared store (Redis, a database row per session) -- the `create()`/
  `get()`/`delete()`/`list_ids()` interface is already narrow enough that
  no caller code would need to change.
- **Inherits Milestone 31/32's pre-existing router gap, unchanged.**
  Reported honestly rather than hidden: a question like "What is a vector
  database?" does not route to the knowledge-base tool through the
  unmodified Milestone 31/32 keyword router (a pre-existing gap first
  documented in Milestone 37's own README) -- it falls through to a
  direct "I can't help with that" reply instead of calling
  `query_knowledge_base`. This project reuses that router completely
  unchanged, so the same gap exists here. `scripts/run_agent_api_demo.py`
  documents this directly rather than picking a question that happens to
  avoid it by accident.

## Interview prep

**Q: Why does this API need the concept of a "session" when Milestone 25's RAG API didn't?**
A: Milestone 25's RAG pipeline is stateless -- every question is answered
independently, so one request maps cleanly to one response. This agent has
conversational memory (Milestone 37's "that"/"it" resolution), and memory
only makes sense if it persists *between* requests. HTTP itself is
stateless, so the server has to hold that state somewhere between calls --
a session ID is the standard way to let a client say "this request belongs
to the same conversation as my last one" without the server guessing from
the request body alone.

**Q: `RagQueryTool` is expensive to build. How did you avoid rebuilding it for every session?**
A: I split what's shared from what's per-session. The tool instances
(`CalculatorTool`, `RagQueryTool`) are built exactly once, at
`create_app()` time, and held in process memory. What `SessionStore.create()`
builds per session is only the lightweight wiring around those shared
tools -- a fresh `Tracer`, a `TracedTool` wrapper per tool (just a thin
pass-through object), and the `PlanningAgent`/`ConversationalAgent`
construction, none of which does real I/O or re-indexes anything. That's
the same instinct as sharing one loaded ML model across many requests in a
production inference service, instead of reloading it per request.

**Q: How do you know tracing doesn't change what the agent actually does?**
A: Parity tests. `tests/test_traced_conversational_agent.py`'s
`TestParityWithConversationalAgent` builds a `TracedConversationalAgent`
and a plain, untraced `ConversationalAgent` from the *same* underlying
tools, sends them identical message sequences, and asserts their replies,
resolved messages, and extracted memory values match exactly -- including
across a multi-turn "that" reference. If tracing ever changed behavior,
these tests would catch it immediately; they're the same discipline
Milestone 38's `ObservableAgent` parity test used one layer down.

**Q: Walk me through what happens end-to-end when a client sends a follow-up message like "multiply that by 2."**
A: The request hits `POST /sessions/<id>/messages`, gets rate-limited and
size-checked, then Pydantic validates the body against
`SendMessageRequest`. `SessionStore.get()` looks up that session's
`TracedConversationalAgent`. Inside it, `ConversationalAgent.send()` (from
Milestone 37, untouched) sees the "that" reference, resolves it against
`ConversationMemory.last_numeric_result` from the previous turn, and hands
the rewritten message (e.g. `"(8.0) * (2)"`) to the session's
`PlanningAgent`. The planner routes it to the `TracedTool`-wrapped
`CalculatorTool`, which records one `tool_call` trace event before
returning the real result. The API serializes both the `ConversationTurn`
and that turn's trace slice into the JSON response, and logs one
structured line -- tool name and reply length only, never the message
text.

**Q: What would you change before putting this in front of real traffic?**
A: Three things, in priority order: move `SessionStore` to a shared,
persistent backend (Redis or a database) so sessions survive a restart and
work across multiple server processes; add session expiry so abandoned
conversations don't leak memory indefinitely; and fix the pre-existing
router gap this project inherited (some valid in-domain questions
currently fall through to "I can't help with that" because the keyword
router in Milestone 31/32 doesn't recognize their exact phrasing) --
probably by swapping that deterministic router for a real LLM's
function-calling output once one is reachable from this environment.

**Q: Why keep the raw user message out of the structured logs, when it would make debugging easier?**
A: Because a RAG/agent service answers questions over private or
proprietary context by design -- logging every message and reply would
turn the log aggregation system into an unintentional second copy of every
conversation anyone has ever had with it, with none of the access controls
or retention policy a real conversation store would need. Milestone 14
made this same call for the RAG API's query/answer text, and I kept it
here. Debuggability doesn't disappear -- it moves into the structured
trace (`tool_name`, arguments, timing, success/failure), which captures
*what the agent did* without capturing *what was said*.

**Q: You found a module-naming collision bug while building this. How did you debug it?**
A: The traceback itself was the clue -- `ImportError: cannot import name
'create_app' from 'app'` pointed at a file deep in Milestone 20's own
source, even though my code never imported `app` from there directly. I
traced the import chain this project's own `conversational_api_access.py`
pulls in (Milestone 26 -> 25 -> 24 -> ... -> 20) and found that Milestone
20 has its own `agent_access.py` that imports `app.py` from Milestone 14 --
and I had independently named my own new Flask module `app.py` too.
Because Python caches imported modules by bare name in `sys.modules`
process-wide, whichever file named `app.py` finished importing first "won"
that name for the rest of the process, no matter what `sys.path` said.
The fix was renaming my new modules to names unique across the whole repo
(`agent_api_app.py`, `agent_api_schemas.py`,
`conversational_api_access.py`) rather than fighting `sys.path` ordering.
