# Milestone 38 — Agent observability: structured tracing of each agent step

## What this is, in plain language

Every agent built so far (Milestones 31-37) does the right thing, but if it
ever did the *wrong* thing in production -- called the wrong tool, retried
three times when it shouldn't have, or silently fell back when it should
have succeeded -- there was no way to see *why* without reading the source
code while re-running the exact same conversation in a debugger. That's the
real gap this milestone closes: **structured tracing**. Every real step the
agent takes -- deciding what to do, calling a tool (including every retry
attempt), and synthesizing the final reply -- gets recorded as one
structured, timestamped, JSON-serializable event, with the real inputs and
real outputs of that exact step. Point this at any conversation and you get
back a trace you could paste into a bug report, replay in your head, or
feed into a real observability dashboard.

This is the same idea production LLM-ops tools (LangSmith, Langfuse,
OpenTelemetry GenAI spans) exist for: a "trace" of one agent run, broken
into "spans" for each tool call, with inputs/outputs/timing attached to
each span. This project builds the same structural idea from scratch
(no hosted tracing service reachable from this offline environment), proven
against the real agent built across Milestones 31-37 rather than a toy.

**The specific, tested claim this milestone makes is about *completeness*,
not just "tracing exists":** a trace must account for every real step that
happened, in the real order, with no step silently dropped and none
fabricated. `tests/test_observable_agent.py` proves this the honest way --
by wrapping a real tool in a test double that counts its own real calls
(`FlakyTool.calls`), then asserting the number of `"tool_call"` trace
events exactly equals that independent ground truth, including every retry
attempt Milestone 34's recovery graph makes. "At least one event exists" is
a much weaker, easier-to-fake claim than "the count matches reality
exactly" -- this project tests the stronger one.

## Architecture

```mermaid
flowchart TD
    MSG["User message<br/>e.g. 'What is 7 + 2?'"]

    subgraph M27["Milestone 38 (this project)"]
        direction TB
        OA["ObservableAgent.run()"]
        TR[("Tracer<br/>append-only list of TraceEvent")]
        TT1["TracedTool(CalculatorTool)"]
        TT2["TracedTool(RagQueryTool)"]
    end

    subgraph M36["Milestones 31-37 (reused, completely unchanged)"]
        direction TB
        PA["PlanningAgent.run()<br/>decompose -> per-subtask recovery graph -> synthesize"]
        RG["recovery_graph:<br/>plan -> execute_tool -> (retry)* -> render/fallback"]
    end

    MSG --> OA
    OA -->|"decompose step<br/>(recorded post-hoc from<br/>the real PlanningResult)"| TR
    OA --> PA
    PA --> RG
    RG -->|"tool.call(arguments)<br/>once per real attempt"| TT1
    RG -->|"tool.call(arguments)<br/>once per real attempt"| TT2
    TT1 -->|"live tool_call event:<br/>real args, real result,<br/>real timing"| TR
    TT2 -->|"live tool_call event"| TR
    RG -->|"PlanningResult<br/>(subtask_results, final_reply)"| OA
    OA -->|"subtask_result + final_reply steps<br/>(recorded post-hoc, one per<br/>real subtask)"| TR
    TR --> OUT["ObservableRunResult.to_dict()<br/>JSON trace, ready for a log file<br/>or a bug report"]
```

The key design decision, worth stating plainly: **no graph, planner, or
tool code from Milestones 31-37 was touched.** `build_default_planning_agent`
(Milestone 36) is the one existing function in that whole chain that already
accepts a caller-supplied `tools: dict[str, Tool]` -- this project slots
`TracedTool`-wrapped tools into that one seam, and the completely unmodified
graph underneath calls them exactly as it always has. Tracing is additive,
observed from the outside, never part of the control-flow decision.

## Implementation guide

### Running it

```bash
cd projects/27-agent-observability
python3 -m pytest tests/ -v              # 17 tests, see "Real test output" below
python3 scripts/run_observability_demo.py  # writes reports/observability_demo_trace.json
```

### The three real pieces

- **`src/tracer.py`** -- `Tracer` and `TraceEvent`. `Tracer.step(step_type,
  label, inputs)` is a context manager: the caller fills in `outputs`/`ok`/
  `error` on the yielded object as the real work completes, and on exit a
  frozen, immutable `TraceEvent` (with a real wall-clock timestamp and a
  real measured duration in milliseconds, via `time.perf_counter()`) is
  appended. If the wrapped code raises, the step is still recorded as
  failed and the exception is re-raised unchanged -- instrumenting a step
  never swallows a real error. `TraceEvent.to_dict()` recursively converts
  any value with a `to_dict()` method (every `ToolResult`/`SubtaskResult`
  in this repo already has one) into plain JSON-safe data, and falls back
  to `repr()` for anything else rather than crashing a trace dump.

- **`src/traced_tool.py`** -- `TracedTool` wraps any real tool
  (`CalculatorTool`, `RagQueryTool`, or a test double shaped like either).
  `.spec` passes through completely unchanged (the planner and the graph
  read it to decide routing; tracing must never change what a tool *looks
  like*). `.call(arguments)` records one `"tool_call"` event around the
  real call -- this is the piece that makes retries visible: Milestone 34's
  `execute_tool_node` calls `tool.call()` once per attempt from inside a
  private closure with no public hook, but because `TracedTool` *is* the
  tool from the graph's point of view, every real attempt -- success,
  transient failure, timeout, or invalid output -- gets its own live,
  accurately-timed event, in the real order they happened.

- **`src/observable_agent.py`** -- `ObservableAgent` builds a fresh
  `PlanningAgent` (via Milestone 36's `build_default_planning_agent`,
  completely unchanged) wired with `TracedTool`-wrapped tools, and records
  three more step types around the single `.run()` call it makes:
  `"decompose"` (what sub-tasks the message split into), `"subtask_result"`
  (one per real sub-task, in order, mirroring `PlanningResult.subtask_results`
  exactly), and `"final_reply"`. `.run()` returns an `ObservableRunResult`
  pairing the real, unmodified `PlanningResult` with the trace slice
  recorded during *that one call* -- calling `.run()` twice gives each call
  its own clean slice while `agent.tracer.events` keeps the full history.

### Design decisions and trade-offs, stated honestly

1. **Live tracing for tool calls, reconstructed tracing for decompose/
   subtask-result/final-reply.** `TracedTool` observes the real moment each
   tool is called -- its timestamp and duration are exact. `PlanningAgent.run()`
   has no public hook to observe the moment it calls `decompose_into_subtasks()`
   internally, so those three event types are built immediately before/after
   the one `.run()` call, from `PlanningResult` (the exact, authoritative
   output), timestamped at the moment this wrapper observes them rather than
   the precise internal moment. For "which tool was called, with what
   arguments, how many times, and what did it return" -- this milestone's
   actual target -- that distinction doesn't matter, since the tool-call
   data is exact either way. The README says this plainly rather than
   quietly implying every event type carries the same timing precision.

2. **Wrapping the tool, not the graph.** An alternative design would patch
   `recovery_graph.py`'s `execute_tool_node` to emit trace events directly.
   That was rejected: it would mean editing Milestone 34's code, breaking
   this repo's "later milestones wrap, they don't modify, earlier ones"
   discipline, and it would couple tracing to one specific graph
   implementation. Wrapping the `Tool` objects themselves works with *any*
   caller of `tool.call()` -- the graph, a future agent, or a test --
   without either one knowing tracing exists.

3. **Completeness is tested against ground truth, not just existence.**
   `tests/test_observable_agent.py::test_retried_tool_call_produces_one_trace_event_per_real_attempt`
   builds a `FlakyTool` double (same shape as Milestones 33/34's own fixture)
   that counts its own real `.call()` invocations independently of the
   trace, then asserts the trace's event count matches that counter exactly.
   This catches both failure modes a weaker test would miss: dropping a
   retry event, and double-counting one.

4. **No change to the agent's behavior.**
   `test_traced_and_untraced_runs_agree_on_the_final_reply` runs the same
   message through a traced and an untraced agent and asserts the
   `PlanningResult.to_dict()` outputs are byte-identical. Observability that
   silently changes behavior (even a reordering, a different retry count,
   or an extra second of latency from instrumentation overhead) would
   defeat its own purpose.

## Real test output

```
$ python3 -m pytest tests/ -v
collected 17 items

tests/test_observable_agent.py::test_traced_and_untraced_runs_agree_on_the_final_reply PASSED
tests/test_observable_agent.py::test_single_successful_tool_call_produces_exactly_one_tool_call_event PASSED
tests/test_observable_agent.py::test_retried_tool_call_produces_one_trace_event_per_real_attempt PASSED
tests/test_observable_agent.py::test_retries_exhausted_still_traces_every_real_attempt PASSED
tests/test_observable_agent.py::test_small_talk_turn_produces_zero_tool_call_events PASSED
tests/test_observable_agent.py::test_multi_step_message_traces_one_subtask_result_per_real_subtask_in_order PASSED
tests/test_observable_agent.py::test_run_returns_a_json_serializable_self_contained_trace_slice PASSED
tests/test_traced_tool.py::test_traced_tool_spec_passes_through_unchanged PASSED
tests/test_traced_tool.py::test_successful_call_is_traced_with_real_inputs_and_outputs PASSED
tests/test_traced_tool.py::test_failed_call_is_traced_with_the_real_error_and_the_real_result_still_returned PASSED
tests/test_traced_tool.py::test_multiple_calls_on_the_same_traced_tool_each_get_their_own_event_in_order PASSED
tests/test_tracer.py::test_step_records_one_event_with_real_timing_and_sequence PASSED
tests/test_tracer.py::test_sequence_numbers_increase_monotonically_and_survive_reset PASSED
tests/test_tracer.py::test_an_exception_inside_a_step_is_recorded_as_failed_and_reraised PASSED
tests/test_tracer.py::test_events_of_filters_by_step_type_preserving_order PASSED
tests/test_tracer.py::test_to_dict_and_write_json_round_trip PASSED
tests/test_tracer.py::test_json_safe_handles_to_dict_objects_and_non_jsonable_fallback PASSED

17 passed in 2.77s
```

Repo-wide, via `python3 scripts/ci_check.py` from the repository root: all
27 projects' lint + tests pass (this project's 17 new tests included), plus
a clean repo-wide secret scan.

A real demo run (`python3 scripts/run_observability_demo.py`) against a
tool configured to fail once and then recover produced this real trace
excerpt, showing both the failed first attempt and the successful retry as
two distinct, correctly-ordered events:

```
User: What is 7 + 2?  (tool configured to fail once, then recover)
Agent: 7 + 2 = 9
  tool_call seq=1 ok=False error=ConnectionError: simulated transient failure #1
  tool_call seq=2 ok=True error=None
  -> real tool invocation count (ground truth): 2
```

The full structured JSON trace from that run (every turn, every event,
every timestamp) is saved at
[`reports/observability_demo_trace.json`](reports/observability_demo_trace.json).

## Skills covered

Structured/observable tracing design for multi-step agent pipelines; the
span/trace mental model used by real LLM-ops tooling (LangSmith, Langfuse,
OpenTelemetry GenAI semantic conventions); non-invasive instrumentation via
wrapping at an existing extension seam instead of editing lower-layer code;
writing a completeness test against an independent ground-truth counter
rather than a weaker "at least one event" assertion; context-manager-based
instrumentation that still correctly records and re-raises on failure;
JSON-safe serialization of arbitrary structured objects for log/report
output.

## Interview prep

**Q1: Walk me through how you'd add observability to an existing
multi-step agent without touching its core logic.**
"I look for the one place the agent already accepts something I can swap
in -- here, Milestone 36's `PlanningAgent` already took a `tools` dict as a
constructor argument, so I didn't need to change the graph or the planner
at all. I wrapped each tool in a `TracedTool` that records a structured
event around every real `.call()`, then handed those wrapped tools in
through the existing seam. The agent underneath has no idea tracing
exists -- it just calls `.call()` the same way it always has, and gets the
same `ToolResult` back. That's the general pattern: find the extension
point that's already there before you reach for a code change."

**Q2: How did you verify your tracing is actually *complete* -- that it's
not silently dropping events, especially during retries?**
"I didn't just assert an event exists -- I built a test double, `FlakyTool`,
that fails a configurable number of times and counts its own real
invocations independently of my tracer. Then I asserted the number of
`tool_call` trace events I recorded exactly equals that tool's own call
counter, for both the 'retries then succeeds' and 'retries exhausted' paths.
If my tracer ever dropped an event, or double-logged one, that assertion
would catch it immediately -- 'at least one event' wouldn't have."

**Q3: What's the difference between a 'live' trace event and a
'reconstructed' one in your design, and why does that distinction matter?**
"My tool-call events are live -- they're recorded at the exact moment the
real tool is called, with real timing. But the planner's internal
decomposition step has no public hook I could tap into without editing
Milestone 36's code, so I derive that event from the planner's own return
value right after it runs, timestamped at the moment I observe it rather
than the exact internal moment. For debugging 'what tool was called and
what did it return,' that distinction is invisible. But I document it
explicitly in the README rather than letting someone assume every event in
my trace carries nanosecond-accurate internal timing it doesn't actually
have -- overclaiming precision you don't have is worse than stating the
real limitation."

**Q4: Why wrap the `Tool` objects instead of adding trace calls inside the
LangGraph node functions?**
"Because the node functions belong to a lower, earlier milestone I'd
committed to never editing once it was tested and merged -- that discipline
is what let 27 different projects in this repo stack on top of each other
without regressions. Wrapping the tool object works at a *behavioral*
boundary instead of a code boundary: anything that calls `tool.call()` --
this graph, a future graph, a test -- gets traced the same way, with zero
coupling to the LangGraph shim's specific internals."

**Q5: How would this scale to a real production system with OpenTelemetry
or a hosted tracing backend like LangSmith?**
"The shape translates directly -- my `TraceEvent` is basically a manual
span: a name, start/end time, structured attributes (inputs/outputs), and
a status. In a real deployment I'd replace `Tracer.step()`'s internals with
`opentelemetry.trace.get_tracer().start_as_current_span()`, keep the exact
same call sites in `TracedTool`/`ObservableAgent`, and get distributed
tracing, sampling, and a real UI for free. The hard design work -- deciding
*where* to instrument so you get complete, non-invasive coverage -- doesn't
change; only the sink does."

**Q6: What would you add next if you had another day on this?**
"Two things. First, live tracing for the decompose/plan step too, which
would mean either adding a thin, explicitly-optional callback hook to
`PlanningAgent`/the recovery graph (a real code change to a lower layer,
done carefully and with full regression tests) or wrapping `MultiToolPlanner.plan()`
directly instead of reconstructing it after the fact. Second, trace
sampling/size limits -- right now a very long conversation keeps every
event in memory forever, which is fine for this project's scope but would
need an eviction policy in a long-running production agent."
