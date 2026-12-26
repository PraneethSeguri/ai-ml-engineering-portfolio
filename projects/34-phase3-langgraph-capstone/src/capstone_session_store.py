"""Milestone 45: `CapstoneSessionStore` -- an in-process registry mapping a
session ID to its own `CapstoneAgent`, the exact same shape and scope
limitations as Milestone 40's `SessionStore` (see that module's docstring
for the honestly-stated "plain dict behind a lock, no persistence, no
cross-process sharing" scope note, which applies unchanged here).
"""
from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from capstone_agent import CapstoneAgent


class SessionNotFoundError(KeyError):
    """Raised by `get()`/`delete()` for an unknown or already-deleted session ID."""


@dataclass
class _SessionEntry:
    agent: CapstoneAgent
    created_at: float
    session_id: str = field(default_factory=lambda: "")


class CapstoneSessionStore:
    """Thread-safe (single `threading.Lock`, same discipline Milestone
    12's `RateLimiter` and Milestone 40's `SessionStore` both use)
    registry of live `CapstoneAgent` sessions. Each session gets its own
    `CapstoneAgent` -- its own registry-resolved RAG pipeline, its own
    conversation memory, its own tracer, its own compiled graph -- built
    via `agent_factory` so the store never hardcodes which registry
    versions a session uses."""

    def __init__(self, agent_factory: Callable[[], CapstoneAgent]) -> None:
        self._agent_factory = agent_factory
        self._sessions: dict[str, _SessionEntry] = {}
        self._lock = threading.Lock()

    def create(self, *, clock: Callable[[], float] | None = None) -> str:
        return self.create_with_agent(self._agent_factory(), clock=clock)

    def create_with_agent(
        self, agent: CapstoneAgent, *, clock: Callable[[], float] | None = None
    ) -> str:
        """Same as `create()`, but with a caller-supplied `CapstoneAgent`
        instead of the store's default factory -- the seam
        `capstone_api.py`'s `POST /sessions` uses when a caller requests
        non-default registry versions for that one session."""
        session_id = str(uuid.uuid4())
        created_at = (clock or time.time)()
        with self._lock:
            self._sessions[session_id] = _SessionEntry(
                agent=agent, created_at=created_at, session_id=session_id
            )
        return session_id

    def get(self, session_id: str) -> CapstoneAgent:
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
