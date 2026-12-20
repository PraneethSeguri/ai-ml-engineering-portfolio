"""Tests for `recovery_graph.py` -- Milestone 34's agent-error-recovery
graph.

Four things are tested:
1. Parity with Milestone 33's plain `agent_graph` for every *non-failing*
   turn of Milestone 22/33's own fixed demo conversation (proving this is a
   genuine extension, not a different agent, on the happy path).
2. The three retryable failure classes -- transient exceptions (regression
   from Milestone 33), real wall-clock timeouts (new), and malformed/"bad"
   tool output (new) -- each retried-then-succeeds and each
   retries-exhausted.
3. Falling back is observably different from Milestone 33's generic
   give-up: each tool gets its own pre-written fallback message, and the
   fallback node bypasses `render`'s generic "I couldn't get an answer: "
   formatting entirely.
4. A genuinely non-retryable ("fatal") failure -- division by zero, an
   unknown tool -- still goes straight to `render` on the first attempt,
   exactly like Milestone 33, never retried and never falling back.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import pytest
from agent_graph import build_default_agent_graph  # Milestone 22/33, for parity
from agent_graph import run as run_m33
from calculator_tool import CalculatorTool  # Milestone 21
from recovery_access import DirectReply, FunctionCall, MultiToolPlanner, RagQueryTool, ToolResult
from recovery_graph import DEFAULT_FALLBACK_MESSAGE, build_recovery_agent_graph, run

# ---------------------------------------------------------------------------
# Fixtures / test doubles
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rag_tool():
    return RagQueryTool()


@pytest.fixture
def tools(rag_tool):
    return {"calculate": CalculatorTool(), "query_knowledge_base": rag_tool}


def _planner_for(tools: dict[str, Any]) -> MultiToolPlanner:
    from recovery_access import derive_topic_keywords

    tool_specs = {name: tool.spec for name, tool in tools.items()}
    tool_specs.setdefault(MultiToolPlanner.RAG_TOOL_NAME, RagQueryTool.spec)
    return MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())


FALLBACK_MESSAGES = {
    "calculate": "The calculator is temporarily unavailable. Please try your calculation again shortly.",
    "query_knowledge_base": "The knowledge base search is temporarily unavailable. Please try again shortly.",
}


@dataclass
class SlowThenFastTool:
    """Sleeps past the timeout budget for its first `slow_times` calls,
    then delegates normally. Drives the real `timeout:` retry path."""

    wrapped: Any
    delay_seconds: float
    slow_times: int
    calls: int = 0

    @property
    def spec(self):
        return self.wrapped.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.slow_times:
            time.sleep(self.delay_seconds)
        return self.wrapped.call(arguments)


@dataclass
class AlwaysSlowTool:
    spec: Any
    delay_seconds: float
    calls: int = 0

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        time.sleep(self.delay_seconds)
        return ToolResult(tool_name=self.spec.name, arguments=arguments, ok=True, output={})


@dataclass
class BadOutputThenGoodTool:
    """Returns a malformed (but exception-free, `ok=True`) output for its
    first `bad_times` calls, then delegates normally. Drives the real
    `invalid_output:` retry path."""

    wrapped: Any
    bad_times: int
    calls: int = 0

    @property
    def spec(self):
        return self.wrapped.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.bad_times:
            return ToolResult(
                tool_name=self.spec.name,
                arguments=arguments,
                ok=True,
                output={"expression": arguments.get("expression", "")},  # missing "result"
            )
        return self.wrapped.call(arguments)


@dataclass
class AlwaysBadOutputTool:
    spec: Any
    calls: int = 0

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        return ToolResult(
            tool_name=self.spec.name,
            arguments=arguments,
            ok=True,
            output={"answer": "", "sources": "not-a-list", "grounded": "yes"},
        )


@dataclass
class FlakyTool:
    """Same shape as Milestone 33's `FlakyTool` -- a real regression check
    that the exception-based `transient:` retry path still works
    unchanged under the new graph."""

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
# 1. Parity with Milestone 33 on the happy path
# ---------------------------------------------------------------------------

HAPPY_PATH_CONVERSATION: list[tuple[str, str | None]] = [
    ("hi there!", None),
    ("What is retrieval-augmented generation?", "query_knowledge_base"),
    ("What is 12 * 4?", "calculate"),
    ("Explain overfitting to me", "query_knowledge_base"),
    ("Compute (3 + 4) * 2", "calculate"),
]


def test_recovery_graph_matches_m33_graph_on_the_happy_path(tools):
    m33_tools = {"calculate": CalculatorTool(), "query_knowledge_base": tools["query_knowledge_base"]}
    m33_graph = build_default_agent_graph(m33_tools)
    recovery_graph = build_recovery_agent_graph(
        tools, _planner_for(tools), fallback_messages=FALLBACK_MESSAGES
    )

    for message, expected_tool in HAPPY_PATH_CONVERSATION:
        m33_result = run_m33(m33_graph, message)
        recovery_result = run(recovery_graph, message)
        assert m33_result.get("tool_name") == expected_tool, message
        assert recovery_result.get("tool_name") == expected_tool, message
        assert recovery_result["final_reply"] == m33_result["final_reply"], message


def test_direct_reply_path_unaffected(tools):
    graph = build_recovery_agent_graph(tools, _planner_for(tools))
    result = run(graph, "hi there!")
    assert result["tool_name"] is None
    assert isinstance(result["plan"], DirectReply)
    assert result["__trace__"] == ["plan", "direct_reply"]


# ---------------------------------------------------------------------------
# 2a. Transient (exception) failures -- regression from Milestone 33
# ---------------------------------------------------------------------------


def test_transient_exception_is_retried_then_succeeds():
    flaky = FlakyTool(wrapped=CalculatorTool(), fail_times=2)
    tools = {"calculate": flaky}
    graph = build_recovery_agent_graph(tools, _planner_for(tools), max_retries=3)

    result = run(graph, "What is 12 * 4?", max_retries=3)

    assert flaky.calls == 3
    assert result["attempts"] == 3
    assert result["retries_exhausted"] is False
    assert result["final_reply"] == "12 * 4 = 48"
    assert result["__trace__"] == ["plan", "execute_tool", "execute_tool", "execute_tool", "render"]


def test_transient_exception_exhausts_retries_and_falls_back():
    class _AlwaysRaises:
        spec = CalculatorTool.spec
        calls = 0

        def call(self, arguments):
            self.calls += 1
            raise ConnectionError("simulated permanent outage")

    always_fails = _AlwaysRaises()
    tools = {"calculate": always_fails}
    graph = build_recovery_agent_graph(
        tools, _planner_for(tools), max_retries=2, fallback_messages=FALLBACK_MESSAGES
    )

    result = run(graph, "What is 12 * 4?", max_retries=2)

    assert always_fails.calls == 2
    assert result["attempts"] == 2
    assert result["retries_exhausted"] is True
    assert result["failure_kind"] == "transient"
    assert result["final_reply"] == FALLBACK_MESSAGES["calculate"]
    assert result["__trace__"] == ["plan", "execute_tool", "execute_tool", "fallback"]


# ---------------------------------------------------------------------------
# 2b. Timeouts -- new failure class
# ---------------------------------------------------------------------------


def test_timeout_is_retried_then_succeeds():
    slow = SlowThenFastTool(wrapped=CalculatorTool(), delay_seconds=0.15, slow_times=1)
    tools = {"calculate": slow}
    graph = build_recovery_agent_graph(
        tools, _planner_for(tools), max_retries=2, timeout_seconds=0.05
    )

    result = run(graph, "What is 12 * 4?", max_retries=2)

    assert slow.calls == 2
    assert result["attempts"] == 2
    assert result["retries_exhausted"] is False
    assert result["final_reply"] == "12 * 4 = 48"
    assert result["__trace__"] == ["plan", "execute_tool", "execute_tool", "render"]


def test_timeout_exhausts_retries_and_falls_back_with_tool_specific_message():
    always_slow = AlwaysSlowTool(spec=CalculatorTool.spec, delay_seconds=0.3)
    tools = {"calculate": always_slow}
    graph = build_recovery_agent_graph(
        tools,
        _planner_for(tools),
        max_retries=1,
        timeout_seconds=0.03,
        fallback_messages=FALLBACK_MESSAGES,
    )

    start = time.monotonic()
    result = run(graph, "What is 12 * 4?", max_retries=1)
    elapsed = time.monotonic() - start

    assert result["attempts"] == 1
    assert result["retries_exhausted"] is True
    assert result["failure_kind"] == "timeout"
    assert result["final_reply"] == FALLBACK_MESSAGES["calculate"]
    assert result["__trace__"] == ["plan", "execute_tool", "fallback"]
    # Real proof the graph didn't just wait for the slow tool: it must
    # return well before the tool's own 0.3s delay would have elapsed.
    assert elapsed < 0.25, f"recovery graph waited {elapsed:.3f}s instead of honoring the 0.03s timeout"


# ---------------------------------------------------------------------------
# 2c. Bad/malformed tool output -- new failure class
# ---------------------------------------------------------------------------


def test_bad_output_is_retried_then_succeeds():
    bad_then_good = BadOutputThenGoodTool(wrapped=CalculatorTool(), bad_times=1)
    tools = {"calculate": bad_then_good}
    graph = build_recovery_agent_graph(tools, _planner_for(tools), max_retries=2)

    result = run(graph, "What is 12 * 4?", max_retries=2)

    assert bad_then_good.calls == 2
    assert result["attempts"] == 2
    assert result["retries_exhausted"] is False
    assert result["final_reply"] == "12 * 4 = 48"
    assert result["__trace__"] == ["plan", "execute_tool", "execute_tool", "render"]


def test_bad_rag_output_exhausts_retries_and_falls_back(tools):
    always_bad = AlwaysBadOutputTool(spec=RagQueryTool.spec)
    broken_tools = {"calculate": tools["calculate"], "query_knowledge_base": always_bad}
    graph = build_recovery_agent_graph(
        broken_tools,
        _planner_for(broken_tools),
        max_retries=1,
        fallback_messages=FALLBACK_MESSAGES,
    )

    result = run(graph, "What is retrieval-augmented generation?", max_retries=1)

    assert always_bad.calls == 1
    assert result["attempts"] == 1
    assert result["retries_exhausted"] is True
    assert result["failure_kind"] == "invalid_output"
    assert result["final_reply"] == FALLBACK_MESSAGES["query_knowledge_base"]
    assert result["__trace__"] == ["plan", "execute_tool", "fallback"]


# ---------------------------------------------------------------------------
# 3. Fallback is observably different from a generic give-up
# ---------------------------------------------------------------------------


def test_fallback_message_is_tool_specific_not_generic():
    calc_fails = _AlwaysRaisesCalc()
    rag_fails = AlwaysBadOutputTool(spec=RagQueryTool.spec)

    calc_result = run(
        build_recovery_agent_graph(
            {"calculate": calc_fails}, _planner_for({"calculate": calc_fails}),
            max_retries=0, fallback_messages=FALLBACK_MESSAGES,
        ),
        "What is 12 * 4?",
        max_retries=0,
    )
    rag_tools = {"calculate": CalculatorTool(), "query_knowledge_base": rag_fails}
    rag_result = run(
        build_recovery_agent_graph(
            rag_tools, _planner_for(rag_tools), max_retries=0, fallback_messages=FALLBACK_MESSAGES
        ),
        "What is retrieval-augmented generation?",
        max_retries=0,
    )

    assert calc_result["final_reply"] == FALLBACK_MESSAGES["calculate"]
    assert rag_result["final_reply"] == FALLBACK_MESSAGES["query_knowledge_base"]
    assert calc_result["final_reply"] != rag_result["final_reply"]
    # Neither looks like render_node's generic "I couldn't get an answer: "
    # string -- the real, observable difference between fallback and give-up.
    assert "I couldn't get an answer" not in calc_result["final_reply"]
    assert "I couldn't get an answer" not in rag_result["final_reply"]


def test_unlisted_tool_uses_the_default_fallback_message():
    always_fails = _AlwaysRaisesCalc()
    tools = {"calculate": always_fails}
    # No fallback_messages supplied at all -> must use the generic default.
    graph = build_recovery_agent_graph(tools, _planner_for(tools), max_retries=0)

    result = run(graph, "What is 12 * 4?", max_retries=0)

    assert result["final_reply"] == DEFAULT_FALLBACK_MESSAGE


class _AlwaysRaisesCalc:
    spec = CalculatorTool.spec

    def __init__(self):
        self.calls = 0

    def call(self, arguments):
        self.calls += 1
        raise ConnectionError("simulated permanent outage")


# ---------------------------------------------------------------------------
# 4. Fatal (non-retryable) failures still bypass retry/fallback entirely
# ---------------------------------------------------------------------------


def test_division_by_zero_is_fatal_not_retried_not_fallen_back(tools):
    graph = build_recovery_agent_graph(tools, _planner_for(tools), max_retries=3)
    result = run(graph, "What is 5 / 0?", max_retries=3)

    assert result["__trace__"] == ["plan", "execute_tool", "render"]
    assert result["attempts"] == 1
    assert result["retries_exhausted"] is False
    assert result["final_reply"] == "I couldn't get an answer: division by zero"


def test_unknown_tool_from_planner_is_fatal_not_retried():
    tools = {"calculate": CalculatorTool()}
    bogus_plan = FunctionCall(name="does_not_exist", arguments={})

    class _StubPlanner:
        def plan(self, message):
            return bogus_plan

    graph = build_recovery_agent_graph(tools, _StubPlanner(), max_retries=3)
    result = run(graph, "irrelevant")

    assert result["__trace__"] == ["plan", "execute_tool", "render"]
    assert result["attempts"] == 1
    assert "unknown_tool" in result["final_reply"]


def test_zero_max_retries_falls_back_immediately_on_a_retryable_failure():
    always_fails = _AlwaysRaisesCalc()
    tools = {"calculate": always_fails}
    graph = build_recovery_agent_graph(
        tools, _planner_for(tools), max_retries=0, fallback_messages=FALLBACK_MESSAGES
    )
    result = run(graph, "What is 12 * 4?", max_retries=0)

    assert always_fails.calls == 1
    assert result["attempts"] == 1
    assert result["retries_exhausted"] is True
    assert result["__trace__"] == ["plan", "execute_tool", "fallback"]
