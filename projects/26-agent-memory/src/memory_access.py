"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27/31-36:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 37 ("Memory/state for agents") does not rebuild the planner, the
tools, the error-recovery graph, or the task decomposer -- it reuses
Milestone 36's `PlanningAgent`/`build_default_planning_agent` unchanged as
the thing that actually answers a (possibly reference-resolved) message.
What's new in this project is `conversation_memory.py` (the short-term
state itself: last numeric result, last knowledge-base topic, full turn
history, and an explicit `reset()`), `reference_resolution.py` (detecting
and resolving a "that"/"it" follow-up into a plain message the existing
planner already knows how to handle), and `conversational_agent.py` (the
thin orchestration layer tying the two together across turns).

This module imports directly from Milestone 36's `planning_access`/
`planning_agent` (not reaching further back), the same "skip no layer"
discipline Milestone 36 itself used when it imported via Milestone 35's
`integration_access` instead of reaching past it to Milestone 34.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M25_ROOT = _PORTFOLIO_ROOT / "25-planning-agent"

for _p in (_M25_ROOT / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from planning_access import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    CalculatorTool,
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    run_recovery_agent,
)
from planning_agent import (  # noqa: E402
    PlanningAgent,
    PlanningResult,
    SubtaskResult,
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
    "run_recovery_agent",
]
