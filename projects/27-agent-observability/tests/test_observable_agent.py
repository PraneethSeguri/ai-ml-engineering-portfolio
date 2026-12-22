"""Tests for `observable_agent.py` -- Milestone 38's real target: does the
trace *completely and accurately* account for every real step the agent
took, with no dropped, duplicated, or fabricated events?

Four things are tested:
1. A traced run's real reply is byte-identical to an untraced
   `PlanningAgent.run()` of the same message -- tracing changes nothing.
2. Tool-call completeness under retries: wrap a real `CalculatorTool` in a
   `FlakyTool` double (same shape as Milestone 33/34's own `FlakyTool`
   fixture) and prove the number of `"tool_call"` trace events exactly
   equals the double's own `.calls` counter -- the real, independent
   ground truth of how many times the tool was actually invoked -- not
   just "at least one".
3. A `DirectReply` turn (small talk) produces zero `"tool_call"` events --
   the trace doesn't fabricate a tool call that never happened.
4. A multi-step message produces one `"subtask_result"` event per real
   sub-task, in the same order `PlanningResult.subtask_results` reports,
   and the right number of `"tool_call"` events are attributable to each.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from calculator_tool import CalculatorTool
from observability_access import MultiToolPlanner, PlanningResult, RagQueryTool, ToolResult
from observable_agent import ObservableAgent, build_observable_agent_from_tools


@dataclass
class FlakyTool:
    """Same shape as Milestones 33/34's own `FlakyTool` fixture -- wraps a
    real tool, raises a transient exception for its first `fail_times`
    calls, then delegates normally. `.calls` is the real, independent
    ground truth this test suite checks the trace against."""

    wrapped: Any
    fail_times: int
    calls: int = 0

    @property
    def spec(self):
        return self.wrapped.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError(f"simulated transient failure #{self.calls}")
        return self.wrapped.call(arguments)


# ---------------------------------------------------------------------------
# 1. Tracing changes nothing about what the agent actually does.
# ---------------------------------------------------------------------------


def test_traced_and_untraced_runs_agree_on_the_final_reply():
    from observability_access import build_default_planning_agent

    untraced = build_default_planning_agent(
        {MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(), MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool()}
    )
    traced = ObservableAgent()

    message = "What is 12 * 4?"
    untraced_result = untraced.run(message)
    traced_result = traced.run(message).result

    assert traced_result.final_reply == untraced_result.final_reply
    assert traced_result.to_dict() == untraced_result.to_dict()


# ---------------------------------------------------------------------------
# 2. Tool-call completeness under retries.
# ---------------------------------------------------------------------------


def test_single_successful_tool_call_produces_exactly_one_tool_call_event():
    agent = ObservableAgent()
    run = agent.run("What is 5 + 3?")

    tool_events = agent.tracer.events_of("tool_call")
    assert len(tool_events) == 1
    event = tool_events[0]
    assert event.label == "calculate"
    assert event.inputs["arguments"]["expression"] == "5 + 3"
    assert event.outputs["output"]["result"] == 8
    assert event.ok is True
    assert run.result.final_reply == "5 + 3 = 8"


def test_retried_tool_call_produces_one_trace_event_per_real_attempt():
    flaky = FlakyTool(wrapped=CalculatorTool(), fail_times=1)
    rag = RagQueryTool()
    agent = build_observable_agent_from_tools(
        {MultiToolPlanner.CALCULATE_TOOL_NAME: flaky, MultiToolPlanner.RAG_TOOL_NAME: rag},
        max_retries=2,
    )

    run = agent.run("What is 7 + 2?")

    tool_events = agent.tracer.events_of("tool_call")
    # Ground truth: the double itself was really called twice (1 failure +
    # 1 success). The trace must match that exactly, not approximate it.
    assert flaky.calls == 2
    assert len(tool_events) == flaky.calls == 2
    assert tool_events[0].ok is False
    assert "ConnectionError" in tool_events[0].error or "transient" in (tool_events[0].error or "")
    assert tool_events[1].ok is True
    assert tool_events[1].outputs["output"]["result"] == 9
    # The agent still recovered and answered correctly despite the retry --
    # tracing a retry doesn't change that Milestone 34's recovery graph
    # handled it.
    assert run.result.final_reply == "7 + 2 = 9"
    assert run.result.subtask_results[0].ok is True


def test_retries_exhausted_still_traces_every_real_attempt():
    always_fails = FlakyTool(wrapped=CalculatorTool(), fail_times=99)
    rag = RagQueryTool()
    agent = build_observable_agent_from_tools(
        {MultiToolPlanner.CALCULATE_TOOL_NAME: always_fails, MultiToolPlanner.RAG_TOOL_NAME: rag},
        max_retries=2,
    )

    run = agent.run("What is 1 + 1?")

    tool_events = agent.tracer.events_of("tool_call")
    # max_retries=2 -> 2 real attempts, both failing. The trace must show
    # both, not silently stop after the first failure.
    assert always_fails.calls == 2
    assert len(tool_events) == 2
    assert all(e.ok is False for e in tool_events)
    # The agent falls back gracefully (Milestone 34 behavior, unchanged) --
    # the trace records the real failures without hiding that recovery
    # still produced a reply.
    assert run.result.subtask_results[0].retries_exhausted is True
    assert run.result.final_reply  # a real fallback string, not empty


# ---------------------------------------------------------------------------
# 3. A DirectReply turn fabricates no tool call.
# ---------------------------------------------------------------------------


def test_small_talk_turn_produces_zero_tool_call_events():
    agent = ObservableAgent()
    run = agent.run("hi there!")

    assert agent.tracer.events_of("tool_call") == []
    assert run.result.subtask_results[0].tool_name is None
    assert run.result.subtask_results[0].ok is True


# ---------------------------------------------------------------------------
# 4. Multi-step completeness: one subtask_result event per real sub-task,
#    in the real order, with the right tool-call attribution.
# ---------------------------------------------------------------------------


def test_multi_step_message_traces_one_subtask_result_per_real_subtask_in_order():
    agent = ObservableAgent()
    message = "What is 2 + 2? Also, what is RAG?"

    run = agent.run(message)
    result: PlanningResult = run.result
    assert result.is_multi_step is True
    assert len(result.subtasks) >= 2

    subtask_events = agent.tracer.events_of("subtask_result")
    assert len(subtask_events) == len(result.subtask_results)
    for i, (event, subtask_result) in enumerate(zip(subtask_events, result.subtask_results)):
        assert event.inputs["index"] == i
        assert event.outputs["subtask"] == subtask_result.subtask
        assert event.outputs["tool_name"] == subtask_result.tool_name
        assert event.ok == subtask_result.ok

    # Every real tool call in the whole run is accounted for: the number of
    # tool_call events equals the number of subtask_results whose tool_name
    # is set (no tool skipped, none fabricated) when nothing retries.
    tool_events = agent.tracer.events_of("tool_call")
    subtasks_with_a_tool = [r for r in result.subtask_results if r.tool_name is not None]
    assert len(tool_events) == len(subtasks_with_a_tool)


def test_run_returns_a_json_serializable_self_contained_trace_slice():
    import json

    agent = ObservableAgent()
    run = agent.run("What is 9 - 4?")

    as_dict = run.to_dict()
    json.dumps(as_dict)  # must not raise
    # decompose, (tool_call,) subtask_result, final_reply -- at least these
    # four step types are present for a single-step tool-using turn.
    step_types = {e["step_type"] for e in as_dict["trace"]}
    assert {"decompose", "tool_call", "subtask_result", "final_reply"} <= step_types

    # Calling run() a second time gives a *second* clean slice (not the
    # whole agent history again), but the underlying tracer keeps both.
    run2 = agent.run("What is 1 + 1?")
    assert run2.trace_events[0].seq > run.trace_events[-1].seq
    assert len(agent.tracer.events) == len(run.trace_events) + len(run2.trace_events)
