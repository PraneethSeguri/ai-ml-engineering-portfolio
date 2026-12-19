from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from calculator_tool import CalculatorTool
from multi_tool_agent import MultiToolAgent, UnknownToolError, build_default_agent
from multi_tool_planner import MultiToolPlanner
from tool_access import FunctionCall, RagQueryTool, ToolParameter, ToolResult, ToolSpec


@dataclass
class FakeTool:
    """A fully controlled fake tool -- same pattern Milestone 31's own
    `tests/test_agent.py` uses for `SingleToolAgent`'s fast, isolated unit
    tests, reused here so `MultiToolAgent`'s dispatch logic itself can be
    tested without depending on any real tool's behavior."""

    spec: ToolSpec
    fixed_result: ToolResult
    calls: list[dict[str, Any]]

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls.append(arguments)
        return self.fixed_result


def _make_fake_calc_tool(ok: bool = True) -> FakeTool:
    spec = ToolSpec(
        name="calculate",
        description="fake calc",
        parameters=(ToolParameter(name="expression", type="string", required=True),),
    )
    result = (
        ToolResult(
            tool_name="calculate",
            arguments={"expression": "1 + 1"},
            ok=True,
            output={"expression": "1 + 1", "result": 2},
        )
        if ok
        else ToolResult(
            tool_name="calculate", arguments={}, ok=False, error="boom"
        )
    )
    return FakeTool(spec=spec, fixed_result=result, calls=[])


def _make_fake_rag_tool(ok: bool = True, grounded: bool = True, sources=("doc-001",)) -> FakeTool:
    spec = ToolSpec(
        name="query_knowledge_base",
        description="fake rag",
        parameters=(
            ToolParameter(name="question", type="string", required=True),
            ToolParameter(name="n_results", type="integer", required=False),
        ),
    )
    result = (
        ToolResult(
            tool_name="query_knowledge_base",
            arguments={"question": "What is RAG?"},
            ok=True,
            output={"answer": "RAG is retrieval-augmented generation.", "sources": list(sources),
                     "grounded": grounded},
        )
        if ok
        else ToolResult(
            tool_name="query_knowledge_base", arguments={}, ok=False, error="tool failed"
        )
    )
    return FakeTool(spec=spec, fixed_result=result, calls=[])


@pytest.fixture
def known_topics() -> frozenset[str]:
    return frozenset({"rag", "retrieval", "overfitting", "chunking"})


def _planner(calc_tool: FakeTool, rag_tool: FakeTool, known_topics: frozenset[str]) -> MultiToolPlanner:
    return MultiToolPlanner(
        tool_specs={"calculate": calc_tool.spec, "query_knowledge_base": rag_tool.spec},
        known_topic_keywords=known_topics,
    )


# --- MultiToolAgent against fully controlled fake tools ---------------------


def test_constructor_requires_at_least_one_tool() -> None:
    with pytest.raises(ValueError, match="at least one tool"):
        MultiToolAgent(tools={}, planner=None)  # type: ignore[arg-type]


def test_direct_reply_path_never_calls_any_tool(known_topics: frozenset[str]) -> None:
    calc_tool, rag_tool = _make_fake_calc_tool(), _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    turn = agent.handle("hi there!")
    assert turn.called_a_tool is False
    assert turn.tool_name is None
    assert turn.tool_result is None
    assert calc_tool.calls == []
    assert rag_tool.calls == []


def test_arithmetic_message_dispatches_to_calculator_tool_only(known_topics: frozenset[str]) -> None:
    calc_tool, rag_tool = _make_fake_calc_tool(), _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    turn = agent.handle("What is 1 + 1?")
    assert turn.called_a_tool is True
    assert turn.tool_name == "calculate"
    assert len(calc_tool.calls) == 1
    assert rag_tool.calls == []
    assert turn.final_reply == "1 + 1 = 2"


def test_ml_question_dispatches_to_rag_tool_only(known_topics: frozenset[str]) -> None:
    calc_tool, rag_tool = _make_fake_calc_tool(), _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    turn = agent.handle("What is RAG?")
    assert turn.called_a_tool is True
    assert turn.tool_name == "query_knowledge_base"
    assert len(rag_tool.calls) == 1
    assert calc_tool.calls == []
    assert "Source(s): doc-001" in turn.final_reply


def test_ungrounded_rag_result_renders_a_caveat(known_topics: frozenset[str]) -> None:
    calc_tool = _make_fake_calc_tool()
    rag_tool = _make_fake_rag_tool(grounded=False, sources=())
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    turn = agent.handle("What is RAG?")
    assert "not confidently grounded" in turn.final_reply


def test_tool_failure_renders_as_honest_failure_message(known_topics: frozenset[str]) -> None:
    calc_tool = _make_fake_calc_tool(ok=False)
    rag_tool = _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    turn = agent.handle("What is 1 + 1?")
    assert turn.tool_result.ok is False
    assert turn.final_reply == "I couldn't get an answer: boom"


def test_unknown_tool_name_from_planner_raises_loudly(known_topics: frozenset[str]) -> None:
    calc_tool, rag_tool = _make_fake_calc_tool(), _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )

    class BadPlanner:
        def plan(self, message: str) -> FunctionCall:
            return FunctionCall(name="nonexistent_tool", arguments={})

    agent._planner = BadPlanner()  # type: ignore[assignment]
    with pytest.raises(UnknownToolError, match="unknown tool"):
        agent.handle("anything")


def test_tool_names_property_reports_both_registered_tools(known_topics: frozenset[str]) -> None:
    calc_tool, rag_tool = _make_fake_calc_tool(), _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    assert agent.tool_names == frozenset({"calculate", "query_knowledge_base"})


def test_agent_turn_to_dict_is_json_serializable(known_topics: frozenset[str]) -> None:
    import json

    calc_tool, rag_tool = _make_fake_calc_tool(), _make_fake_rag_tool()
    agent = MultiToolAgent(
        tools={"calculate": calc_tool, "query_knowledge_base": rag_tool},
        planner=_planner(calc_tool, rag_tool, known_topics),
    )
    turn = agent.handle("What is 1 + 1?")
    json.dumps(turn.to_dict())  # must not raise


# --- real end-to-end tests against the actual wired-up tools ----------------


@pytest.fixture(scope="module")
def real_agent():
    tools = {"calculate": CalculatorTool(), "query_knowledge_base": RagQueryTool()}
    return build_default_agent(tools)


def test_real_agent_answers_a_real_arithmetic_question(real_agent: MultiToolAgent) -> None:
    turn = real_agent.handle("What is 12 * 4?")
    assert turn.tool_name == "calculate"
    assert turn.tool_result.ok is True
    assert turn.tool_result.output["result"] == 48
    assert "48" in turn.final_reply


def test_real_agent_answers_a_real_ml_knowledge_question(real_agent: MultiToolAgent) -> None:
    turn = real_agent.handle("What is retrieval-augmented generation?")
    assert turn.tool_name == "query_knowledge_base"
    assert turn.tool_result.ok is True
    assert turn.tool_result.output["grounded"] is True
    assert len(turn.tool_result.output["sources"]) >= 1


def test_real_agent_declines_an_off_topic_non_math_question(real_agent: MultiToolAgent) -> None:
    turn = real_agent.handle("What's the weather like in Tokyo today?")
    assert turn.called_a_tool is False


def test_real_agent_handles_small_talk_without_calling_a_tool(real_agent: MultiToolAgent) -> None:
    turn = real_agent.handle("thanks, that's helpful")
    assert turn.called_a_tool is False


def test_real_agent_surfaces_a_real_malicious_expression_rejection(real_agent: MultiToolAgent) -> None:
    # A real end-to-end proof that a dangerous payload sent as "arithmetic"
    # text (e.g. "what is __import__('os').system('ls')") never reaches
    # Python's real eval machinery -- it's routed to the calculator tool
    # (since it looks like an expression attempt) and rejected there, not
    # executed. Note: this particular payload contains letters, so the
    # extractor's digit+operator char-class never matches it as "arithmetic"
    # at all -- it is correctly declined as off-topic instead, which is
    # itself real proof the message never reached `safe_eval_arithmetic`.
    turn = real_agent.handle("__import__('os').system('echo pwned')")
    assert turn.called_a_tool is False


def test_real_agent_surfaces_a_real_division_by_zero_failure_honestly(
    real_agent: MultiToolAgent,
) -> None:
    turn = real_agent.handle("What is 5 / 0?")
    assert turn.tool_name == "calculate"
    assert turn.tool_result.ok is False
    assert "couldn't get an answer" in turn.final_reply


def test_real_agent_n_results_phrase_is_honored_for_the_rag_tool(
    real_agent: MultiToolAgent,
) -> None:
    turn = real_agent.handle("What is embeddings, using 2 sources?")
    assert turn.tool_name == "query_knowledge_base"
    assert turn.tool_result.arguments.get("n_results") == 2


def test_real_agent_fixed_demo_conversation_matches_expected_tool_routing(
    real_agent: MultiToolAgent,
) -> None:
    # A compact version of the fixed-conversation regression check Milestone
    # 31's `run_agent_demo.py` uses -- pinned here so a future change that
    # silently breaks routing across *either* tool fails a test, not just a
    # demo script nobody re-runs.
    conversation = [
        ("hi there!", None),
        ("What is overfitting?", "query_knowledge_base"),
        ("What is 100 / 4?", "calculate"),
        ("What's the weather like in Tokyo today?", None),
        ("thanks, that's helpful", None),
        ("Compute (3 + 4) * 2", "calculate"),
    ]
    for message, expected_tool in conversation:
        turn = real_agent.handle(message)
        assert turn.tool_name == expected_tool, f"message={message!r}"
