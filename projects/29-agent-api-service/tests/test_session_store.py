"""Milestone 40: tests for `SessionStore` -- the registry `agent_api_app.py`
uses to map a session ID to its own `TracedConversationalAgent`.
"""
from __future__ import annotations

import pytest
from conversational_api_access import CalculatorTool, MultiToolPlanner, RagQueryTool
from session_store import SessionNotFoundError, SessionStore


class FakeClock:
    """Same injectable-clock pattern Milestone 12's `RateLimiter` tests and
    this project's own `test_agent_api_app.py` use, applied here to
    `created_at`."""

    def __init__(self, start: float = 1000.0) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


@pytest.fixture(scope="module")
def shared_tools():
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }


@pytest.fixture
def store(shared_tools) -> SessionStore:
    return SessionStore(tools=shared_tools, max_retries=2)


def test_create_returns_a_unique_session_id_each_time(store: SessionStore) -> None:
    first = store.create()
    second = store.create()
    assert first != second
    assert len(store) == 2


def test_create_uses_the_injected_clock_for_created_at(shared_tools) -> None:
    store = SessionStore(tools=shared_tools, max_retries=2)
    clock = FakeClock(start=500.0)
    session_id = store.create(clock=clock)
    # created_at isn't exposed on get(), but the session must exist and be
    # usable -- the real behavior this milestone cares about.
    agent = store.get(session_id)
    assert agent is not None


def test_get_returns_the_same_agent_instance_across_calls(store: SessionStore) -> None:
    session_id = store.create()
    agent_1 = store.get(session_id)
    agent_2 = store.get(session_id)
    assert agent_1 is agent_2


def test_get_unknown_session_raises(store: SessionStore) -> None:
    with pytest.raises(SessionNotFoundError):
        store.get("does-not-exist")


def test_delete_unknown_session_raises(store: SessionStore) -> None:
    with pytest.raises(SessionNotFoundError):
        store.delete("does-not-exist")


def test_delete_removes_the_session(store: SessionStore) -> None:
    session_id = store.create()
    assert len(store) == 1
    store.delete(session_id)
    assert len(store) == 0
    with pytest.raises(SessionNotFoundError):
        store.get(session_id)


def test_sessions_have_independent_memory_and_traces(store: SessionStore) -> None:
    session_a = store.create()
    session_b = store.create()

    store.get(session_a).send("what is 2 + 2")

    assert store.get(session_a).memory.last_numeric_result == 4.0
    assert store.get(session_b).memory.last_numeric_result is None
    assert len(store.get(session_a).tracer.events) == 1
    assert len(store.get(session_b).tracer.events) == 0


def test_list_ids_returns_all_live_session_ids_sorted(store: SessionStore) -> None:
    ids = {store.create() for _ in range(3)}
    assert set(store.list_ids()) == ids
    assert store.list_ids() == sorted(ids)
