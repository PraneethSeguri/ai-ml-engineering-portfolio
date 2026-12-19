"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27/31:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 32 ("multi-tool agent") is a real *extension* of Milestone 31's
`SingleToolAgent`, not a rewrite -- so rather than copy Milestone 31's own
`RagQueryTool`/`ToolSpec`/`ToolParameter`/`ToolResult`/`FunctionCall`/
`DirectReply` classes, this module imports them from Milestone 31's project
(`projects/20-tool-using-agent-basics/`) unchanged. That project itself
already wires in the real Milestone 25 RAG API and Milestone 16 corpus
loader via its own `agent_access.py`, so importing Milestone 31's modules
transitively pulls in those too -- no need to re-wire them a second time
here.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M20_ROOT = _PORTFOLIO_ROOT / "20-tool-using-agent-basics"

for _p in (_M20_ROOT / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from function_calling import DirectReply, FunctionCall  # noqa: E402
from tools import (  # noqa: E402
    RagQueryTool,
    ToolArgumentError,
    ToolExecutionError,
    ToolParameter,
    ToolResult,
    ToolSpec,
)
from topics import derive_topic_keywords  # noqa: E402

__all__ = [
    "DirectReply",
    "FunctionCall",
    "RagQueryTool",
    "ToolArgumentError",
    "ToolExecutionError",
    "ToolParameter",
    "ToolResult",
    "ToolSpec",
    "derive_topic_keywords",
]
