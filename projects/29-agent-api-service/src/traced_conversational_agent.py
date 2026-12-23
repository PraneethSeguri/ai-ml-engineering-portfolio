"""Milestone 40: `TracedConversationalAgent` -- the one new piece of agent
glue this project adds, composing Milestone 37's `ConversationalAgent`
(multi-turn "that"/"it" memory) with Milestone 38's `TracedTool`/`Tracer`
(per-step structured tracing), so a session served over HTTP gets both a
real conversation and a real, inspectable trace of what the agent did on
every turn.

**Why this composition doesn't exist yet.** Milestone 38's `ObservableAgent`
instruments Milestone 36's `PlanningAgent` directly -- it has no "that"/"it"
memory layer above it. Milestone 37's `ConversationalAgent` adds that memory
layer on top of `PlanningAgent` -- but it was never wired with
`TracedTool`-wrapped tools, so it produces no trace. Both milestones reuse
the exact same seam to do their respective jobs:
`build_default_planning_agent(tools, max_retries)` accepts a caller-supplied
`tools: dict[str, Tool]` and `ConversationalAgent.__init__` accepts a
caller-supplied `planning_agent: PlanningAgent`. Chaining those two existing
seams -- wrap tools in `TracedTool`, build a `PlanningAgent` from the
wrapped tools, hand that `PlanningAgent` to `ConversationalAgent` -- gets a
conversational agent whose every tool call (including every retry) is
captured, with zero changes to any class in Milestones 31-38.

**Shared tools, per-session tracer -- stated explicitly.** Milestone 20's
`RagQueryTool` builds the real Milestone 25 RAG API (vector index,
generator, Flask test client) once in its constructor -- expensive, and
the exact reason every agent milestone in this repo builds its tools once
and reuses them across calls. A multi-session HTTP service cannot afford to
rebuild that per session. So the *raw* tools (`CalculatorTool`,
`RagQueryTool`) are built once per process (by `agent_api_app.py`, at `create_app()`
time) and passed in here; what `build_traced_conversational_agent()` builds
fresh *per session* is only the lightweight part -- a `Tracer`, a
`TracedTool` wrapper per raw tool, and the `PlanningAgent`/
`ConversationalAgent` wiring around them (none of which does any real
I/O or indexing work) -- so each session gets a clean, independent trace
and memory without paying Milestone 25's build cost more than once.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from conversational_api_access import (
    DEFAULT_MAX_RETRIES,
    ConversationalAgent,
    ConversationMemory,
    ConversationTurn,
    TracedTool,
    Tracer,
    build_default_planning_agent,
)


@dataclass(frozen=True)
class TracedTurnResult:
    """One `.send()` call's outcome: the real `ConversationTurn` (exactly
    what an untraced `ConversationalAgent.send()` would have produced, by
    the parity guarantee `tests/test_traced_conversational_agent.py`
    checks) paired with the slice of trace events recorded *during that
    one turn* -- the same "events since I last looked" slicing pattern
    Milestone 38's `ObservableRunResult` uses, applied here per-turn
    instead of per-`.run()`-call."""

    turn: ConversationTurn
    trace_events: list[Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn": self.turn.to_dict(),
            "trace": [e.to_dict() for e in self.trace_events],
        }


class TracedConversationalAgent:
    """A `ConversationalAgent` whose tool calls are fully traced. Built
    around *caller-supplied* raw tools (shared, process-wide instances --
    see module docstring) so construction here never re-pays the cost of
    building `RagQueryTool`'s underlying RAG pipeline."""

    def __init__(self, tools: dict[str, Any], max_retries: int = DEFAULT_MAX_RETRIES) -> None:
        self.tracer = Tracer()
        self._traced_tools = {name: TracedTool(tool, self.tracer) for name, tool in tools.items()}
        planning_agent = build_default_planning_agent(self._traced_tools, max_retries=max_retries)
        self._agent = ConversationalAgent(planning_agent=planning_agent)

    @property
    def memory(self) -> ConversationMemory:
        return self._agent.memory

    @property
    def tools(self) -> dict[str, TracedTool]:
        """Exposes the real `TracedTool` instances, the same inspection
        seam Milestone 38's `ObservableAgent.tools` offers, so a test can
        reach the wrapped tool's ground-truth call counter directly."""
        return self._traced_tools

    def reset(self) -> None:
        """Starts a brand-new conversation: clears `ConversationMemory`
        (via the unchanged `ConversationalAgent.reset()`) exactly as
        Milestone 37 defines it. The `Tracer` is deliberately *not*
        cleared -- `tracer.events` stays the complete, ordered record of
        every turn this session has ever taken, reset or not, matching
        Milestone 38's own `Tracer` design note that it is scoped to "one
        agent run (or one whole process)," not to one conversation."""
        self._agent.reset()

    def send(self, message: str) -> TracedTurnResult:
        start_seq = len(self.tracer.events)
        turn = self._agent.send(message)
        return TracedTurnResult(turn=turn, trace_events=list(self.tracer.events[start_seq:]))


def build_traced_conversational_agent(
    tools: dict[str, Any], max_retries: int = DEFAULT_MAX_RETRIES
) -> TracedConversationalAgent:
    """The one factory function `agent_api_app.py`'s session store calls per new
    session -- mirrors the `build_default_*`/`build_*_from_tools` naming
    convention every agent milestone in this repo already uses."""
    return TracedConversationalAgent(tools=tools, max_retries=max_retries)
