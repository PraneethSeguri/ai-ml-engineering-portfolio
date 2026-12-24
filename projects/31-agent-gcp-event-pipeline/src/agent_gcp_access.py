"""Milestone 42: cross-project import wiring, the same flat-module
``sys.path``-insert convention every project in this repo already
documents and uses (Milestone 7, Milestone 15, Milestone 29, Milestone 41's
own ``agent_event_access.py``) -- never ``import src.whatever``, for the
exact ``sys`` module-cache collision reason Milestone 29's
``conversational_api_access.py`` documents.

This milestone deliberately reuses, **completely unchanged**:

1. Milestone 40's ``traced_conversational_agent`` (via Milestone 29's
   ``conversational_api_access``, which itself cascades into Milestones
   01/20/26/27/36/37/38 through its own ``sys.path`` inserts) -- "the agent
   pipeline" the roadmap asks this milestone's GCP event-driven piece to be
   triggered by. Identical agent as Milestone 41's AWS version, which is
   the point: this milestone demonstrates the *same* real workload running
   over a *different* cloud's event-driven primitives, not a new agent.
2. Milestone 41's own ``build_agent_turn_event``/``parse_agent_turn_event``
   JSON event-shape functions (``projects/30-agent-event-pipeline/src/
   agent_turn_events.py``) -- the event *payload* an agent turn produces is
   a cloud-agnostic JSON fact ("turn N used tool T"); only the *transport*
   envelope around it differs between AWS (plain string SQS message body)
   and GCP (base64-encoded Pub/Sub message data inside a CloudEvent), which
   is exactly what this milestone's own ``agent_turn_events_gcp.py`` adds
   on top, without re-deriving the JSON shape itself.

No class or function in either reused branch is modified.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M29_ROOT = _PORTFOLIO_ROOT / "29-agent-api-service"
_M30_ROOT = _PORTFOLIO_ROOT / "30-agent-event-pipeline"

for _p in (
    _M29_ROOT / "src",
    _M30_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from agent_turn_events import (  # noqa: E402
    AgentTurnEventError,
    build_agent_turn_event,
    parse_agent_turn_event,
)
from conversational_api_access import (  # noqa: E402
    CalculatorTool,
    ConversationTurn,
    MultiToolPlanner,
    RagQueryTool,
    TraceEvent,
)
from traced_conversational_agent import (  # noqa: E402
    TracedConversationalAgent,
    TracedTurnResult,
    build_traced_conversational_agent,
)

__all__ = [
    "AgentTurnEventError",
    "CalculatorTool",
    "ConversationTurn",
    "MultiToolPlanner",
    "RagQueryTool",
    "TraceEvent",
    "TracedConversationalAgent",
    "TracedTurnResult",
    "build_agent_turn_event",
    "build_traced_conversational_agent",
    "parse_agent_turn_event",
]
