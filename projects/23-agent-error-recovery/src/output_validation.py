"""Milestone 34: output-shape validation for a tool's *successful* result.

Milestones 31-33 only ever treated a tool call as having failed when the
tool itself said so: either `tool.call()` raised an exception, or it
returned `ToolResult(ok=False, ...)`. That misses a real failure mode a
production agent has to guard against -- a tool call that returns
`ok=True` (no exception, no HTTP error, no explicit failure) but whose
`output` payload is malformed: missing a field the agent's `render_node`
needs, or holding a value of the wrong type (e.g. a calculator "result"
that came back as a string, or a RAG answer with `sources` that isn't a
list). A real degraded dependency -- a flaky downstream service, a schema
change, a half-written response -- can produce exactly this: HTTP 200,
valid JSON, wrong shape.

This module is the thing that catches that: one validator function per
known tool name, each returning `None` for a valid output or a short,
human-readable reason string for an invalid one. `recovery_graph.py` calls
the matching validator after every *successful* tool call and treats a
non-`None` reason as a new failure class (`"invalid_output: ..."`), fed
back into the same retry/fallback machinery `timeout_wrapper.py`-detected
timeouts and raised exceptions already use.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

# Tool names are pulled from the real `ToolSpec.name` values (Milestone
# 21's `CalculatorTool.spec.name`, Milestone 20's `RagQueryTool.spec.name`)
# at wiring time in `recovery_graph.py` -- this module only defines the
# validation *logic*, not a hand-typed copy of the name strings, so it
# can't silently drift from the real tool names.


def _is_real_number(value: Any) -> bool:
    """True for an `int`/`float` that isn't secretly a `bool` (a `bool` is
    an `int` subclass in Python -- the same gotcha Milestone 22's
    `schema.py`/Milestone 20's `ToolParameter.validate` already guard
    against, guarded here in the output direction) and isn't NaN/inf
    (a real number a calculator could sensibly report, but one `render_node`
    should never silently format as if it were an ordinary result)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value == value and value not in (float("inf"), float("-inf"))  # noqa: PLR0124 (NaN check)


def validate_calculator_output(output: dict[str, Any]) -> str | None:
    """Validate a `CalculatorTool`-shaped output: `{"expression": str,
    "result": <real number>}`."""
    if "expression" not in output:
        return "missing required field 'expression'"
    if not isinstance(output["expression"], str) or not output["expression"].strip():
        return f"field 'expression' must be a non-empty string, got {output['expression']!r}"
    if "result" not in output:
        return "missing required field 'result'"
    if not _is_real_number(output["result"]):
        return f"field 'result' must be a finite int/float, got {output['result']!r}"
    return None


def validate_rag_output(output: dict[str, Any]) -> str | None:
    """Validate a `RagQueryTool`-shaped output: `{"answer": str,
    "sources": list, "grounded": bool}` (the real Milestone 25 RAG API
    response contract, read directly off `projects/14-rag-api-service/
    src/app.py`)."""
    if "answer" not in output:
        return "missing required field 'answer'"
    if not isinstance(output["answer"], str) or not output["answer"].strip():
        return f"field 'answer' must be a non-empty string, got {output['answer']!r}"
    if "sources" not in output:
        return "missing required field 'sources'"
    if not isinstance(output["sources"], list):
        return f"field 'sources' must be a list, got {type(output['sources']).__name__}"
    if any(not isinstance(s, str) for s in output["sources"]):
        return "field 'sources' must be a list of strings"
    if "grounded" not in output:
        return "missing required field 'grounded'"
    if not isinstance(output["grounded"], bool):
        return f"field 'grounded' must be a bool, got {type(output['grounded']).__name__}"
    return None


def build_output_validators(
    calculator_tool_name: str, rag_tool_name: str
) -> dict[str, Callable[[dict[str, Any]], str | None]]:
    """Wire validators to the *real* tool names in use (never hand-typed
    string literals at the call site), mirroring how `recovery_graph.py`'s
    caller already derives tool names from the real `ToolSpec`s."""
    return {
        calculator_tool_name: validate_calculator_output,
        rag_tool_name: validate_rag_output,
    }
