"""Milestone 40: `SessionStore` -- an in-process registry mapping a
session ID to its own `TracedConversationalAgent` (and therefore its own
`ConversationMemory` and `Tracer`), so a multi-turn conversation over HTTP
can span several independent `POST /sessions/<id>/messages` requests.

**Scope, stated honestly (same discipline Milestone 37's
`ConversationMemory` docstring used for its own short-term-memory scope):**
this is a plain in-process dict behind a lock -- it does not persist across
a process restart, it is not shared across multiple API server processes,
and it has no automatic expiry. That is an explicit, documented limitation
of this milestone (see the project README's "Known limitations" section),
not an oversight: a real production deployment would move this to a shared
store (Redis, a database row per session) keyed the same way, but nothing
in the `SessionStore` *interface* below would need to change for a caller
to swap that in -- `create()`/`get()`/`delete()`/`list_ids()` is already
the narrow contract such a backing store would need to satisfy.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from traced_conversational_agent import TracedConversationalAgent, build_traced_conversational_agent


class SessionNotFoundError(KeyError):
    """Raised by `get()`/`delete()` for an unknown or already-deleted session ID."""


@dataclass
class _SessionEntry:
    agent: TracedConversationalAgent
    created_at: float
    session_id: str = field(default_factory=lambda: "")


class SessionStore:
    """Thread-safe (via a single `threading.Lock`, the same discipline
    Milestone 12's `RateLimiter` uses for its own per-client-key state)
    registry of live `TracedConversationalAgent` sessions."""

    def __init__(self, tools: dict[str, Any], max_retries: int) -> None:
        self._tools = tools
        self._max_retries = max_retries
        self._sessions: dict[str, _SessionEntry] = {}
        self._lock = threading.Lock()

    def create(self, *, clock: Any = None) -> str:
        """Builds a brand-new session (its own `TracedConversationalAgent`,
        hence its own `ConversationMemory`/`Tracer`) and returns its ID.
        `clock` is an injectable `Callable[[], float]` purely so tests can
        assert on `created_at` deterministically, the same injectable-clock
        pattern Milestone 12's `RateLimiter` tests already establish --
        defaults to `time.time` when not supplied."""
        import time

        session_id = str(uuid.uuid4())
        agent = build_traced_conversational_agent(self._tools, max_retries=self._max_retries)
        created_at = (clock or time.time)()
        with self._lock:
            self._sessions[session_id] = _SessionEntry(
                agent=agent, created_at=created_at, session_id=session_id
            )
        return session_id

    def get(self, session_id: str) -> TracedConversationalAgent:
        with self._lock:
            entry = self._sessions.get(session_id)
        if entry is None:
            raise SessionNotFoundError(session_id)
        return entry.agent

    def delete(self, session_id: str) -> None:
        with self._lock:
            if session_id not in self._sessions:
                raise SessionNotFoundError(session_id)
            del self._sessions[session_id]

    def list_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._sessions)

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)
