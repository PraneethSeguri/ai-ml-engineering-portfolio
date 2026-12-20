"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27/31-32:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 33 ("LangGraph project") models Milestone 32's `MultiToolAgent`
as an explicit graph -- it does not rebuild the planner or the tools, it
reuses Milestone 32's `MultiToolPlanner`, `CalculatorTool`, and (via
Milestone 32's own `tool_access.py`) Milestone 31's `RagQueryTool`,
`FunctionCall`, `DirectReply`, `ToolResult`, and `derive_topic_keywords`,
all unchanged.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M21_ROOT = _PORTFOLIO_ROOT / "21-multi-tool-agent"

for _p in (_M21_ROOT / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from calculator_tool import CalculatorTool  # noqa: E402
from multi_tool_planner import MultiToolPlanner  # noqa: E402
from tool_access import (  # noqa: E402
    DirectReply,
    FunctionCall,
    RagQueryTool,
    ToolResult,
    derive_topic_keywords,
)

__all__ = [
    "CalculatorTool",
    "DirectReply",
    "FunctionCall",
    "MultiToolPlanner",
    "RagQueryTool",
    "ToolResult",
    "derive_topic_keywords",
]
