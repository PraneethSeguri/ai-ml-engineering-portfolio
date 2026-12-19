"""Tests for `SingleToolAgent`'s full plan -> execute -> render loop.

Two kinds of tests here, deliberately both present:
  - Isolated unit tests against a tiny, fully controlled fake tool (`_FakeTool`)
    -- fast, and able to exercise failure paths (a tool that raises/returns
    an error) without depending on the real Milestone 25 API's specific
    failure modes.
  - Real end-to-end tests against the actual `RagQueryTool` (through the
    real Milestone 25 app) via `build_default_agent()`, the same
    "fake-for-isolated-logic, real-for-integration" split Milestone 13's
    own `cached_pipeline` tests and Milestone 19/25's own test suites use.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent import SingleToolAgent, build_default_agent
from function_calling import FunctionCallPlanner
from tools import RagQueryTool, ToolResult


@dataclass
class _FakeTool:
    """A tiny, fully controlled stand-in for a real `Tool`, so agent-loop
    tests don't depend on the real Milestone 25 API's specific behavior."""

    spec: Any
    next_result: ToolResult
    calls: list[dict] | None = None

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        if self.calls is not None:
            self.calls.append(arguments)
        return self.next_result


def _fake_agent(next_result: ToolResult) -> tuple[SingleToolAgent, list[dict]]:
    calls: list[dict] = []
    tool = _FakeTool(spec=RagQueryTool.spec, next_result=next_result, calls=calls)
    planner = FunctionCallPlanner(
        tool_spec=RagQueryTool.spec, known_topic_keywords=frozenset({"rag", "overfitting"})
    )
    return SingleToolAgent(tool=tool, planner=planner), calls


class TestDirectReplyPath:
    def test_greeting_never_calls_the_tool(self) -> None:
        agent, calls = _fake_agent(
            ToolResult(tool_name="x", arguments={}, ok=True, output={"answer": "unused"})
        )
        turn = agent.handle("hi!")
        assert turn.called_a_tool is False
        assert turn.tool_result is None
        assert calls == []
        assert len(turn.final_reply) > 0


class TestToolCallSuccessPath:
    def test_grounded_answer_with_sources_is_rendered(self) -> None:
        fake_result = ToolResult(
            tool_name="query_knowledge_base",
            arguments={"question": "What is RAG?"},
            ok=True,
            output={
                "answer": "RAG combines retrieval with generation.",
                "sources": ["Retrieval-Augmented Generation (RAG)"],
                "grounded": True,
            },
        )
        agent, calls = _fake_agent(fake_result)
        turn = agent.handle("What is RAG?")
        assert turn.called_a_tool is True
        assert calls == [{"question": "What is RAG?"}]
        assert "RAG combines retrieval with generation." in turn.final_reply
        assert "Retrieval-Augmented Generation (RAG)" in turn.final_reply

    def test_ungrounded_answer_includes_a_caveat(self) -> None:
        fake_result = ToolResult(
            tool_name="query_knowledge_base",
            arguments={"question": "What is RAG?"},
            ok=True,
            output={"answer": "Not sure.", "sources": [], "grounded": False},
        )
        agent, _ = _fake_agent(fake_result)
        turn = agent.handle("What is RAG?")
        assert "not confidently grounded" in turn.final_reply.lower()


class TestToolCallFailurePath:
    def test_tool_argument_error_is_surfaced_honestly(self) -> None:
        fake_result = ToolResult(
            tool_name="query_knowledge_base",
            arguments={"question": "What is RAG?", "n_results": 20},
            ok=False,
            error="parameter 'n_results' must be <= 10, got 20",
        )
        agent, _ = _fake_agent(fake_result)
        turn = agent.handle("Using 20 results, what is RAG?")
        assert turn.called_a_tool is True
        assert turn.tool_result is not None
        assert turn.tool_result.ok is False
        assert "couldn't get an answer" in turn.final_reply.lower()
        assert "n_results" in turn.final_reply

    def test_turn_is_json_serializable(self) -> None:
        import json

        fake_result = ToolResult(
            tool_name="query_knowledge_base", arguments={"question": "x"}, ok=True, output={}
        )
        agent, _ = _fake_agent(fake_result)
        turn = agent.handle("What is RAG?")
        json.dumps(turn.to_dict())  # must not raise


class TestRealEndToEndAgent:
    """Real integration tests against the actual Milestone 25 RAG API."""

    def test_in_domain_question_gets_a_real_grounded_reply(self) -> None:
        agent = build_default_agent(RagQueryTool())
        turn = agent.handle("What is retrieval-augmented generation?")
        assert turn.called_a_tool is True
        assert turn.tool_result is not None
        assert turn.tool_result.ok is True
        assert len(turn.final_reply) > 0
        assert "source" in turn.final_reply.lower()

    def test_small_talk_gets_a_direct_reply_with_no_real_tool_call(self) -> None:
        agent = build_default_agent(RagQueryTool())
        turn = agent.handle("hello!")
        assert turn.called_a_tool is False

    def test_off_topic_question_is_honestly_declined_without_calling_the_tool(self) -> None:
        agent = build_default_agent(RagQueryTool())
        turn = agent.handle("What's the capital of France?")
        assert turn.called_a_tool is False
        assert "doesn't look like something" in turn.final_reply.lower()

    def test_explicit_n_results_argument_reaches_the_real_api(self) -> None:
        agent = build_default_agent(RagQueryTool())
        turn = agent.handle("Using 1 results, what is overfitting?")
        assert turn.called_a_tool is True
        assert turn.plan.arguments.get("n_results") == 1  # type: ignore[union-attr]
        assert turn.tool_result is not None
        assert turn.tool_result.ok is True
