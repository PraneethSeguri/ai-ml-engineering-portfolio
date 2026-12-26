"""Milestone 45: `SecurityGuardedTool` -- a thin, `ToolResult`-contract-
preserving adapter around Milestone 43's `SanitizingTool`, so a security-
guarded tool can be dropped straight into Milestone 34's unchanged
`build_default_recovery_agent_graph(tools)` seam with zero changes to that
graph.

**Why an adapter is needed at all.** Milestone 43's `SanitizingTool.call()`
returns a `GuardedToolResult` -- a strictly richer object than the
`ToolResult` every graph/planner in Milestones 31-40 was written against
(`execute_tool_node` reads `result.output`, `result.ok`, `result.error`
directly off whatever `tool.call()` returns). `GuardedToolResult` has `.ok`
but no `.output` attribute at all, so handing one straight to the
unmodified recovery graph would be a real `AttributeError` at render time,
not a theoretical concern -- this is caught directly by
`tests/test_security_guarded_tool.py::test_blocked_call_is_ordinary_not_transient_failure`.

**What this adapter preserves vs. changes, stated explicitly:**
  - A **blocked** call (malicious input) becomes a plain
    `ToolResult(ok=False, error=...)` -- an *ordinary*, non-retryable
    failure in Milestone 34's own vocabulary (the tool call never even
    reached the real tool, so retrying it would just get blocked again;
    retrying a deterministic failure can't succeed, the same honesty rule
    Milestone 33 established for division-by-zero). This is the one
    deliberate behavior choice this adapter makes: Milestone 43's own
    `SanitizingTool` never raised an exception for a block either, so this
    matches its existing "don't pretend a block is a crash" posture.
  - A **sanitized** (suspicious-but-redacted) or **allowed** (clean) call
    passes straight through to the real tool and returns the real tool's
    own `ToolResult`, completely unchanged -- `execute_tool_node`,
    `output_validation.py`'s per-tool validators, and `render_node` all see
    exactly what they would have seen without this wrapper in front.
  - Every decision (block/sanitize/allow, which categories were flagged,
    the full per-argument scan) is appended to `self.audit_log` as the
    real `GuardedToolResult`, so a caller that *does* want the full
    security picture (this project's `capstone_graph.py` and
    `capstone_api.py`) can still read it -- nothing is thrown away, it's
    just kept out of the hot path the graph itself walks.
"""
from __future__ import annotations

from typing import Any, Protocol

from capstone_access import GuardedToolResult, SanitizingAction, SanitizingTool, ToolResult


class _CallableTool(Protocol):
    spec: Any

    def call(self, arguments: dict[str, Any]) -> ToolResult: ...


class SecurityGuardedTool:
    """Wraps `inner_tool` with Milestone 43's prompt-injection scanning,
    re-exposing a plain `ToolResult`-returning `.call()` so this tool can
    be used anywhere Milestones 31-40 expect a `Tool` (same `spec`/`call`
    duck-typed contract `TracedTool` already preserves) -- most directly,
    as a value in the `tools: dict[str, Tool]` passed to
    `build_default_recovery_agent_graph`/`build_default_planning_agent`.
    """

    def __init__(self, inner_tool: _CallableTool) -> None:
        self._sanitizing = SanitizingTool(inner_tool)
        self.spec = inner_tool.spec
        self.audit_log: list[GuardedToolResult] = []

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        guarded = self._sanitizing.call(arguments)
        self.audit_log.append(guarded)

        if guarded.action is SanitizingAction.BLOCKED:
            return ToolResult(
                tool_name=self.spec.name,
                arguments=arguments,
                ok=False,
                error=guarded.error,
            )

        # SANITIZED or ALLOWED: `guarded.inner_result` is the real tool's
        # own `ToolResult`, untouched -- forward it exactly as the real
        # tool produced it.
        return guarded.inner_result

    def last_scan(self) -> GuardedToolResult | None:
        """The most recent `GuardedToolResult` this tool recorded, or
        `None` if `.call()` has never been invoked -- the convenience seam
        `capstone_graph.py`'s `audit_output` node uses to attach
        per-turn security metadata without re-scanning anything."""
        return self.audit_log[-1] if self.audit_log else None

    def reset_audit_log(self) -> None:
        self.audit_log.clear()
