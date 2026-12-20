"""Tests for `agent_graph.py` -- the LangGraph-shaped state machine that
models Milestone 32's `MultiToolAgent`.

Three things are tested:
1. Parity: for the same fixed conversation Milestone 32's demo script used,
   the graph produces the *same* routing and final replies as the real
   `MultiToolAgent` (proving the graph is a faithful re-expression, not a
   different agent).
2. The explicit error/retry path: a `FlakyTool` wrapper that deliberately
   raises for its first N calls is used to drive the graph's
   execute_tool -> execute_tool retry loop, in three honestly distinct
   outcomes -- retry-then-succeed, retry-exhausted give-up, and an
   ordinary (non-transient) failure that must NOT be retried.
3. The compiled graph exposes the node/edge shape the milestone's own
   roadmap entry asks for ("explicit graph... with tested transitions").
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from agent_graph import build_agent_graph, build_default_agent_graph, run
from calculator_tool import CalculatorTool
from graph_access import DirectReply, FunctionCall, MultiToolPlanner, RagQueryTool, ToolResult
from multi_tool_agent import build_default_agent  # Milestone 32's real agent, for parity

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rag_tool():
    # Built once per test module -- RagQueryTool spins up a real (in-process,
    # test-client-backed) Flask app; reuse it the same way Milestone 32's own
    # tests do.
    return RagQueryTool()


@dataclass
class FlakyTool:
    """Wraps a real tool and raises for its first `fail_times` calls before
    delegating to the wrapped tool. Used only in tests, to inject a real
    exception (the thing `execute_tool_node` classifies as `transient:`)
    without needing an actual network-bound tool. `spec` is forwarded
    unchanged so the planner routes to it exactly as it would the real
    tool."""

    wrapped: Any
    fail_times: int
    calls: int = 0

    @property
    def spec(self):
        return self.wrapped.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise TimeoutError(f"simulated transient failure #{self.calls}")
        return self.wrapped.call(arguments)


class AlwaysFailTool:
    """A tool whose `call()` always raises -- for the retries-exhausted
    give_up path."""

    spec = CalculatorTool.spec  # reuse a real ToolSpec shape

    def __init__(self):
        self.calls = 0

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        raise ConnectionError(f"simulated permanent outage (call {self.calls})")


def _planner_for(tools: dict[str, Any]) -> MultiToolPlanner:
    """Build a real `MultiToolPlanner` for a test's `tools` dict.
    `MultiToolPlanner` requires specs for *both* known tool names (it's
    Milestone 32's planner, built for exactly the calculate/RAG pair), so
    when a test only exercises one tool (e.g. a flaky calculator stand-in),
    `RagQueryTool.spec` is supplied as a spec-only placeholder -- it is
    never instantiated or called, since the graph under test never routes
    to it."""
    from graph_access import derive_topic_keywords

    tool_specs = {name: tool.spec for name, tool in tools.items()}
    tool_specs.setdefault(MultiToolPlanner.RAG_TOOL_NAME, RagQueryTool.spec)
    return MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())


# ---------------------------------------------------------------------------
# 1. Parity with Milestone 32's MultiToolAgent
# ---------------------------------------------------------------------------

# Same fixed conversation as Milestone 32's run_multi_tool_demo.py.
CONVERSATION: list[tuple[str, str | None]] = [
    ("hi there!", None),
    ("What is retrieval-augmented generation?", "query_knowledge_base"),
    ("What is 12 * 4?", "calculate"),
    ("Explain overfitting to me", "query_knowledge_base"),
    ("Compute (3 + 4) * 2", "calculate"),
    ("What's the weather like in Tokyo today?", None),
    ("What is 5 / 0?", "calculate"),  # real tool-level failure (not transient)
    ("Using 20 results, what is chunking?", "query_knowledge_base"),  # real validation failure
]


@pytest.fixture
def tools(rag_tool):
    return {"calculate": CalculatorTool(), "query_knowledge_base": rag_tool}


def test_graph_matches_multi_tool_agent_routing_and_replies(tools):
    # Build a fresh second tool dict so the two agents under comparison
    # don't share mutable tool state, but reuse the same expensive
    # RagQueryTool instance (it's read-only/stateless per call).
    agent_tools = {"calculate": CalculatorTool(), "query_knowledge_base": tools["query_knowledge_base"]}
    reference_agent = build_default_agent(agent_tools)
    graph = build_default_agent_graph(tools)

    for message, expected_tool in CONVERSATION:
        reference_turn = reference_agent.handle(message)
        graph_result = run(graph, message)

        assert reference_turn.tool_name == expected_tool, message
        assert graph_result.get("tool_name") == expected_tool, message
        assert graph_result["final_reply"] == reference_turn.final_reply, message


def test_direct_reply_path_never_touches_tool_result(tools):
    graph = build_default_agent_graph(tools)
    result = run(graph, "hi there!")

    assert result["tool_name"] is None
    assert result.get("tool_result") is None
    assert isinstance(result["plan"], DirectReply)
    assert result["__trace__"] == ["plan", "direct_reply"]


def test_successful_tool_call_trace_has_no_retry_nodes(tools):
    graph = build_default_agent_graph(tools)
    result = run(graph, "What is 12 * 4?")

    assert result["__trace__"] == ["plan", "execute_tool", "render"]
    assert result["attempts"] == 1
    assert result["retries_exhausted"] is False


def test_ordinary_tool_failure_is_not_retried(tools):
    """Division by zero is a real failure the tool itself reports
    (ok=False); it is not an exception, so it must go straight to render,
    never through the retry loop."""
    graph = build_default_agent_graph(tools)
    result = run(graph, "What is 5 / 0?")

    assert result["__trace__"] == ["plan", "execute_tool", "render"]
    assert result["attempts"] == 1
    assert result["final_reply"] == "I couldn't get an answer: division by zero"


# ---------------------------------------------------------------------------
# 2. The error/retry path, driven by real injected failures
# ---------------------------------------------------------------------------


def test_transient_failure_is_retried_and_then_succeeds():
    # max_retries=3 so attempts 1 and 2 (each < 3) are allowed to retry,
    # and attempt 3 (the real call) succeeds before attempts ever reaches
    # the max_retries ceiling.
    flaky = FlakyTool(wrapped=CalculatorTool(), fail_times=2)
    tools = {"calculate": flaky}
    planner = _planner_for(tools)
    max_retries = 3
    graph = build_agent_graph(tools, planner, max_retries=max_retries)

    result = run(graph, "What is 12 * 4?", max_retries=max_retries)

    assert flaky.calls == 3  # 2 simulated failures + 1 real success
    assert result["attempts"] == 3
    assert result["retries_exhausted"] is False
    assert result["final_reply"] == "12 * 4 = 48"
    assert result["__trace__"] == ["plan", "execute_tool", "execute_tool", "execute_tool", "render"]


def test_transient_failure_exhausts_retries_and_gives_up_gracefully():
    always_fails = AlwaysFailTool()
    tools = {"calculate": always_fails}
    planner = _planner_for(tools)
    graph = build_agent_graph(tools, planner, max_retries=2)

    result = run(graph, "What is 12 * 4?", max_retries=2)

    # attempts 1 and 2 both fail transiently; after attempt 2 == max_retries
    # the graph must stop retrying and go to give_up, not loop forever.
    assert always_fails.calls == 2
    assert result["attempts"] == 2
    assert result["retries_exhausted"] is True
    assert "gave up after 2 attempt(s)" in result["final_reply"]
    assert "simulated permanent outage" in result["final_reply"]
    assert result["__trace__"] == ["plan", "execute_tool", "execute_tool", "give_up", "render"]


def test_zero_max_retries_gives_up_after_first_transient_failure():
    always_fails = AlwaysFailTool()
    tools = {"calculate": always_fails}
    planner = _planner_for(tools)
    graph = build_agent_graph(tools, planner, max_retries=0)

    result = run(graph, "What is 12 * 4?", max_retries=0)

    assert always_fails.calls == 1
    assert result["attempts"] == 1
    assert result["retries_exhausted"] is True
    assert result["__trace__"] == ["plan", "execute_tool", "give_up", "render"]


def test_unknown_tool_name_from_planner_is_an_ordinary_not_transient_failure():
    """If the planner's path_map somehow named a tool that was never
    registered, that's an internal planning bug, not a flaky dependency --
    it must not be retried either."""
    tools = {"calculate": CalculatorTool()}
    bogus_plan = FunctionCall(name="does_not_exist", arguments={})

    # The real entry point always starts at "plan", so a stub planner that
    # returns a bogus FunctionCall is the real way to drive this path
    # through the public `run()`/`invoke()` surface, rather than hand-
    # constructing mid-graph state.
    class _StubPlanner:
        def plan(self, message):
            return bogus_plan

    graph = build_agent_graph(tools, _StubPlanner(), max_retries=3)
    result = run(graph, "irrelevant")

    assert result["__trace__"] == ["plan", "execute_tool", "render"]
    assert "unknown tool" in result["final_reply"]
