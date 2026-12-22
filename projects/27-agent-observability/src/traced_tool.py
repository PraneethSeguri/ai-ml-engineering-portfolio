"""Milestone 38: `TracedTool` -- a transparent wrapper around any real tool
(Milestone 21's `CalculatorTool`, Milestone 20's `RagQueryTool`, or a test
double shaped like either) that records one `"tool_call"` trace event per
real `.call()`, including every retry attempt Milestone 34's recovery graph
makes -- not just the final outcome.

**Why wrap the tool and not the graph.** Milestone 34's `execute_tool_node`
(`projects/23-agent-error-recovery/src/recovery_graph.py`) calls
`tool.call(plan.arguments)` once per attempt, up to `max_retries` times,
entirely inside the compiled graph's private closures -- there is no public
hook exposed for "run this after every attempt." But `build_recovery_agent_graph`
(and every default-wiring helper built on top of it, all the way up through
Milestone 37's `ConversationalAgent`) *does* take the `tools: dict[str, Tool]`
it will call as a plain constructor argument. Wrapping each tool once, before
handing it to the existing, completely unmodified graph-building code, gets
a live, per-attempt trace of every real call the graph ever makes -- with
zero changes to any graph/planner/agent code in Milestones 31-37. This is
the same "thin wrapper over an unchanged lower layer" discipline every
milestone in this repo already follows; here the thing being wrapped is a
`Tool`, not an agent.
"""
from __future__ import annotations

from typing import Any, Protocol

from tracer import Tracer


class _ToolProtocol(Protocol):
    spec: Any

    def call(self, arguments: dict[str, Any]) -> Any: ...


class TracedTool:
    """Wraps a real tool. `.spec` passes through unchanged (the planner
    and the graph read it to build `ToolSpec`s / decide routing -- tracing
    must never change what a tool *looks like* to the rest of the agent,
    only observe what happens when it's actually called)."""

    def __init__(self, wrapped: _ToolProtocol, tracer: Tracer) -> None:
        self._wrapped = wrapped
        self._tracer = tracer

    @property
    def spec(self) -> Any:
        return self._wrapped.spec

    @property
    def wrapped(self) -> _ToolProtocol:
        """Exposes the real underlying tool, so a test can reach the
        concrete double (e.g. a `FlakyTool`'s own `.calls` counter) it
        wrapped, to compare ground truth against the trace."""
        return self._wrapped

    def call(self, arguments: dict[str, Any]) -> Any:
        tool_name = getattr(self._wrapped.spec, "name", repr(self._wrapped))
        with self._tracer.step(
            "tool_call", label=tool_name, inputs={"tool_name": tool_name, "arguments": dict(arguments)}
        ) as rec:
            result = self._wrapped.call(arguments)
            rec.outputs = result.to_dict() if hasattr(result, "to_dict") else {"result": result}
            rec.ok = getattr(result, "ok", None)
            rec.error = getattr(result, "error", None)
            return result
