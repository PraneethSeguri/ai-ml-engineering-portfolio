"""Milestone 43: the actual *enforcement* layer -- wraps any existing tool
(anything with the `.spec`/`.call(arguments)` shape every tool in this repo
already has, per `tools.py`'s `ToolSpec` contract) with input sanitization
against prompt injection, without changing the wrapped tool at all.

This is the same "transparent wrapper around an existing tool, zero changes
to the wrapped code" pattern Milestone 38's `TracedTool` already established
for observability -- here applied to security instead of tracing, and
composable with it (a `SanitizingTool` can itself be wrapped in a
`TracedTool`, or vice versa, since both only add behavior around the same
`call(arguments) -> ToolResult` seam).

**Policy, in one place:** every string argument a tool receives is scanned
with `injection_detector.scan_text` before the underlying tool ever sees
it.

  - `RiskLevel.MALICIOUS` -> **blocked**. The underlying tool's `call()` is
    never invoked at all -- the real tool-calling-API contract for malware
    scanning and WAF-style input filtering is "fail closed before the
    sensitive operation runs," not "run it and catch the damage after."
  - `RiskLevel.SUSPICIOUS` -> **sanitized and forwarded**. The matched
    injection phrasing is redacted (see `redact_matches`) out of the
    argument value, and the *sanitized* value -- never the raw one -- is
    what the underlying tool actually receives. This preserves a message
    that's mostly a genuine request but happens to also contain a milder
    injection-style phrase, rather than refusing the whole request.
  - `RiskLevel.CLEAN` -> **forwarded unchanged**.

Every decision is recorded on the returned `GuardedToolResult` (which
decision, which scan results) regardless of outcome, so a caller -- this
project's own tests, or a future Milestone 38 `Tracer` -- can audit exactly
what was blocked or sanitized and why, not just whether the final call
succeeded.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from injection_detector import InjectionScanResult, RiskLevel, redact_matches, scan_text


class SanitizingAction(StrEnum):
    ALLOWED = "allowed"
    SANITIZED = "sanitized"
    BLOCKED = "blocked"


class _CallableTool(Protocol):
    spec: Any

    def call(self, arguments: dict[str, Any]) -> Any: ...


@dataclass(frozen=True)
class GuardedToolResult:
    """The outcome of one sanitized tool call -- wraps the underlying
    tool's own `ToolResult` (when the call was actually made) plus the full
    security audit trail for this call."""

    tool_name: str
    original_arguments: dict[str, Any]
    sanitized_arguments: dict[str, Any]
    action: SanitizingAction
    scans: dict[str, InjectionScanResult] = field(default_factory=dict)
    inner_result: Any = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.action is not SanitizingAction.BLOCKED and (
            self.inner_result is None or getattr(self.inner_result, "ok", True)
        )

    def flagged_categories(self) -> frozenset[str]:
        cats: set[str] = set()
        for scan in self.scans.values():
            cats.update(c.value for c in scan.categories)
        return frozenset(cats)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "action": self.action.value,
            "ok": self.ok,
            "original_arguments": self.original_arguments,
            "sanitized_arguments": self.sanitized_arguments,
            "flagged_categories": sorted(self.flagged_categories()),
            "scans": {name: s.to_dict() for name, s in self.scans.items()},
            "inner_result": (
                self.inner_result.to_dict() if hasattr(self.inner_result, "to_dict") else self.inner_result
            ),
            "error": self.error,
        }


class SanitizingTool:
    """Wraps `inner_tool` so every string argument is scanned for prompt
    injection before `inner_tool.call()` ever runs.

    Only `string`-typed parameters declared in `inner_tool.spec.parameters`
    are scanned -- a `CalculatorTool`'s `expression` argument is already
    constrained to a closed arithmetic AST grammar by Milestone 32's own
    `safe_eval_arithmetic` (no English-language instruction phrase can ever
    be valid arithmetic), so injection phrasing inside it would already be
    rejected as an `UnsafeExpressionError` by the inner tool regardless --
    but it is still scanned here too (defense in depth: this layer must not
    assume every present or future tool enforces its own closed grammar as
    strictly as `CalculatorTool` does).
    """

    def __init__(self, inner_tool: _CallableTool) -> None:
        self._inner = inner_tool
        self.spec = inner_tool.spec

    def call(self, arguments: dict[str, Any]) -> GuardedToolResult:
        string_param_names = {p.name for p in self.spec.parameters if p.type == "string"}
        scans: dict[str, InjectionScanResult] = {}
        sanitized_arguments = dict(arguments)
        worst_level = RiskLevel.CLEAN

        for name, value in arguments.items():
            if name not in string_param_names or not isinstance(value, str):
                continue
            result = scan_text(value)
            scans[name] = result
            if result.risk_level is RiskLevel.MALICIOUS:
                worst_level = RiskLevel.MALICIOUS
            elif result.risk_level is RiskLevel.SUSPICIOUS and worst_level is not RiskLevel.MALICIOUS:
                worst_level = RiskLevel.SUSPICIOUS
            if result.is_flagged:
                sanitized_arguments[name] = redact_matches(value, result)

        if worst_level is RiskLevel.MALICIOUS:
            flagged = sorted({c.value for s in scans.values() for c in s.categories})
            return GuardedToolResult(
                tool_name=self.spec.name,
                original_arguments=arguments,
                sanitized_arguments=sanitized_arguments,
                action=SanitizingAction.BLOCKED,
                scans=scans,
                inner_result=None,
                error=(
                    f"blocked: input to tool '{self.spec.name}' matched "
                    f"high-confidence prompt-injection signature(s): {flagged}"
                ),
            )

        call_arguments = sanitized_arguments if worst_level is RiskLevel.SUSPICIOUS else arguments
        inner_result = self._inner.call(call_arguments)
        action = SanitizingAction.SANITIZED if worst_level is RiskLevel.SUSPICIOUS else SanitizingAction.ALLOWED

        return GuardedToolResult(
            tool_name=self.spec.name,
            original_arguments=arguments,
            sanitized_arguments=sanitized_arguments,
            action=action,
            scans=scans,
            inner_result=inner_result,
            error=None,
        )
