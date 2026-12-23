"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-27/31-39:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 40 ("API layer for the Phase 3 agent") does not rebuild the
planner, the tools, the error-recovery graph, the task decomposer, the
conversational-memory layer, or the tracing layer -- it reuses Milestone
37's `ConversationalAgent`/`ConversationMemory` (via Milestone 26's own
`memory_access.py`) and Milestone 38's `Tracer`/`TracedTool` (via
Milestone 27's own modules) completely unchanged as the two things this
project composes. This is the same "skip no layer, reach into every
sibling this milestone genuinely needs" discipline Milestone 38 used when
it imported both `memory_access` (for the agent) and its own new
`tracer`/`traced_tool` modules side by side.

What's genuinely new in this project (`src/traced_conversational_agent.py`,
`src/session_store.py`, `src/api_schemas.py`, `src/agent_api_app.py`) is: (1) a thin
glue class that builds a per-session `ConversationalAgent` out of
`TracedTool`-wrapped *shared* tool instances so each session gets its own
clean trace and memory without re-paying Milestone 25's real RAG-pipeline
build cost per session, and (2) a hardened Flask API (rate limiting,
request-size limits, structured logging -- imported unchanged from
Milestone 01's `service` package, the same way Milestone 25's
`engine_access.py` did it) exposing that agent as a multi-turn,
session-based HTTP service.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"
_M26_ROOT = _PORTFOLIO_ROOT / "26-agent-memory"
_M27_ROOT = _PORTFOLIO_ROOT / "27-agent-observability"

for _p in (
    _M01_ROOT,  # so `from service.middleware import ...` / `from service.logging_config import ...` resolve
    _M26_ROOT / "src",
    _M27_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from conversation_memory import ConversationMemory, ConversationTurn  # noqa: E402
from conversational_agent import ConversationalAgent  # noqa: E402
from memory_access import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    CalculatorTool,
    MultiToolPlanner,
    PlanningAgent,
    RagQueryTool,
    build_default_planning_agent,
)
from service.logging_config import configure_logging, monotonic_ms, new_request_id  # noqa: E402
from service.middleware import RateLimiter, RateLimitExceededError  # noqa: E402
from traced_tool import TracedTool  # noqa: E402
from tracer import TraceEvent, Tracer  # noqa: E402

__all__ = [
    "CalculatorTool",
    "ConversationMemory",
    "ConversationTurn",
    "ConversationalAgent",
    "DEFAULT_MAX_RETRIES",
    "MultiToolPlanner",
    "PlanningAgent",
    "RagQueryTool",
    "RateLimitExceededError",
    "RateLimiter",
    "TraceEvent",
    "Tracer",
    "TracedTool",
    "build_default_planning_agent",
    "configure_logging",
    "monotonic_ms",
    "new_request_id",
]
