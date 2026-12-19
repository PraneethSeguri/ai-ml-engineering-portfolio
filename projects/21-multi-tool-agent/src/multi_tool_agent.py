"""Milestone 32: `MultiToolAgent` -- the real extension of Milestone 31's
`SingleToolAgent` this milestone's roadmap entry names explicitly ("Multi-
tool agent: 2-3 tools, tested tool selection logic").

`SingleToolAgent` already took its one tool as a constructor argument
specifically so it wasn't hard-coded to `RagQueryTool` -- but its `handle()`
method still only knows how to call *one* tool (`self._tool`), because a
`FunctionCall`'s `name` field was never actually checked against anything.
`MultiToolAgent` is the real generalization: it holds a `dict[str, Tool]`
keyed by tool name, and `handle()` dispatches each planned `FunctionCall` to
the tool whose name matches -- the one genuinely new piece of agent-loop
logic a multi-tool agent needs beyond what `SingleToolAgent` already had.

Everything else about the loop (plan -> validate -> execute -> render,
returning a full `AgentTurn` for auditability) is the same shape as
Milestone 31's, by design -- this project extends, it does not reinvent.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from multi_tool_planner import MultiToolPlanner
from tool_access import DirectReply, FunctionCall, ToolResult


class Tool(Protocol):
    """The minimal interface `MultiToolAgent` needs from a tool: a spec
    (for the planner) and a real `call()` (for execution). Identical to
    Milestone 31's `Tool` protocol -- both `RagQueryTool` and
    `CalculatorTool` already satisfy it unchanged."""

    spec: Any

    def call(self, arguments: dict[str, Any]) -> ToolResult: ...


class UnknownToolError(RuntimeError):
    """Raised when a planned `FunctionCall` names a tool this agent wasn't
    given. In a real system this would signal a genuine LLM/planner bug (it
    hallucinated a tool name) rather than a user-input problem, so it is
    raised, not swallowed into an `AgentTurn`'s normal failure path -- the
    same "fail loudly on an internal consistency violation" discipline this
    repo already uses elsewhere (e.g. Milestone 20's `TITLE_TO_DOC_ID`
    lookup)."""


@dataclass(frozen=True)
class AgentTurn:
    """Everything that happened for one user message, in order. Same shape
    as Milestone 31's `AgentTurn`, with one addition: `tool_name` records
    *which* tool (if any) was selected, which is the one new fact worth
    recording once there's more than one tool to choose between."""

    user_message: str
    plan: FunctionCall | DirectReply
    tool_result: ToolResult | None
    final_reply: str

    @property
    def called_a_tool(self) -> bool:
        return isinstance(self.plan, FunctionCall)

    @property
    def tool_name(self) -> str | None:
        return self.plan.name if isinstance(self.plan, FunctionCall) else None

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


class MultiToolAgent:
    """Wires one `MultiToolPlanner` to a named set of `Tool`s and runs the
    full plan -> select -> validate -> execute -> render loop for each
    incoming message."""

    def __init__(self, tools: dict[str, Tool], planner: MultiToolPlanner) -> None:
        if not tools:
            raise ValueError("MultiToolAgent requires at least one tool")
        self._tools = tools
        self._planner = planner

    @property
    def tool_names(self) -> frozenset[str]:
        return frozenset(self._tools)

    def handle(self, user_message: str) -> AgentTurn:
        plan = self._planner.plan(user_message)

        if isinstance(plan, DirectReply):
            return AgentTurn(
                user_message=user_message, plan=plan, tool_result=None, final_reply=plan.text
            )

        tool = self._tools.get(plan.name)
        if tool is None:
            raise UnknownToolError(
                f"planner selected unknown tool '{plan.name}'; known tools: "
                f"{sorted(self._tools)}"
            )

        result = tool.call(plan.arguments)
        final_reply = self._render_final_reply(plan.name, result)
        return AgentTurn(
            user_message=user_message, plan=plan, tool_result=result, final_reply=final_reply
        )

    @staticmethod
    def _render_final_reply(tool_name: str, result: ToolResult) -> str:
        if not result.ok:
            return f"I couldn't get an answer: {result.error}"

        if tool_name == MultiToolPlanner.CALCULATE_TOOL_NAME:
            expression = result.output.get("expression", result.arguments.get("expression", ""))
            value = result.output.get("result")
            return f"{expression} = {value}"

        # query_knowledge_base (or any future RAG-shaped tool) -- same
        # rendering Milestone 31's SingleToolAgent used.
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


def build_default_agent(tools: dict[str, Tool]) -> MultiToolAgent:
    """Build a `MultiToolAgent` wired to `tools` (keyed by tool name) with a
    planner whose known-topic keywords are derived from the real indexed
    corpus (Milestone 31's `topics.derive_topic_keywords()`), not hand-typed.
    """
    from tool_access import derive_topic_keywords

    tool_specs = {name: tool.spec for name, tool in tools.items()}
    planner = MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())
    return MultiToolAgent(tools=tools, planner=planner)
