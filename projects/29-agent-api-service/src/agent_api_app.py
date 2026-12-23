"""Milestone 40 -- API layer for the Phase 3 agent.

Wraps Milestone 37's `ConversationalAgent` (multi-turn "that"/"it" memory)
traced the way Milestone 38 traces `PlanningAgent` (see
`traced_conversational_agent.py`) behind a session-based, hardened Flask
API -- "tested like Milestone 25" means the exact same production-hardening
discipline Milestone 25's `app.py` applied to the RAG pipeline: sliding-
window rate limiting, a request-body size ceiling, and structured JSON
request logging, all imported *unchanged* from Milestones 12/14 via
`conversational_api_access.py`.

Framework note (same substitution as every prior API in this repo --
Milestones 3, 19, 25): `import fastapi` -> `ModuleNotFoundError` (re-checked
this session; still no PyPI access in this environment). Flask + Pydantic,
exactly like Milestone 25.

What a RAG API milestone doesn't need but an *agent* API milestone does:
state across requests. Milestone 25's `/query` is stateless -- one request,
one answer. This agent remembers "that"/"it" across turns (Milestone 37),
so this API is session-based: a client calls `POST /sessions` once, then
`POST /sessions/<id>/messages` once per turn, and the server-side
`TracedConversationalAgent` (one per session, via `SessionStore`) carries
the conversational memory *and* a per-session trace between those calls.

Endpoints:
    GET    /health
        -> 200 {"status": "ok", "active_sessions": int} once tools are
           built; 503 if tool construction failed.
    POST   /sessions
        -> 201 {"session_id": str, "created_at": float}. No request body.
    GET    /sessions/<session_id>
        -> 200 {"session_id", "turn_count", "last_numeric_result",
           "last_topic_question", "turns": [...]}  -- the session's full
           conversation history and current memory snapshot.
           404 if the session ID is unknown.
    POST   /sessions/<session_id>/messages
        -> body: {"message": str}. Returns the turn's outcome (user
           message, resolved message, final reply, which tool -- if any --
           answered it, whether a "that"/"it" reference was resolved) plus
           this turn's structured trace events. 404 unknown session, 422
           missing/blank/oversized message, 400 non-JSON body, 429 rate
           limit, 413 oversized body.
    DELETE /sessions/<session_id>
        -> 204 on success, 404 if the session ID is unknown.
"""
from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from typing import Any, TextIO

from agent_api_schemas import SendMessageRequest
from conversational_api_access import (
    CalculatorTool,
    MultiToolPlanner,
    RagQueryTool,
    RateLimiter,
    RateLimitExceededError,
    configure_logging,
    monotonic_ms,
    new_request_id,
)
from flask import Flask, Response, g, jsonify, request
from pydantic import ValidationError
from session_store import SessionNotFoundError, SessionStore

# Same defaults Milestone 25 chose for its own `/query` endpoint.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

# A chat message is still a small JSON payload (well under 10 KB even at
# `MAX_MESSAGE_LENGTH`); same >100x safety-margin reasoning Milestone 25
# used for its own ceiling.
DEFAULT_MAX_CONTENT_LENGTH = 1_000_000

DEFAULT_MAX_RETRIES = 2


def _default_tools() -> dict[str, Any]:
    """Builds the real, shared, process-wide tools -- `RagQueryTool`
    builds the real Milestone 25 RAG API once here (expensive; see
    `traced_conversational_agent.py`'s module docstring), never per
    session or per request."""
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }


def create_app(
    tools: dict[str, Any] | None = None,
    *,
    max_retries: int = DEFAULT_MAX_RETRIES,
    rate_limit_max_requests: int = DEFAULT_RATE_LIMIT_MAX_REQUESTS,
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    max_content_length: int = DEFAULT_MAX_CONTENT_LENGTH,
    rate_limit_clock: Callable[[], float] = time.monotonic,
    log_stream: TextIO | None = None,
    log_level: int = logging.INFO,
) -> Flask:
    """Builds (unless injected -- every test in `test_app.py` injects a
    pair of cheap fake tools, to avoid rebuilding the real RAG pipeline
    once per test) the shared tools and wraps a `SessionStore` built from
    them in one hardened Flask app."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length

    logger = configure_logging(stream=log_stream or sys.stdout, level=log_level)
    app.config["LOGGER"] = logger

    tool_build_error: str | None = None
    resolved_tools: dict[str, Any] = {}
    try:
        resolved_tools = tools if tools is not None else _default_tools()
        logger.info("tools_loaded", extra={"tools": sorted(resolved_tools)})
    except Exception as exc:  # pragma: no cover - defensive; same posture
        # as Milestone 25's own engine-load guard: /health must never 500
        # even if a future corpus/model change makes tool construction
        # fail.
        tool_build_error = str(exc)
        logger.error("tool_load_failed", extra={"error": tool_build_error})
    app.config["TOOL_LOAD_ERROR"] = tool_build_error

    store = SessionStore(tools=resolved_tools, max_retries=max_retries) if not tool_build_error else None
    app.config["SESSION_STORE"] = store

    rate_limiter = RateLimiter(
        max_requests=rate_limit_max_requests,
        window_seconds=rate_limit_window_seconds,
        clock=rate_limit_clock,
    )
    app.config["RATE_LIMITER"] = rate_limiter

    @app.errorhandler(413)
    def _payload_too_large(_exc: Any) -> tuple[Response, int]:
        return jsonify(
            error="request body too large",
            max_content_length_bytes=app.config["MAX_CONTENT_LENGTH"],
        ), 413

    @app.errorhandler(500)
    def _unhandled_exception(exc: Any) -> tuple[Response, int]:
        logger.error("unhandled_exception", exc_info=exc, extra={})
        return jsonify(error="internal server error"), 500

    @app.before_request
    def _start_request_timer() -> None:
        g.request_id = new_request_id()
        g.request_start = time.monotonic()

    @app.after_request
    def _log_request(response: Response) -> Response:
        request_id = getattr(g, "request_id", None) or new_request_id()
        response.headers["X-Request-ID"] = request_id

        status = response.status_code
        if status >= 500:
            log_fn = logger.error
        elif status >= 400:
            log_fn = logger.warning
        else:
            log_fn = logger.info

        duration_ms = monotonic_ms(g.request_start) if hasattr(g, "request_start") else None
        # Same deliberate omission Milestone 25's `_log_request` makes:
        # never log the raw chat message or the agent's reply text -- a
        # real conversational agent answers questions over
        # private/proprietary context, and log aggregation must not become
        # a second copy of every conversation.
        log_fn(
            "request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.path,
                "status_code": status,
                "duration_ms": duration_ms,
                "client_ip": request.remote_addr or "unknown",
            },
        )
        return response

    @app.after_request
    def _add_rate_limit_headers(response: Response) -> Response:
        if request.path.startswith("/sessions") and "X-RateLimit-Limit" not in response.headers:
            response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = str(
                rate_limiter.remaining(request.remote_addr or "unknown")
            )
        return response

    def _check_rate_limit() -> tuple[Response, int] | None:
        client_key = request.remote_addr or "unknown"
        try:
            rate_limiter.check(client_key)
        except RateLimitExceededError as exc:
            response = jsonify(
                error="rate limit exceeded",
                retry_after_seconds=round(exc.retry_after_seconds, 3),
            )
            response.status_code = 429
            response.headers["Retry-After"] = str(int(exc.retry_after_seconds) + 1)
            response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = "0"
            return response, 429
        return None

    @app.get("/health")
    def health() -> Response | tuple[Response, int]:
        if app.config["TOOL_LOAD_ERROR"] is not None:
            return jsonify(status="tools_not_loaded", error=app.config["TOOL_LOAD_ERROR"]), 503
        return jsonify(status="ok", active_sessions=len(app.config["SESSION_STORE"]))

    @app.post("/sessions")
    def create_session() -> Response | tuple[Response, int]:
        if app.config["TOOL_LOAD_ERROR"] is not None:
            return jsonify(error=app.config["TOOL_LOAD_ERROR"]), 503
        rate_limited = _check_rate_limit()
        if rate_limited is not None:
            return rate_limited
        session_id = app.config["SESSION_STORE"].create(clock=time.time)
        return jsonify(session_id=session_id), 201

    @app.get("/sessions/<session_id>")
    def get_session(session_id: str) -> Response | tuple[Response, int]:
        store: SessionStore = app.config["SESSION_STORE"]
        try:
            agent = store.get(session_id)
        except SessionNotFoundError:
            return jsonify(error="unknown session_id"), 404
        memory = agent.memory
        return jsonify(
            session_id=session_id,
            turn_count=len(memory.turns),
            last_numeric_result=memory.last_numeric_result,
            last_topic_question=memory.last_topic_question,
            turns=[t.to_dict() for t in memory.turns],
        )

    @app.delete("/sessions/<session_id>")
    def delete_session(session_id: str) -> Response | tuple[Response, int]:
        store: SessionStore = app.config["SESSION_STORE"]
        try:
            store.delete(session_id)
        except SessionNotFoundError:
            return jsonify(error="unknown session_id"), 404
        return "", 204

    @app.post("/sessions/<session_id>/messages")
    def send_message(session_id: str) -> Response | tuple[Response, int]:
        if app.config["TOOL_LOAD_ERROR"] is not None:
            return jsonify(error=app.config["TOOL_LOAD_ERROR"]), 503
        rate_limited = _check_rate_limit()
        if rate_limited is not None:
            return rate_limited

        store: SessionStore = app.config["SESSION_STORE"]
        try:
            agent = store.get(session_id)
        except SessionNotFoundError:
            return jsonify(error="unknown session_id"), 404

        body: Any = request.get_json(silent=True)
        if body is None:
            return jsonify(error="request body must be valid JSON"), 400
        if not isinstance(body, dict):
            return jsonify(error="request body must be a JSON object"), 422

        try:
            payload = SendMessageRequest.model_validate(body)
        except ValidationError as exc:
            return jsonify(
                error="validation failed",
                details=[
                    {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
                    for err in exc.errors()
                ],
            ), 422

        result = agent.send(payload.message)
        logger.info(
            "message_answered",
            extra={
                "session_id": session_id,
                "tool_name": result.turn.tool_name,
                "was_reference_resolved": result.turn.was_reference_resolved,
                "reply_length": len(result.turn.final_reply),
                "trace_event_count": len(result.trace_events),
            },
        )
        return jsonify(session_id=session_id, **result.to_dict())

    return app


if __name__ == "__main__":  # pragma: no cover - manual local run only
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8003)
