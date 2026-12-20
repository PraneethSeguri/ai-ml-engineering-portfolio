# Milestone 33 — LangGraph project: the Milestone 32 agent as an explicit graph

## What this is, in plain language

Milestone 32 built `MultiToolAgent`: one Python object whose `handle()`
method does, in order, "plan what to do -> pick a tool (or just reply
directly) -> run the tool -> turn the result into a reply." That's four
steps, but they live inside one method as a straight-line sequence of
statements -- you can't point at "the plan step" or "the execute step" as
separate things; they're just lines of code.

This milestone rebuilds the *exact same agent* -- same planner, same two
tools (a calculator and a knowledge-base search), same final replies -- but
expresses it the way **LangGraph**, the real-world standard framework for
building this kind of agent, actually expresses it: as a **graph** of named
**nodes** (`plan`, `execute_tool`, `render`, ...) connected by **edges**,
some of them **conditional** ("if the plan was a direct reply, go here;
otherwise go there"). The agent's control flow becomes a picture you can
draw and a data structure you can inspect, instead of being buried in
`if`/`else` statements.

The other half of this milestone's roadmap entry -- "including an
error/retry path" -- is the one thing a straight-line method structurally
can't do cleanly: **retry a step and then come back to the same point in
the flow.** A graph can, because a node can have an edge back to itself.
This project adds a real `execute_tool -> execute_tool` retry loop that
fires only on a genuinely transient tool failure (the tool raised an
exception, modeling a timeout or crash), retries up to a configurable
limit, and then hands off to a dedicated `give_up` node if the limit is
hit -- all driven by real injected failures in the tests and the demo
script, not just described in prose.

## Toolchain finding, checked directly (same honesty discipline as every prior milestone)

```
$ python3 -c "import langgraph"        -> ModuleNotFoundError
$ python3 -c "import langgraph.graph"  -> ModuleNotFoundError
$ pip3 install langgraph --break-system-packages
    -> ERROR: Could not find a version that satisfies the requirement
       langgraph (no network access from this account's Bash --
       the same root cause behind every prior substitution: Milestones
       3, 5, 8-11, 13-14, 16-18, 21)
```

`langgraph` is not installed and this account's Bash cannot reach PyPI to
install it. Rather than invent a LangGraph-*flavored* API with made-up
names, `src/langgraph_shim.py` reimplements the **real public API shape**
from the actual `langgraph.graph` module: `StateGraph`, `START`, `END`,
`add_node` / `add_edge` / `add_conditional_edges`, `.compile()`, a compiled
graph's `.invoke(state)`, and `GraphRecursionError` for a conditional-edge
loop that never exits. A real LangGraph user would recognize every name and
every call shape here. The shim's own README-documented limitations (no
checkpointer/persistence, no `.stream()`, sequential rather than parallel
"superstep" execution) are listed in `src/langgraph_shim.py`'s docstring,
not hidden.

## Architecture

```mermaid
flowchart TD
    START((START)) --> PLAN["plan<br/>MultiToolPlanner.plan(message)<br/>(Milestone 32, unchanged)"]

    PLAN -->|"DirectReply"| DIRECT["direct_reply<br/>final_reply = plan.text"]
    PLAN -->|"FunctionCall"| EXEC

    EXEC["execute_tool<br/>tool.call(arguments)<br/>attempts += 1"] -->|"ok=True"| RENDER
    EXEC -->|"ok=False, NOT transient<br/>(e.g. division by zero,<br/>bad argument)"| RENDER
    EXEC -->|"ok=False, transient<br/>AND attempts &lt; max_retries"| EXEC
    EXEC -->|"ok=False, transient<br/>AND attempts &gt;= max_retries"| GIVEUP

    GIVEUP["give_up<br/>records 'gave up after N attempts'"] --> RENDER

    RENDER["render<br/>same reply-formatting logic<br/>Milestone 32 used"] --> ENDNODE((END))
    DIRECT --> ENDNODE

    style EXEC fill:#2563eb,color:#fff
    style GIVEUP fill:#dc2626,color:#fff
    style RENDER fill:#059669,color:#fff
    style PLAN fill:#7c3aed,color:#fff
```

Every box is real, tested code:
- `plan` calls Milestone 32's real `MultiToolPlanner.plan()` unchanged.
- `execute_tool` calls the real `CalculatorTool`/`RagQueryTool.call()`
  (Milestones 31/32), catching any exception the tool raises and
  classifying it as a `transient:`-prefixed failure.
- The `execute_tool -> execute_tool` self-edge is the retry loop: it only
  fires for transient failures, and only while `attempts < max_retries`.
- `give_up` is reached only once retries are exhausted; it never fires for
  an ordinary tool failure (like `5 / 0`), which goes straight to `render`,
  exactly like Milestone 32's agent did -- retrying division by zero would
  never succeed, so the graph doesn't pretend otherwise.
- `render` reuses Milestone 32's exact reply-formatting rules (arithmetic
  `expression = value`, grounded RAG answer + sources, or the "I couldn't
  get an answer: ..." failure message).

## Implementation guide

### Layout

```
projects/22-langgraph-agent/
  src/
    langgraph_shim.py   # the real langgraph.graph API, reimplemented
    graph_access.py     # imports Milestone 32's planner/tools unchanged
    agent_graph.py       # the actual graph: nodes, edges, retry logic
  tests/
    test_langgraph_shim.py  # 13 tests of the shim itself (cycles, recursion
                             #   limits, conditional edges, validation)
    test_agent_graph.py      # 8 tests of the agent graph (parity with
                              #   Milestone 32, retry-then-succeed,
                              #   retries-exhausted give-up, non-retryable
                              #   failures are never retried)
  scripts/
    run_agent_graph_demo.py  # runs the same fixed conversation Milestone
                              #   32's demo used, plus two scripted
                              #   error/retry scenarios with real injected
                              #   failures
  reports/
    agent_graph_demo_report.json  # output of the demo script
```

### How to run it

```bash
cd projects/22-langgraph-agent

# Run the tests
python3 -m pytest tests/ -v

# Run the demo (prints every turn's routing, trace, and reply, plus the
# two error/retry scenarios; writes reports/agent_graph_demo_report.json)
python3 scripts/run_agent_graph_demo.py
```

### Key design decisions and trade-offs

- **Reuse, don't rewrite.** `graph_access.py` imports Milestone 32's
  `MultiToolPlanner`, `CalculatorTool`, and (transitively) Milestone 31's
  `RagQueryTool` unchanged. The graph is a new way of *driving* that same
  planner and those same tools, not a new agent with new behavior. This is
  proven, not just claimed: `test_graph_matches_multi_tool_agent_routing_and_replies`
  runs the same 8-message conversation through both `MultiToolAgent.handle()`
  and the graph's `.invoke()` and asserts identical routing and identical
  final replies, message by message.

- **What counts as "transient."** No hosted LLM or real network-bound tool
  is reachable from this account (true since Milestone 3), so neither real
  tool naturally produces network-style transient failures. This graph
  makes a defensible, explicit choice instead: *any exception a tool call
  raises* is treated as transient (that's what an uncaught crash or a
  timeout looks like from the caller's side), while a tool that runs fine
  and returns `ok=False` for a real reason (division by zero, an
  out-of-range argument) is never retried, because retrying it would never
  change the outcome. Tests exercise both paths with real tools and real
  injected exceptions (`FlakyTool`, `AlwaysFailTool`) -- see
  `tests/test_agent_graph.py`.

- **Retry via a self-edge, not a Python loop.** `execute_tool`'s
  conditional edge can route back to `execute_tool` itself. This is the
  real LangGraph pattern for retry logic (a cycle in the graph, bounded by
  a condition), and it's why `langgraph_shim.py` had to support cycles and
  a recursion-limit guard (`GraphRecursionError`) in the first place --
  Milestone 32's straight-line method had no equivalent concept to
  retrofit this onto.

- **`give_up` is a real node, not a flag.** It would have been simpler to
  fold "retries exhausted" logic directly into `render`. A dedicated
  `give_up` node keeps the failure-handling honest and inspectable: the
  execution `trace` (`['plan', 'execute_tool', 'execute_tool', 'give_up',
  'render']`) makes it visible, after the fact, that retries were actually
  attempted and actually exhausted -- not just that the final answer was a
  failure.

- **The shim's scope is deliberately bounded.** It does not implement
  LangGraph's checkpointer/persistence layer, `.stream()`, or parallel
  "superstep" node execution. This agent's graph never needs any of
  those (it's a single sequential path with one retry cycle), and claiming
  mechanisms the tests never exercise would violate this repo's own
  honesty discipline (see every prior milestone's "toolchain finding"
  sections). What's implemented is real and tested: nodes, edges,
  conditional edges, cycles, the partial-state-merge update contract, and
  recursion-limit protection.

## Interview prep

**Q1: Why model an agent as a graph instead of just writing the control
flow in Python, like Milestone 32 did?**
A: A straight-line method hides the agent's decision points inside
`if`/`else` statements -- you can't inspect "what are all the possible next
steps from here" without reading the whole function. A graph makes that
structure a first-class, inspectable object: nodes are named steps, edges
(including conditional ones) are named transitions, and you can log or
visualize the actual path a given input took through the graph (that's
what my `__trace__` list is). It also makes certain patterns, like a bounded
retry loop, a structural feature (a self-edge with a guard condition)
instead of something you'd otherwise bolt on with a `while` loop and a
counter variable threaded through the function.

**Q2: Walk me through what happens when a tool call fails in your graph.**
A: `execute_tool` calls the tool. If it returns `ok=False` because of an
ordinary, deterministic failure -- say, dividing by zero -- that's not
something retrying would ever fix, so the graph routes straight to
`render`, which turns it into an "I couldn't get an answer" message. If
instead the tool call raised an exception, I treat that as a transient
fault, the way you'd treat a timeout or a crashed dependency in a real
system. The conditional edge checks `attempts < max_retries`: if there's
budget left, it loops back to `execute_tool` itself; once the budget's
used up, it routes to a `give_up` node that records how many attempts it
made and what the last error was, before handing off to `render`. The key
design choice is: only exceptions are retried, never a clean `ok=False`
result, because retrying something that will deterministically fail again
just wastes calls and makes debugging harder.

**Q3: `langgraph` wasn't installed in your environment -- how did you
handle that, and how do you know your reimplementation is actually
faithful to the real thing rather than just "LangGraph-shaped"?**
A: I checked directly -- `import langgraph` failed, and `pip install` had
no network path to PyPI -- and documented that rather than assuming or
guessing. Then I reimplemented the real public names and call shape from
`langgraph.graph` as published: `StateGraph(schema)`, `add_node`,
`add_edge(START, ...)`, `add_conditional_edges(node, path_fn, path_map)`,
`.compile()`, and `.invoke()`. Anyone who's used real LangGraph would
recognize every one of those calls. I was also explicit in the docstring
about what I *didn't* reimplement -- no checkpointer, no `.stream()`, no
parallel superstep execution -- because those aren't exercised by this
agent's graph and claiming them untested would be dishonest. The parity
test against Milestone 32's real agent is really what gives me confidence:
it's not just "the shim looks right," it's "the shim, running my actual
graph, produces byte-identical replies to the hand-rolled agent, message by
message."

**Q4: Why does `execute_tool`'s retry edge point back to `execute_tool`
itself instead of to a separate `retry` node?**
A: Functionally there's no difference in outcome, but a self-edge is
simpler and matches what a retry actually is: re-running the same step,
not transitioning into some conceptually different state. It also forced
me to make sure my graph shim could actually support cycles correctly --
re-reading the (possibly updated) state on each pass, accumulating
`attempts` across visits, and terminating cleanly via the condition rather
than looping forever. I tested that in isolation too (`test_self_loop_...`
in `test_langgraph_shim.py`), independent of the agent, specifically
because a cycle is the one shape a plain sequential function could never
express naturally.

**Q5: What stops this retry loop from running forever if a tool keeps
failing?**
A: Two independent things. First, the agent-level logic itself: the
conditional edge only retries while `attempts < max_retries`, and once
that's no longer true it routes to `give_up` instead of `execute_tool`
again -- that's an intentional, tested stopping condition
(`test_transient_failure_exhausts_retries_and_gives_up_gracefully`,
`test_zero_max_retries_gives_up_after_first_transient_failure`). Second, as
a safety net at the graph-engine level, the shim itself enforces a
`recursion_limit` (default 25 steps) and raises `GraphRecursionError` if
*any* graph -- not just this one -- takes more steps than that without
reaching `END`. That's defense in depth: even a bug in a future graph's own
exit condition can't hang the process silently.

**Q6: How did you verify the graph behaves the same as the original agent,
beyond "the tests pass"?**
A: I ran the identical fixed conversation -- the same 8-9 messages
Milestone 32's own demo script used, covering both tools' happy paths, both
tools' real failure paths, an off-topic decline, and the math-vs-topic
routing priority rule -- through both `MultiToolAgent.handle()` and the
graph's `run()`, and asserted the tool selected and the final reply text
matched exactly for every single message. That's a stronger check than
"both return something reasonable" -- it's character-for-character parity
on real output, which means the graph isn't a reimplementation that happens
to behave similarly, it's a faithful re-expression of the same logic.

## Hands-on assignment for you (beginner-friendly, ~20-30 min)

1. Run `python3 -m pytest tests/ -v` from this project's root and confirm
   you see `21 passed`.
2. Run `python3 scripts/run_agent_graph_demo.py` and look at the printed
   `trace` for each line. For the message `"What is 5 / 0?"`, why is the
   trace `['plan', 'execute_tool', 'render']` (no retry), while for the
   "retry-then-succeed" scenario the trace includes `execute_tool` three
   times?
3. Open `src/agent_graph.py` and find `route_after_tool`. Try changing the
   condition so that *any* `ok=False` result is retried (not just
   `transient:`-prefixed ones), then re-run the tests. Which test fails,
   and why does that failure make sense given what "5 / 0" actually is?
4. Open `reports/agent_graph_demo_report.json` and find the
   `"retry_path_scenarios"` section. For the `retries_exhausted_give_up`
   scenario, confirm `real_tool_calls` matches `attempts` -- why should
   those two numbers always be equal in this design?

Report back in chat what you found for #2 and #3 -- that's what gets
logged in `LEARNING_VERIFICATION.md` as actually verified by you.
