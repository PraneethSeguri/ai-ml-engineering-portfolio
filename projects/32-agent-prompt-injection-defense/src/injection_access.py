"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-31: inserts the
`src/` directories of the projects this one depends on onto `sys.path` and
re-exports the symbols this project's own modules/scripts/tests need under
one stable import surface.

Milestone 43 is additive like every prior one: it imports Milestone 31's
`RagQueryTool`/`ToolResult`/`ToolSpec`/`ToolArgumentError` and Milestone
32's `CalculatorTool` completely unchanged (no edits to either project) to
wrap with this project's new sanitizing layer, plus Milestone 19's
`RagPipeline` directly (not just through `RagQueryTool`) so this project's
tests can build a real pipeline, inject a real malicious document chunk
into its real vector store, and prove the indirect-injection defense
against a genuine retrieval -- not a mocked one.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"
_M20_ROOT = _PORTFOLIO_ROOT / "20-tool-using-agent-basics"
_M21_ROOT = _PORTFOLIO_ROOT / "21-multi-tool-agent"

for _p in (_M21_ROOT / "src", _M20_ROOT / "src", _M09_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from calculator_tool import CalculatorTool  # noqa: E402
from pipeline import RagAnswer, RagPipeline  # noqa: E402
from tools import (  # noqa: E402
    RagQueryTool,
    ToolArgumentError,
    ToolExecutionError,
    ToolParameter,
    ToolResult,
    ToolSpec,
)

__all__ = [
    "CalculatorTool",
    "RagAnswer",
    "RagPipeline",
    "RagQueryTool",
    "ToolArgumentError",
    "ToolExecutionError",
    "ToolParameter",
    "ToolResult",
    "ToolSpec",
]
