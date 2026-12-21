"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27/31-35:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 36 ("Planning agent") does not rebuild the planner, the tools,
or the error-recovery graph -- it reuses Milestone 34's
`build_default_recovery_agent_graph`/`run` (via Milestone 35's own
`integration_access.py`, which is itself a thin re-export of Milestone
34's `recovery_access.py`) unchanged as the thing that answers each
individual sub-task once this project has decomposed a multi-step message
into them. What's new in this project is `task_decomposer.py` (splitting
one message into an ordered list of sub-tasks) and `planning_agent.py`
(running each sub-task through the existing single-turn graph and
synthesizing one combined reply).

This module imports via Milestone 35's `integration_access` rather than
reaching past it to Milestone 34's `recovery_access` directly, for the
same reason Milestone 35 imported via Milestone 34 instead of reaching
past *that* to Milestone 33: each milestone's wiring module is the
documented, stable import surface for everything built before it, and
skipping a layer would leave two different places in the repo claiming to
be "the" entry point for the same underlying graph.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M24_ROOT = _PORTFOLIO_ROOT / "24-agent-rag-integration"

for _p in (_M24_ROOT / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from integration_access import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    IN_DOMAIN_QUERIES,
    OUT_OF_DOMAIN_QUERIES,
    CalculatorTool,
    DirectReply,
    FunctionCall,
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    build_default_recovery_agent_graph,
    derive_topic_keywords,
    run_recovery_agent,
)

__all__ = [
    "CalculatorTool",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_SECONDS",
    "DirectReply",
    "FunctionCall",
    "IN_DOMAIN_QUERIES",
    "MultiToolPlanner",
    "OUT_OF_DOMAIN_QUERIES",
    "RagQueryTool",
    "ToolResult",
    "build_default_recovery_agent_graph",
    "derive_topic_keywords",
    "run_recovery_agent",
]
