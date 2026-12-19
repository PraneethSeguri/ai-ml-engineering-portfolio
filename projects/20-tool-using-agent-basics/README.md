# Milestone 31: Tool-Using Agent Basics

**Roadmap requirement (verbatim):** "Tool-using agent basics: a single-tool
agent (e.g. calculator or the Milestone 25 RAG API as a tool) with tested
function-calling/parsing."

This is the first Phase 3 (AI Agents, LangGraph & Tooling) milestone. It
builds the simplest real version of the pattern every more advanced agent in
this repo's roadmap (Milestones 32-45) will extend: a program that decides,
per incoming message, whether to call an external tool, calls it safely if
so, and turns the tool's real result into a reply.

## What it does, in plain language

Imagine a chat assistant that knows about one specific thing — in this case,
the machine-learning topics already indexed by this repository's RAG pipeline
(Milestones 16-30). You can:

- Say hello, and it replies normally, with no wasted lookup.
- Ask it something in its wheelhouse ("What is overfitting?"), and it
  actually calls out to a real knowledge-base API, gets a real grounded
  answer back, and replies with that answer plus its sources.
- Ask it something it has no business answering ("What's the weather in
  Tokyo?"), and it says so honestly instead of guessing or pretending to look
  it up.
- Ask it something in its wheelhouse but with an invalid request ("using 20
  sources, what is chunking?" — this knowledge base only supports up to 10),
  and it tells you plainly what went wrong instead of silently capping the
  value or crashing.

The "deciding whether/how to call a tool" step is exactly what a real
tool-calling LLM does today (OpenAI's and Anthropic's `tools=[...]` APIs).
This project builds a real, honestly-scoped stand-in for that one step (see
"Toolchain substitution" below), wires it to one real tool, and tests the
whole loop end to end.

## Architecture

```mermaid
flowchart TD
    U[User message] --> P{FunctionCallPlanner<br/>looks like a question?<br/>mentions a known topic?}
    P -- "no / small talk" --> D[DirectReply<br/>no tool call]
    P -- "yes" --> FC["FunctionCall<br/>{name, arguments}<br/>(extracts question + optional n_results)"]
    FC --> V{"ToolSpec.validate_arguments()<br/>type / range / required checks"}
    V -- "invalid" --> F1["ToolResult(ok=False)<br/>validation error, no HTTP call made"]
    V -- "valid" --> T["RagQueryTool.call()<br/>real Flask test_client() POST /query"]
    T --> API["Milestone 25 RAG API<br/>(real, unmodified create_app)"]
    API --> ENG["Milestone 19 RagPipeline<br/>real retrieval + generation"]
    ENG --> API
    API -- "200 OK" --> OK["ToolResult(ok=True, output=...)"]
    API -- "4xx/5xx" --> F2["ToolResult(ok=False)<br/>execution error"]
    OK --> R["SingleToolAgent._render_final_reply()"]
    F1 --> R
    F2 --> R
    D --> R
    R --> REPLY[Final reply to user]
```

The one real tool in this project — `query_knowledge_base` — is Milestone
25's own hardened `POST /query` endpoint, called through Flask's real
`test_client()` (genuine request parsing, Pydantic validation, rate
limiting, structured logging, and the real Milestone 19/21 RAG engines all
actually run), not a mock and not a direct Python call into the pipeline
underneath it. A tool-using agent's tools are black boxes with their own
contracts and failure modes, so this project's tool genuinely has both.

## Implementation guide

### How to run it

```bash
cd projects/20-tool-using-agent-basics
python3 -m pytest tests/ -v        # run the test suite
python3 scripts/run_agent_demo.py  # run the real conversation demo
```

The demo builds the real tool (which cold-starts the real Milestone 25 app
and its two RAG engines), sends a fixed 7-message conversation through the
agent, prints each planned function call (or direct reply) and the real
tool result behind it, and writes `reports/agent_demo_report.json`.

### Key design decisions

1. **The tool is a real black box, not a mock.** `RagQueryTool.call()` goes
   through Flask's real `test_client()` against the real, unmodified
   Milestone 25 `create_app()` — so a malformed argument that survives
   client-side validation would still hit the real API's own Pydantic
   validation and come back as a real 422, not an invented one. In practice
   this project's own `ToolSpec.validate_arguments()` catches bad arguments
   *before* any HTTP call is made (proven directly by
   `test_out_of_range_n_results_is_rejected_before_any_http_call`), which is
   the right layering: client-side validation exists specifically to avoid
   wasting a real network/API round trip on a request the caller already
   knows is invalid.

2. **Toolchain substitution, checked directly, same discipline as every
   prior substitution in this repo (Milestones 3/8/18/21/22/26/27):**
   `import openai` and `import anthropic` both raise `ModuleNotFoundError`,
   and a real connection attempt to `api.openai.com`/`api.anthropic.com` is
   actively rejected by this account's network allowlist (verified by a real
   `curl`, not assumed). A real agent delegates the "should I call a tool,
   and with what arguments?" decision to a hosted LLM's own structured
   tool-calling output. With none reachable, `function_calling.py` is a
   real, deterministic, keyword/regex-based stand-in for that one step —
   not a trained classifier, and its real decision boundary (what it gets
   right and wrong) is measured and reported honestly below, the same way
   Milestone 22's `structured_llm.py` stood in for "an LLM following a
   prompt."

3. **Known-topic keywords are derived from the real indexed corpus, never
   hand-typed.** `topics.py`'s `derive_topic_keywords()` reads every real
   document's `title` straight out of Milestone 16's `load_builtin_corpus()`
   and extracts its content words. If the indexed corpus ever changes, this
   project's routing logic changes with it automatically — it cannot
   silently drift out of sync the way a hand-maintained keyword list could.

4. **Extraction and validation are two separate, honestly separate steps.**
   `function_calling.py` extracts a *raw* `{"name", "arguments"}` call —
   including an out-of-range `n_results` like `20`, which it does **not**
   silently drop or clamp (see
   `test_out_of_range_n_results_is_still_extracted_not_silently_dropped`).
   `tools.py`'s `ToolSpec.validate_arguments()` is the single place argument
   validity is enforced. This mirrors how a real LLM's raw tool-call JSON is
   itself unvalidated until the calling code checks it — conflating the two
   steps would make it impossible to test either one in isolation.

5. **A single-tool agent should not call a tool it has good reason to
   believe won't help.** A real question outside the known-topic set (e.g.
   "What's the weather in Tokyo?") is answered with a direct, honest decline
   rather than a wasted tool call that would just re-surface the "out of
   domain" problem Milestone 29's guardrails already solve *inside* the RAG
   pipeline itself. This is a deliberate architectural choice, not an
   oversight: Milestone 29's guardrail and this project's routing decision
   solve genuinely different problems (is this question answerable by the
   indexed corpus vs. should this agent even bother asking).

### A real, honestly-documented limitation

The regex-based `n_results` phrase stripper removes only the matched phrase,
not the surrounding sentence punctuation. `"What is embeddings, using 2
sources?"` extracts `n_results=2` correctly but leaves the question as
`"What is embeddings, ?"` — a stray comma and space. This doesn't break
correctness (the real RAG API still answers the (slightly messy) question
correctly — proven by this project's own real end-to-end tests), but it's a
genuine, real rough edge of a regex-based extractor rather than a true NLU
system. It is pinned down by
`test_known_cosmetic_limitation_stray_punctuation_after_phrase_removal` in
`tests/test_function_calling.py`, rather than silently worked around, so a
future fix (or further drift) is a deliberate, tested change.

### Real test output

```
$ cd projects/20-tool-using-agent-basics && python3 -m pytest tests/ -v
...
49 passed in 1.25s
```

Repo-wide regression check (`python3 scripts/ci_check.py` from the repo
root) after adding this project: all 20 projects' lint + tests green, 818
tests total, secret scan clean.

### Real demo output (abridged; full output above, full report in
`reports/agent_demo_report.json`)

| # | Message | Routed to tool? | Outcome |
|---|---|---|---|
| 1 | "hi there!" | No | Direct greeting reply |
| 2 | "What is retrieval-augmented generation?" | Yes | Real grounded answer, 1 source |
| 3 | "Explain overfitting to me" | Yes | Real grounded answer, 1 source |
| 4 | "What is embeddings, using 2 sources?" | Yes | Real grounded answer, `n_results=2` honored |
| 5 | "What's the weather like in Tokyo today?" | No | Honest decline, no tool call |
| 6 | "thanks, that's helpful" | No | Direct reply |
| 7 | "Using 20 results, what is chunking?" | Yes | Real validation failure surfaced honestly (`n_results` must be <= 10) |

4 of 7 messages triggered a real tool call; 3 succeeded and 1 deliberately
exercised (and correctly surfaced) the tool's own argument-validation
failure path — proving the agent's error handling is real, not just a
happy-path demo.

## Skills covered

Designing a real tool contract (`ToolSpec`/`ToolParameter`) in the same
JSON-Schema shape real tool-calling LLM APIs use; the honest distinction
between a tool-call *decision* (does this message need a tool, and which
arguments) and tool-call *validation* (are those arguments actually valid),
kept as two separate, separately-tested layers; wrapping a real production
API (Milestone 25's Flask app) as an agent tool through its real HTTP
surface rather than reaching into its internals, so the tool's real failure
modes (4xx validation errors, a real health check) are genuinely exercised;
deriving a routing keyword set from the real indexed corpus instead of a
hand-maintained list that could drift; and documenting a genuine, real rough
edge of a regex-based NLU stand-in with a pinned regression test instead of
hiding it.

## Interview prep

**Q1: Walk me through what happens when a user sends a message to this
agent.**
A: The message first goes to a planner that decides whether it needs the
one tool this agent has. That decision has two parts: does this look like a
question at all (a question mark, or it opens with a wh-word or phrase like
"explain"), and does it mention a topic the knowledge base actually
indexes — derived straight from the real corpus's document titles, not a
hand-typed list. If both are true, the planner extracts a structured
function call — the question text, plus an optional result-count argument if
the user asked for a specific number of sources. That raw call then goes
through the tool's own argument-validation schema before any real API call
is made, so an invalid request (like asking for 20 sources when the max is
10) fails fast and cheap. If it's valid, the agent calls the real Milestone
25 RAG API through a real HTTP client, gets back a real grounded answer or a
real error, and renders either into a final reply.

**Q2: Why separate the "should I call a tool" decision from "are these
arguments valid"?**
A: They're different failure modes and need different tests. The first is a
judgment call about intent — a real LLM's job in production. The second is a
mechanical contract check that doesn't need any intelligence at all, just a
JSON-Schema-style validator. If I conflated them, a bug in argument
validation could hide behind "the planner just didn't extract that case,"
and I couldn't write a focused unit test for either half. Keeping them
separate let me prove, with a dedicated test, that an out-of-range value is
still extracted (not silently dropped) and only rejected at the validation
layer — which is also exactly how real LLM tool-calling works: the model's
raw JSON output is unvalidated until your code checks it.

**Q3: You didn't have access to a real LLM API for the function-calling
step. What did you build instead, and how do you know its limits?**
A: I checked directly — no `openai`/`anthropic` packages installed, and a
real connection attempt to either hosted API was rejected by this
environment's network allowlist. So I built a deterministic, keyword- and
regex-based planner instead of a trained classifier. I was explicit in the
README and in a dedicated pinned test about where it breaks: it strips a
matched result-count phrase but leaves stray punctuation behind. That's a
real property of a regex-based extractor, not a true language understanding
system, and I'd replace this whole module with one real structured
LLM-tool-calling request if a hosted model became reachable — nothing else
in the agent would need to change, since the rest of the pipeline only
depends on the `{name, arguments}` shape this module produces.

**Q4: How would you extend this into Milestone 32's multi-tool agent?**
A: `SingleToolAgent` is already built so the tool is injected, not
hard-coded — the class has zero RAG-specific knowledge beyond the generic
`Tool` protocol. The real extension is in the planner: right now it only
has to decide yes/no for one tool; a multi-tool version needs real tool
*selection* logic — given N tool specs, which one (if any) actually matches
this message, plus handling the case where two tools could both plausibly
apply. I'd keep the same validate-before-execute discipline per tool, and
I'd want a tested tie-breaking rule for genuinely ambiguous messages rather
than picking arbitrarily.

**Q5: What's one thing that could go wrong with this design in a real
production agent, and how would you catch it?**
A: The planner currently trusts that "mentions a known-topic keyword" is
enough signal to route to the tool, but that's a coarse heuristic — a
question that happens to reuse a corpus word in an unrelated sense would
still get routed and the RAG API would answer confidently about the wrong
thing (this is actually the same embedding-geometry/vocabulary-overlap
failure mode Milestone 29's guardrails document in detail for the
underlying RAG pipeline). I'd catch it the same way Milestone 29 did: build
a real labeled eval set of in-domain and deliberately-tricky out-of-domain
messages, measure routing precision/recall against it, not just eyeball a
handful of examples.

**Q6: Why call the RAG API through Flask's `test_client()` instead of
spinning up a real HTTP server on a real port?**
A: Both are "real" in the sense that matters here — the full Flask request/
response cycle runs, including Pydantic validation, rate limiting, and the
real underlying pipeline. `test_client()` avoids the overhead and flakiness
of binding a real socket for something that's running in-process anyway.
When a genuinely separate process boundary matters — which is exactly why
Milestone 26's SQS emulator and Milestone 30's capstone *do* start a real
`werkzeug` server thread for their queue component — I'd do that instead.
Here, the tool and the agent run in the same process by design, so
`test_client()` is the right level of "real" for this milestone.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. `cd projects/20-tool-using-agent-basics && python3 -m pytest tests/ -v`
   and confirm you see `49 passed`.
2. Run `python3 scripts/run_agent_demo.py` yourself and open
   `reports/agent_demo_report.json`. Find the turn for `"Using 20 results,
   what is chunking?"` — what's in its `tool_result.error` field, and which
   file/line actually produced that message?
3. Open `src/function_calling.py` and find `_looks_like_a_question`. Try
   predicting (then verify with a quick Python shell) whether `"rag is
   great"` (no question mark, doesn't start with a wh-word) would route to
   the tool. Why or why not?
4. Open `tests/test_function_calling.py`'s
   `test_known_cosmetic_limitation_stray_punctuation_after_phrase_removal`
   test. Try fixing the stray-comma issue in `_strip_n_results_phrase`
   yourself (hint: a second, small regex cleanup pass after the phrase
   removal) and confirm this specific test is the one that needs updating
   once you do.

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
