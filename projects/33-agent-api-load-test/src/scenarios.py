"""Realistic request shapes for the load test, built on top of
`load_generator.timed_request`. Each scenario is a `Workload` (see
`load_generator.py`): given a `requests.Session` and the server's
`base_url`, it drives one real virtual-user interaction and returns every
`RequestOutcome` it produced.

These mirror how a real client actually has to use the Milestone 40 API
(session-based, not stateless) -- a scenario that only ever hit `/health`
or only ever created sessions without sending messages would measure the
wrong thing.
"""
from __future__ import annotations

import time

import requests
from load_generator import timed_request
from metrics import RequestOutcome

# A realistic mixed set of calculator and knowledge-base questions, reused
# from Milestone 40's own demo script (`run_agent_api_demo.py`) and
# Milestone 32's benign-query set -- not invented for this benchmark, so
# the RAG-routed turns exercise the same real indexed corpus (Milestone 16)
# every other milestone's demo/tests already exercise.
CALCULATOR_MESSAGES: list[str] = [
    "what is 12 + 8",
    "multiply that by 3",
    "subtract 10 from that",
]
RAG_MESSAGES: list[str] = [
    "What is overfitting?",
    "What is a learning rate?",
    "What is cross-validation?",
]


def _create_session(session: requests.Session, base_url: str) -> tuple[RequestOutcome, str | None]:
    """Creates a real session and returns both its timed `RequestOutcome`
    (for the benchmark's own stats) and the real `session_id` the server
    assigned (so the caller can address follow-up turns to it) -- these
    need the actual parsed response body, unlike `timed_request`'s
    generic status/latency-only contract, so this one request is timed
    inline rather than routed through `timed_request`.
    """
    start = time.perf_counter()
    try:
        response = session.post(f"{base_url}/sessions", timeout=30)
        latency_ms = (time.perf_counter() - start) * 1000.0
        outcome = RequestOutcome(
            label="create_session",
            latency_ms=latency_ms,
            status_code=response.status_code,
            ok=response.ok,
        )
        session_id = response.json().get("session_id") if response.ok else None
        return outcome, session_id
    except requests.RequestException as exc:
        latency_ms = (time.perf_counter() - start) * 1000.0
        return (
            RequestOutcome(
                label="create_session",
                latency_ms=latency_ms,
                status_code=0,
                ok=False,
                error=str(exc),
            ),
            None,
        )


def new_chat_session(session: requests.Session, base_url: str, messages: list[str]) -> list[RequestOutcome]:
    """Creates one session, then sends `messages` as sequential turns on
    it -- the realistic per-virtual-user shape: a user opens a
    conversation once and then chats for a few turns, not one HTTP call
    per user.
    """
    create_outcome, session_id = _create_session(session, base_url)
    outcomes: list[RequestOutcome] = [create_outcome]
    if session_id is None:
        # Can't address follow-up turns without a real session_id -- stop
        # this virtual user's turn here rather than guessing an ID that
        # would only generate a confusing cascade of unrelated 404s.
        return outcomes

    for message in messages:
        outcomes.append(
            timed_request(
                session,
                "send_message",
                "POST",
                f"{base_url}/sessions/{session_id}/messages",
                json={"message": message},
            )
        )
    return outcomes


def calculator_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    return new_chat_session(session, base_url, CALCULATOR_MESSAGES)


def rag_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    return new_chat_session(session, base_url, RAG_MESSAGES)


def mixed_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    """Interleaves one calculator-style and one RAG-style question in the
    same session -- the realistic case Milestone 37's `ConversationalAgent`
    was built for (mixed-topic conversations), and the shape most likely
    to reveal latency differences between the two tool paths under load.
    """
    return new_chat_session(session, base_url, [CALCULATOR_MESSAGES[0], RAG_MESSAGES[0]])


def health_check_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    """The cheapest possible real request -- no session, no agent, no
    tools. Used as a baseline to separate "HTTP + Flask + rate-limiter
    overhead" from "real agent/tool compute time" in the benchmark report.
    """
    return [timed_request(session, "health", "GET", f"{base_url}/health")]


__all__ = [
    "CALCULATOR_MESSAGES",
    "RAG_MESSAGES",
    "calculator_workload",
    "rag_workload",
    "mixed_workload",
    "health_check_workload",
]
