"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-27/31-45:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/tests
need under one stable import surface.

Milestone 47 ("Capstone build part 1: core service skeleton + integration
tests scaffolding") is the first session of the Milestone 46 design doc's
47-56 build plan (`projects/35-capstone-design-doc/README.md`). It does not
wire in any real tool yet -- that's Milestones 48 (RAG), 49 (agent/planning
layer) and 50 (the new diagnosis tool). This milestone's only job is the
top-level graph's *control flow*:

    START -> security_gate -> (conditional) -> blocked_render -> END
                            -> (conditional) -> route -> act -> audit_output -> END

reusing, completely unchanged:
  - Milestone 43's `scan_text`/`redact_matches`/`RiskLevel`/
    `InjectionScanResult` (direct prompt-injection detection) and
    `scan_rag_answer`/`OutputScanResult` (output auditing) -- the exact
    same `security_gate`/`audit_output` nodes Milestone 45's
    `capstone_graph.py` already proved work at the top level.
  - Milestone 33's `langgraph_shim` (`StateGraph`/`START`/`END`/
    `GraphRecursionError`) -- this project's `capstone_graph.py` builds
    *another* top-level graph with this same shim (a third project to do
    so, after Milestones 34's recovery graph and Milestone 45's own
    top-level graph).
  - Milestone 27's `Tracer`/`TraceEvent` (per-step structured tracing),
    so every node this milestone adds is traced from day one, the same
    "prove completeness before adding real tool calls" discipline
    Milestone 38 established.
  - Milestone 32's `_find_arithmetic_expression` (Milestone 32's own
    `multi_tool_planner.py` private helper, reused the same way Milestone
    32's own module reuses Milestone 31's private helpers) and Milestone
    31's `_looks_like_a_question`, so the new `route` node's "is this
    arithmetic" and "is this a question" checks are not reinvented.

What's genuinely new in this project (`src/routing.py`, `src/
capstone_graph.py`): a **3-way route node** that decides between
`"calculate"`, `"diagnosis_request"`, and `"research_question"` (falling
back to `"chitchat"` for anything else) -- no prior milestone ever routed
across a *structured-numeric-input* tool (the Phase 1 classifier,
Milestone 50) and two free-text tools (calculator, RAG) at once; Milestone
32's own router only ever chose between the latter two. See `routing.py`'s
module docstring for the real, tested decision boundary, including the
adversarial case the Milestone 46 design doc flagged in advance (a
question *about* the clinical domain that is not actually a classification
request).
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M20_ROOT = _PORTFOLIO_ROOT / "20-tool-using-agent-basics"
_M21_ROOT = _PORTFOLIO_ROOT / "21-multi-tool-agent"
_M22_ROOT = _PORTFOLIO_ROOT / "22-langgraph-agent"
_M27_ROOT = _PORTFOLIO_ROOT / "27-agent-observability"
_M32_ROOT = _PORTFOLIO_ROOT / "32-agent-prompt-injection-defense"

for _p in (
    _M20_ROOT / "src",
    _M21_ROOT / "src",
    _M22_ROOT / "src",
    _M27_ROOT / "src",
    _M32_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from function_calling import _looks_like_a_question  # noqa: E402
from injection_detector import (  # noqa: E402
    InjectionCategory,
    InjectionScanResult,
    RiskLevel,
    scan_text,
)
from injection_detector import redact_matches as _redact_matches  # noqa: E402
from langgraph_shim import END, START, CompiledGraph, GraphRecursionError, StateGraph  # noqa: E402
from multi_tool_planner import _find_arithmetic_expression  # noqa: E402
from output_scanner import OutputScanResult, scan_rag_answer  # noqa: E402
from tracer import TraceEvent, Tracer  # noqa: E402

# Re-exported under a public (non-underscore) name for this project's own
# modules/tests -- the leading underscore in the source modules reflects
# *their* project's internal convention (a private helper those projects'
# own planners use), not a signal that reuse from here is discouraged; the
# same "import a sibling project's underscore-prefixed helper directly"
# pattern is already established by `multi_tool_planner.py` itself (which
# imports `function_calling`'s own private helpers the same way).
redact_matches = _redact_matches
find_arithmetic_expression = _find_arithmetic_expression
looks_like_a_question = _looks_like_a_question

__all__ = [
    "END",
    "START",
    "CompiledGraph",
    "GraphRecursionError",
    "InjectionCategory",
    "InjectionScanResult",
    "OutputScanResult",
    "RiskLevel",
    "StateGraph",
    "TraceEvent",
    "Tracer",
    "find_arithmetic_expression",
    "looks_like_a_question",
    "redact_matches",
    "scan_rag_answer",
    "scan_text",
]
