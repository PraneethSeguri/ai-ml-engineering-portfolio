"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27/31-34:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 35 ("Agent + RAG integration") is explicitly *not* a rewiring
milestone. As this project's README documents in detail, Milestones 31-34
already route the real Milestone 25 RAG API through `RagQueryTool` as one
of the agent's tools -- the integration already exists and already works.
What this module wires in is exactly what's needed to subject that
*existing* integration to a dedicated, first-class end-to-end test suite:

- Milestone 34's `recovery_graph` (the most capable agent graph built so
  far -- adds real timeout/bad-output retry and graceful fallback on top
  of Milestone 33's plain graph), used unchanged as the thing under test.
- Milestone 21's `CalculatorTool` and Milestone 20's `RagQueryTool`
  (via Milestone 23's own `recovery_access.py`), used unchanged as the
  two real tools the agent chooses between.
- Milestone 18's hand-labeled in-domain/out-of-domain query sets
  (`guardrail_eval_queries.py`), reused unchanged as this project's own
  test fixtures for the *routing*-boundary question this milestone cares
  about (does the agent's planner correctly decide whether a question
  belongs to the RAG tool at all), which is a different question from
  Milestone 29's guardrail question (does the *pipeline* refuse to answer
  once asked). Reusing the same hand-labeled set for both lets the two
  layers be compared honestly rather than re-labeling a second,
  potentially-drifted set.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M18_DATA = _PORTFOLIO_ROOT / "18-rag-guardrails" / "data"
_M21_ROOT = _PORTFOLIO_ROOT / "21-multi-tool-agent"
_M23_ROOT = _PORTFOLIO_ROOT / "23-agent-error-recovery"

for _p in (_M18_DATA, _M21_ROOT / "src", _M23_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from calculator_tool import CalculatorTool  # noqa: E402
from guardrail_eval_queries import IN_DOMAIN_QUERIES, OUT_OF_DOMAIN_QUERIES  # noqa: E402
from recovery_access import (  # noqa: E402
    DirectReply,
    FunctionCall,
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    derive_topic_keywords,
)
from recovery_graph import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    build_default_recovery_agent_graph,
)
from recovery_graph import run as run_recovery_agent  # noqa: E402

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
