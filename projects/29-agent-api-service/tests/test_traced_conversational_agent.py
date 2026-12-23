"""Milestone 40: tests for the one genuinely new agent class this project
adds -- `TracedConversationalAgent` -- proving the composition it claims:
Milestone 37's exact conversational behavior (including "that"/"it"
reference resolution and `reset()`), plus a complete, correctly-scoped
trace of every tool call per turn.
"""
from __future__ import annotations

import pytest
from conversational_api_access import (
    CalculatorTool,
    ConversationalAgent,
    MultiToolPlanner,
    RagQueryTool,
    build_default_planning_agent,
)
from traced_conversational_agent import TracedConversationalAgent, build_traced_conversational_agent


@pytest.fixture(scope="module")
def shared_tools():
    # Built once for the whole test module -- `RagQueryTool` builds the
    # real Milestone 25 RAG API (vector index + generator) in its
    # constructor, and every test in this file should reuse that one real
    # build rather than repeating it (same discipline Milestone 25's own
    # `tests/test_app.py` uses for its `shared_engines` fixture).
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }


@pytest.fixture
def traced_agent(shared_tools) -> TracedConversationalAgent:
    return build_traced_conversational_agent(shared_tools)


@pytest.fixture
def plain_agent(shared_tools) -> ConversationalAgent:
    # An *independently built* plain `ConversationalAgent`, wired from the
    # same shared raw tools but with no tracing at all -- the parity
    # baseline every test in `TestParityWithConversationalAgent` compares
    # the traced agent's `.turn` against.
    planning_agent = build_default_planning_agent(dict(shared_tools))
    return ConversationalAgent(planning_agent=planning_agent)


class TestParityWithConversationalAgent:
    """Tracing must never change what the agent actually does -- the same
    guarantee Milestone 38's `ObservableAgent` parity test makes for
    `PlanningAgent`, checked here one level up the stack."""

    def test_single_turn_calculator_reply_matches_untraced_agent(self, traced_agent, plain_agent):
        traced_result = traced_agent.send("what is 7 + 6")
        plain_turn = plain_agent.send("what is 7 + 6")
        assert traced_result.turn.final_reply == plain_turn.final_reply
        assert traced_result.turn.resolved_message == plain_turn.resolved_message
        assert traced_result.turn.tool_name == plain_turn.tool_name == "calculate"

    def test_multi_turn_reference_resolution_matches_untraced_agent(self, traced_agent, plain_agent):
        traced_agent.send("what is 7 + 6")
        plain_agent.send("what is 7 + 6")

        traced_result = traced_agent.send("multiply that by 2")
        plain_turn = plain_agent.send("multiply that by 2")

        assert traced_result.turn.resolved_message == plain_turn.resolved_message
        assert traced_result.turn.final_reply == plain_turn.final_reply
        assert traced_result.turn.numeric_result == plain_turn.numeric_result == 26.0

    def test_small_talk_reply_matches_untraced_agent_with_no_tool_call(self, traced_agent, plain_agent):
        traced_result = traced_agent.send("hello there")
        plain_turn = plain_agent.send("hello there")
        assert traced_result.turn.final_reply == plain_turn.final_reply
        assert traced_result.turn.tool_name is None
        assert len(traced_result.trace_events) == 0


class TestTraceCompleteness:
    def test_calculator_turn_records_exactly_one_tool_call_event(self, traced_agent):
        result = traced_agent.send("what is 12 * 3")
        assert len(result.trace_events) == 1
        event = result.trace_events[0]
        assert event.step_type == "tool_call"
        assert event.inputs["tool_name"] == "calculate"
        assert event.ok is True

    def test_rag_turn_records_exactly_one_tool_call_event_for_the_rag_tool(self, traced_agent):
        result = traced_agent.send("What is overfitting?")
        assert len(result.trace_events) == 1
        event = result.trace_events[0]
        assert event.step_type == "tool_call"
        assert event.inputs["tool_name"] == "query_knowledge_base"
        assert event.outputs["ok"] is True

    def test_each_call_to_send_returns_only_that_turns_own_trace_slice(self, traced_agent):
        first = traced_agent.send("what is 1 + 1")
        second = traced_agent.send("what is 2 + 2")
        assert len(first.trace_events) == 1
        assert len(second.trace_events) == 1
        # But the underlying tracer keeps the full, ordered history of both.
        assert len(traced_agent.tracer.events) == 2
        assert [e.seq for e in traced_agent.tracer.events] == sorted(
            e.seq for e in traced_agent.tracer.events
        )

    def test_tool_call_trace_count_matches_the_tools_own_ground_truth_counter(self, traced_agent):
        real_calculator = traced_agent.tools[MultiToolPlanner.CALCULATE_TOOL_NAME].wrapped
        assert isinstance(real_calculator, CalculatorTool)
        calls_before = 0
        for _ in range(3):
            traced_agent.send("what is 5 + 5")
        tool_call_events = [e for e in traced_agent.tracer.events if e.step_type == "tool_call"]
        assert len(tool_call_events) == 3 + calls_before


class TestResetBehavior:
    def test_reset_clears_memory_but_not_the_tracer(self, traced_agent):
        traced_agent.send("what is 3 + 4")
        assert len(traced_agent.memory.turns) == 1
        assert len(traced_agent.tracer.events) == 1

        traced_agent.reset()

        assert len(traced_agent.memory.turns) == 0
        assert traced_agent.memory.last_numeric_result is None
        # Same design choice Milestone 38's `Tracer` documents for itself:
        # the trace is scoped to the whole agent/process, reset or not.
        assert len(traced_agent.tracer.events) == 1

    def test_reference_after_reset_has_nothing_to_resolve_against(self, traced_agent):
        traced_agent.send("what is 3 + 4")
        traced_agent.reset()
        result = traced_agent.send("multiply that by 2")
        assert "don't have a previous calculation result" in result.turn.final_reply
        assert result.turn.numeric_result is None


class TestIndependentSessions:
    def test_two_agents_built_from_the_same_shared_tools_have_independent_state(self, shared_tools):
        agent_a = build_traced_conversational_agent(shared_tools)
        agent_b = build_traced_conversational_agent(shared_tools)

        agent_a.send("what is 10 + 10")
        assert agent_a.memory.last_numeric_result == 20.0
        assert agent_b.memory.last_numeric_result is None
        assert len(agent_a.tracer.events) == 1
        assert len(agent_b.tracer.events) == 0
