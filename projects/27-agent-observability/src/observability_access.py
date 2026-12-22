"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-26/31-37:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 38 ("Agent observability") does not rebuild the planner, the
tools, the decomposer, the error-recovery graph, or the conversational
memory layer -- it reuses Milestone 36's `build_default_planning_agent`
(via Milestone 37's own `memory_access.py`) completely unchanged as the
thing being instrumented. `build_default_planning_agent(tools, max_retries)`
is the one existing entry point in this repo's whole Milestones-31-37
chain that already accepts a caller-supplied `tools` dict rather than
building its own tools internally -- exactly the seam this milestone needs
to slot `TracedTool`-wrapped tools into the *unmodified* graph/planner/
decomposer underneath, with no new constructor, no reach-past-layer
import, and no edit to any file below this one.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M26_ROOT = _PORTFOLIO_ROOT / "26-agent-memory"

for _p in (_M26_ROOT / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from memory_access import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    CalculatorTool,
    MultiToolPlanner,
    PlanningAgent,
    PlanningResult,
    RagQueryTool,
    SubtaskResult,
    ToolResult,
    build_default_planning_agent,
)

__all__ = [
    "CalculatorTool",
    "DEFAULT_MAX_RETRIES",
    "MultiToolPlanner",
    "PlanningAgent",
    "PlanningResult",
    "RagQueryTool",
    "SubtaskResult",
    "ToolResult",
    "build_default_planning_agent",
]
