"""Milestone 31: `SingleToolAgent` -- the actual agent loop.

A real single-tool-calling agent's loop is: read the user's message -> ask
the model whether/how to call the tool -> if a tool call was planned,
validate + execute it against the real tool -> turn the tool's real result
(or real failure) into a final natural-language reply -> return one
`AgentTurn` recording every step, so the whole decision is auditable, not
just the final text (this is also deliberately the seed for Milestone 38's
planned "agent observability" trace -- `AgentTurn` is already shaped to be
promoted to a full step-by-step trace later without a breaking change).

This module intentionally contains **no** knowledge of a specific tool
beyond the generic `Tool` protocol below -- the one real tool it is wired
up with in this project (`RagQueryTool`) is supplied by the caller
(`build_default_agent()` / the demo script / the tests), not imported
directly here, so `SingleToolAgent` itself is honestly single-tool *by
configuration*, not by hard-coding, which is what makes Milestone 32
("multi-tool agent") a real extension of this class rather than a rewrite.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from function_calling import DirectReply, FunctionCall, FunctionCallPlanner
from tools import ToolResult


class Tool(Protocol):
    """The minimal interface `SingleToolAgent` needs from a tool: a spec
    (for the planner) and a real `call()` (for execution)."""

    spec: Any

    def call(self, arguments: dict[str, Any]) -> ToolResult: ...


@dataclass(frozen=True)
class AgentTurn:
    """Everything that happened for one user message, in order."""

    user_message: str
    plan: FunctionCall | DirectReply
    tool_result: ToolResult | None
    final_reply: str

    @property
    def called_a_tool(self) -> bool:
        return isinstance(self.plan, FunctionCall)

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_message": self.user_message,
            "plan": (
                self.plan.to_dict()
                if isinstance(self.plan, FunctionCall)
                else {"direct_reply": self.plan.text}
            ),
            "tool_result": self.tool_result.to_dict() if self.tool_result else None,
            "final_reply": self.final_reply,
        }


class SingleToolAgent:
    """Wires one `FunctionCallPlanner` to one `Tool` and runs the full
    plan -> validate -> execute -> render loop for each incoming message."""

    def __init__(self, tool: Tool, planner: FunctionCallPlanner) -> None:
        self._tool = tool
        self._planner = planner

    def handle(self, user_message: str) -> AgentTurn:
        plan = self._planner.plan(user_message)

        if isinstance(plan, DirectReply):
            return AgentTurn(
                user_message=user_message, plan=plan, tool_result=None, final_reply=plan.text
            )

        assert isinstance(plan, FunctionCall)  # noqa: S101 -- narrows the type for mypy/readers
        result = self._tool.call(plan.arguments)
        final_reply = self._render_final_reply(result)
        return AgentTurn(
            user_message=user_message, plan=plan, tool_result=result, final_reply=final_reply
        )

    @staticmethod
    def _render_final_reply(result: ToolResult) -> str:
        if not result.ok:
            # A validation failure (bad arguments, e.g. an out-of-range
            # n_results) and an execution failure (the tool's underlying
            # call failed) are both real, distinct failure modes a
            # production agent must surface honestly rather than silently
            # swallow -- Milestone 34 ("agent error recovery") will build a
            # real retry/fallback policy on top of exactly this signal.
            return f"I couldn't get an answer: {result.error}"

        answer = result.output.get("answer", "")
        sources = result.output.get("sources", [])
        grounded = result.output.get("grounded", False)
        if not grounded:
            return (
                f"{answer}\n\n(Note: this answer was not confidently grounded "
                "in the indexed documents.)"
            )
        if sources:
            return f"{answer}\n\nSource(s): {', '.join(sources)}"
        return answer


def build_default_agent(tool: Tool) -> SingleToolAgent:
    """Build a `SingleToolAgent` wired to `tool` with a planner whose
    known-topic keywords are derived from the real indexed corpus (see
    `topics.py`), not hand-typed."""
    from topics import derive_topic_keywords  # local import: keeps this
    # module importable even if a future caller supplies a different tool
    # backed by a different corpus and wants to build its own planner.

    planner = FunctionCallPlanner(tool_spec=tool.spec, known_topic_keywords=derive_topic_keywords())
    return SingleToolAgent(tool=tool, planner=planner)
