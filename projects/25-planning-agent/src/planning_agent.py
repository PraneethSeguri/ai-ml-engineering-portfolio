"""Milestone 36: `PlanningAgent` -- runs `task_decomposer.decompose_into_
subtasks()` on an incoming message, then executes each resulting sub-task
through Milestone 34's existing, unchanged single-turn error-recovery graph
(via this project's own `planning_access.py`), and synthesizes one combined
reply out of the individual sub-task replies.

This is deliberately a thin orchestration layer, not a new planner or a new
graph. Milestones 31-35 already solved "given one request, which tool (if
any) should handle it, with retries/fallback on failure" -- this milestone's
real, new job is the layer *above* that: "given one message that might
secretly be N requests, split it into N requests and run each one through
the thing that already knows how to answer a single request." Reusing the
full retry/fallback graph per sub-task (rather than calling tools directly)
means a multi-step request gets the exact same resilience per step that a
single-step request already gets -- a sub-task whose tool times out still
retries and falls back gracefully, it doesn't just crash the whole plan.

**Single-sub-task pass-through, by design.** When `decompose_into_subtasks`
returns exactly one sub-task (i.e. the message wasn't actually multi-step),
`PlanningAgent.run()`'s `final_reply` is *exactly* `run_recovery_agent`'s own
`final_reply` for that message -- not a synthesized "1. ..." wrapper around
a single item. This keeps `PlanningAgent` a strict superset of Milestone
34's agent: every single-step conversation Milestones 31-35's test suites
already cover keeps behaving identically through this new layer, which is
exactly what `tests/test_planning_agent.py`'s own parity test asserts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from planning_access import (
    DEFAULT_MAX_RETRIES,
    CalculatorTool,
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    build_default_recovery_agent_graph,
    run_recovery_agent,
)
from task_decomposer import decompose_into_subtasks


@dataclass(frozen=True)
class SubtaskResult:
    """The outcome of running one decomposed sub-task through the
    single-turn error-recovery graph."""

    subtask: str
    tool_name: str | None
    ok: bool
    reply: str
    retries_exhausted: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "subtask": self.subtask,
            "tool_name": self.tool_name,
            "ok": self.ok,
            "reply": self.reply,
            "retries_exhausted": self.retries_exhausted,
        }


@dataclass(frozen=True)
class PlanningResult:
    """The full outcome of `PlanningAgent.run()`: the original message, how
    it was decomposed, each sub-task's individual outcome, and the final
    synthesized reply actually shown to the user."""

    original_message: str
    subtasks: list[str]
    subtask_results: list[SubtaskResult]
    final_reply: str
    is_multi_step: bool = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "is_multi_step", len(self.subtasks) > 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_message": self.original_message,
            "subtasks": list(self.subtasks),
            "is_multi_step": self.is_multi_step,
            "subtask_results": [r.to_dict() for r in self.subtask_results],
            "final_reply": self.final_reply,
        }


def _subtask_outcome(subtask: str, state: dict[str, Any]) -> SubtaskResult:
    tool_result: ToolResult | None = state.get("tool_result")
    retries_exhausted = bool(state.get("retries_exhausted", False))
    if tool_result is None:
        # No tool was called at all -- a `DirectReply` plan (small talk, or
        # a message neither tool's domain covers). That's not a *failure*
        # of the sub-task, it's a correctly-recognized "no tool needed"
        # outcome, so it's reported as ok.
        ok = True
        tool_name = None
    else:
        ok = tool_result.ok and not retries_exhausted
        tool_name = tool_result.tool_name
    return SubtaskResult(
        subtask=subtask,
        tool_name=tool_name,
        ok=ok,
        reply=state.get("final_reply", ""),
        retries_exhausted=retries_exhausted,
    )


def synthesize_final_reply(subtask_results: list[SubtaskResult]) -> str:
    """Combine 2+ sub-task replies into one numbered, ordered reply so the
    user can see which answer corresponds to which part of their original
    request. (Exactly one sub-task never reaches this function -- see
    `PlanningAgent.run()`'s pass-through branch.)"""
    lines = [f"{i}. {result.reply}" for i, result in enumerate(subtask_results, start=1)]
    return "\n".join(lines)


class PlanningAgent:
    """Decomposes a message into sub-tasks and answers each one via
    Milestone 34's error-recovery graph, built once (same "no per-call
    setup cost" discipline every agent/tool in this repo follows) and
    reused across every call to `run()`."""

    def __init__(self, graph: Any | None = None, max_retries: int = DEFAULT_MAX_RETRIES) -> None:
        if graph is None:
            default_tools = {
                MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
                MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
            }
            graph = build_default_recovery_agent_graph(default_tools, max_retries=max_retries)
        self._graph = graph
        self._max_retries = max_retries

    def run(self, message: str) -> PlanningResult:
        subtasks = decompose_into_subtasks(message)
        results = [
            _subtask_outcome(subtask, run_recovery_agent(self._graph, subtask, self._max_retries))
            for subtask in subtasks
        ]
        if len(results) == 1:
            final_reply = results[0].reply
        else:
            final_reply = synthesize_final_reply(results)
        return PlanningResult(
            original_message=message,
            subtasks=subtasks,
            subtask_results=results,
            final_reply=final_reply,
        )


def build_default_planning_agent(
    tools: dict[str, Any], max_retries: int = DEFAULT_MAX_RETRIES
) -> PlanningAgent:
    """Build a `PlanningAgent` wired with the real default tools
    (`CalculatorTool` + `RagQueryTool`), the same construction shape
    Milestones 32-35 use for their own `build_default_*` helpers."""
    graph = build_default_recovery_agent_graph(tools, max_retries=max_retries)
    return PlanningAgent(graph=graph, max_retries=max_retries)
