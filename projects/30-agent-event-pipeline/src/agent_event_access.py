"""Milestone 41: cross-project import wiring, the same flat-module
``sys.path``-insert convention every project in this repo already documents
and uses (Milestone 7's ``index_pipeline.py``, Milestone 15's
``queue_access.py``, Milestone 29's ``conversational_api_access.py``) --
never ``import src.whatever``, because every project in this repo names its
own package ``src`` and Python's module cache is keyed by dotted name, not
filesystem path (see Milestone 29's ``conversational_api_access.py``
docstring for the exact collision this convention avoids).

This milestone is the first to reach into **two** independent branches of
the repo's dependency tree at once and wire them together for the first
time:

1. Milestone 15's ``sqs_storage`` (``SqsBackend``/``SqsQueue``/the real
   visibility-timeout + dead-letter-queue machinery) -- reused completely
   unchanged as the event transport.
2. Milestone 40's ``traced_conversational_agent``/``conversational_api_access``
   (which itself cascades into Milestones 01/20/26/27/36/37/38 via its own
   ``sys.path`` inserts the moment it is imported) -- reused completely
   unchanged as "the agent pipeline" the roadmap asks this milestone's
   event-driven piece to be triggered by.

No class in either branch is modified. What's genuinely new in this
project (``lambda_emulator.py``, ``lambda_http_emulator.py``,
``event_source_mapping.py``, ``agent_turn_events.py``,
``agent_event_pipeline.py``) only composes them.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M15_ROOT = _PORTFOLIO_ROOT / "15-aws-sqs-ingestion-queue"
_M29_ROOT = _PORTFOLIO_ROOT / "29-agent-api-service"

for _p in (
    _M15_ROOT / "src",
    _M29_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from conversational_api_access import (  # noqa: E402
    CalculatorTool,
    ConversationTurn,
    MultiToolPlanner,
    RagQueryTool,
    TraceEvent,
)
from sqs_storage import (  # noqa: E402
    InvalidMessageError,
    QueueAlreadyExistsError,
    QueueError,
    QueueNotFoundError,
    ReceiptHandleInvalidError,
    ReceivedMessage,
    SqsBackend,
    SqsQueue,
)
from traced_conversational_agent import (  # noqa: E402
    TracedConversationalAgent,
    TracedTurnResult,
    build_traced_conversational_agent,
)

__all__ = [
    "CalculatorTool",
    "ConversationTurn",
    "InvalidMessageError",
    "MultiToolPlanner",
    "QueueAlreadyExistsError",
    "QueueError",
    "QueueNotFoundError",
    "RagQueryTool",
    "ReceiptHandleInvalidError",
    "ReceivedMessage",
    "SqsBackend",
    "SqsQueue",
    "TraceEvent",
    "TracedConversationalAgent",
    "TracedTurnResult",
    "build_traced_conversational_agent",
]
