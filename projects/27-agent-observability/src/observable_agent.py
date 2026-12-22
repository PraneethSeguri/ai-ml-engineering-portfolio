"""Milestone 38: `ObservableAgent` -- wraps Milestone 36's unchanged
`PlanningAgent` (built via `build_default_planning_agent`, the one seam
documented in `observability_access.py`) with a `Tracer`, so every call to
`.run()` produces a complete, structured, JSON-serializable record of what
the agent actually did: which tool was called, with what arguments, how
many times (including retries), what each attempt returned, and what the
final synthesized reply was.

**What's live vs. what's reconstructed, stated honestly.** Two different
techniques are used here, and they are not interchangeable:

- `"tool_call"` events are *live*: `TracedTool.call()` runs inside the
  exact moment Milestone 34's `execute_tool_node` calls the real tool, so
  its timestamp, duration, arguments, and result are the real ones from
  that real call -- including every retry attempt, in the real order they
  happened, with no gap and no duplicate (`tests/test_observable_agent.py`'s
  completeness tests check this directly against a tool double's own call
  counter, not just "at least one event exists").
- `"decompose"`, `"subtask_result"`, and `"final_reply"` events are
  *reconstructed* immediately before/after the single, unmodified
  `PlanningAgent.run()` call this class makes -- there is no public hook
  inside `PlanningAgent.run()` to observe the moment it calls
  `decompose_into_subtasks()` or synthesizes its final reply, so these
  three events are derived from `PlanningResult` (the exact, authoritative
  output of that call) and timestamped at the moment this wrapper observes
  them, not at the exact internal moment they happened inside
  `PlanningAgent.run()`. For debugging "which tool was called, with what
  arguments, how many times, and what did it return" -- this milestone's
  actual target -- that distinction doesn't matter: the tool-call data is
  exact either way. For a reader who wants to know precisely how many
  microseconds `decompose_into_subtasks()` itself took in isolation, it
  does, and this docstring says so rather than quietly overclaiming it.

No control flow, retry logic, or reply text is changed by any of this --
`tests/test_observable_agent.py::test_traced_and_untraced_runs_agree`
proves a traced run and an untraced `PlanningAgent.run()` of the identical
message produce byte-identical `PlanningResult`s.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from observability_access import (
    DEFAULT_MAX_RETRIES,
    CalculatorTool,
    MultiToolPlanner,
    PlanningResult,
    RagQueryTool,
    build_default_planning_agent,
)
from traced_tool import TracedTool
from tracer import Tracer


@dataclass(frozen=True)
class ObservableRunResult:
    """One `.run()` call's outcome, pairing the real `PlanningResult` with
    the slice of trace events recorded *during that one call* (so calling
    `.run()` twice on the same `ObservableAgent` gives each call its own
    clean trace slice, even though the underlying `Tracer` keeps
    accumulating across the whole agent's lifetime in `agent.tracer.events`)."""

    result: PlanningResult
    trace_events: list[Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "result": self.result.to_dict(),
            "trace": [e.to_dict() for e in self.trace_events],
        }


class ObservableAgent:
    """Instruments a fresh `PlanningAgent` (built internally, with
    `TracedTool`-wrapped tools) and records a structured trace of every
    `.run()` call made through it."""

    def __init__(self, max_retries: int = DEFAULT_MAX_RETRIES) -> None:
        self.tracer = Tracer()
        self._tools = {
            MultiToolPlanner.CALCULATE_TOOL_NAME: TracedTool(CalculatorTool(), self.tracer),
            MultiToolPlanner.RAG_TOOL_NAME: TracedTool(RagQueryTool(), self.tracer),
        }
        self._agent = build_default_planning_agent(self._tools, max_retries=max_retries)

    @property
    def tools(self) -> dict[str, TracedTool]:
        """Exposes the real `TracedTool` instances this agent was built
        with, so a test/caller can swap in a test-double-wrapped tool
        (e.g. `TracedTool(FlakyTool(...), tracer)`) via `build_from_tools()`
        below, or inspect `.wrapped` for ground-truth call counts."""
        return self._tools

    def run(self, message: str) -> ObservableRunResult:
        start_seq = len(self.tracer.events)
        with self.tracer.step("decompose", label="decompose_into_subtasks", inputs={"message": message}) as rec:
            result = self._agent.run(message)
            rec.outputs = {"subtasks": list(result.subtasks), "is_multi_step": result.is_multi_step}
            rec.ok = True
        for i, subtask_result in enumerate(result.subtask_results):
            with self.tracer.step(
                "subtask_result",
                label=f"subtask[{i}]",
                inputs={"subtask": subtask_result.subtask, "index": i},
            ) as rec:
                rec.outputs = subtask_result.to_dict()
                rec.ok = subtask_result.ok
        with self.tracer.step(
            "final_reply", label="final_reply", inputs={"message": message}
        ) as rec:
            rec.outputs = {"final_reply": result.final_reply, "is_multi_step": result.is_multi_step}
            rec.ok = True
        return ObservableRunResult(result=result, trace_events=list(self.tracer.events[start_seq:]))


def build_observable_agent_from_tools(
    tools: dict[str, Any], max_retries: int = DEFAULT_MAX_RETRIES
) -> ObservableAgent:
    """Test/demo seam: build an `ObservableAgent` around *caller-supplied*
    raw tools (e.g. a `FlakyTool` test double wrapping a real
    `CalculatorTool`, instead of `ObservableAgent.__init__`'s own default
    real-tool wiring). Each tool is wrapped in a fresh `TracedTool` that
    shares the returned agent's own `Tracer` -- the same single-tracer
    guarantee `ObservableAgent.__init__` gives its default tools -- so
    `agent.tracer.events` is still the one complete, ordered record of
    every step this agent takes. Used by `tests/test_observable_agent.py`
    to drive the real retry path and verify every retry attempt is
    captured."""
    agent = ObservableAgent.__new__(ObservableAgent)
    agent.tracer = Tracer()
    agent._tools = {name: TracedTool(tool, agent.tracer) for name, tool in tools.items()}
    agent._agent = build_default_planning_agent(agent._tools, max_retries=max_retries)
    return agent
