"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27/31-33:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 34 ("Agent error recovery") does not rebuild the planner, the
tools, or the LangGraph shim -- it reuses Milestone 32's `MultiToolPlanner`
and tools (via Milestone 22's own `graph_access.py`) and Milestone 33's
`langgraph_shim` (`StateGraph`/`START`/`END`), all unchanged. What's new in
this project is `output_validation.py`, `timeout_wrapper.py`, and
`recovery_graph.py`.

Named `recovery_access.py` (not `graph_access.py`) deliberately: Milestone
22 already has a module literally named `graph_access.py` on this same
`sys.path`-insert list. Reusing that exact filename here would make
`from graph_access import ...` below resolve to *this* half-initialized
module (Python registers a module in `sys.modules` under its own filename
before executing its body) instead of Milestone 22's, a real self-import
bug this project avoids by giving its wiring module a distinct name.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M22_ROOT = _PORTFOLIO_ROOT / "22-langgraph-agent"

for _p in (_M22_ROOT / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from graph_access import (  # noqa: E402  (M22's own graph_access, re-exported)
    CalculatorTool,
    DirectReply,
    FunctionCall,
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    derive_topic_keywords,
)
from langgraph_shim import END, START, GraphRecursionError, StateGraph  # noqa: E402

__all__ = [
    "CalculatorTool",
    "DirectReply",
    "END",
    "FunctionCall",
    "GraphRecursionError",
    "MultiToolPlanner",
    "RagQueryTool",
    "START",
    "StateGraph",
    "ToolResult",
    "derive_topic_keywords",
]
