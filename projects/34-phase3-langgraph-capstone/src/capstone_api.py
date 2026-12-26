"""Milestone 45 -- Phase 3 capstone: the API layer for the whole capstone
agent, same session-based, hardened-Flask shape Milestone 40 established
(sliding-window rate limiting, a request-body size ceiling, structured
JSON request logging -- all imported *unchanged* via `capstone_access.py`),
now fronting `CapstoneAgent` (this project's top-level graph) instead of
Milestone 37's bare `ConversationalAgent`.

Framework note (same substitution as every prior API in this repo --
Milestones 3, 19, 25, 40): `import fastapi` -> `ModuleNotFoundError`
(re-checked this session; still no PyPI access). Flask + Pydantic.

Endpoints:
    GET    /health
        -> 200 {"status": "ok", "active_sessions": int}; 503 if the
           shared process-wide raw tools failed to build.
    GET    /registry
        -> 200 the full Milestone 39 registry contents (every component,
           every registered version, which one is active) -- so a caller
           can see what `answer_generator_version`/`decomposer_version` a
           new session may request before creating one.
    POST   /sessions
        -> optional body `{"answer_generator_version": str|null,
           "decomposer_version": str|null}`. Returns 201
           {"session_id": str, "created_at": float,
           "answer_generator_version": str, "decomposer_version": str}
           (the *resolved* versions, never `null`).
    GET    /sessions/<session_id>
        -> 200 conversation memory snapshot (turn count, last numeric
           result/topic question, full turn history). 404 unknown session.
    POST   /sessions/<session_id>/messages
        -> body: {"message": str}. Returns the full `CapstoneTurnResult`
           (reply, blocked/why, which tool answered, input/output security
           scans, this turn's trace events, the full tool-level security
           audit, and the resolved registry versions this session uses).
           404 unknown session, 422 missing/blank/oversized message, 400
           non-JSON body, 429 rate limit, 413 oversized body.
    GET    /sessions/<session_id>/trace
        -> 200 {"session_id", "event_count", "events": [...]} -- this
           session's *entire* tracer history (every turn, not just the
           last one), the same "whole-process-or-whole-session record"
           `Tracer` design Milestone 38 documents.
    DELETE /sessions/<session_id>
        -> 204 on success, 404 if the session ID is unknown.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Any, TextIO

from capstone_access import (
    ModelVersionRegistry,
    RateLimiter,
    RateLimitExceededError,
    build_default_registry,
    configure_logging,
    monotonic_ms,
    new_request_id,
)
from capstone_agent import (
    DEFAULT_MAX_RETRIES,
    build_default_capstone_agent,
    build_default_raw_tools,
)
from capstone_api_schemas import CreateSessionRequest, SendMessageRequest
from capstone_session_store import CapstoneSessionStore, SessionNotFoundError
from flask import Flask, Response, g, jsonify, request
from pydantic import ValidationError

DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0
DEFAULT_MAX_CONTENT_LENGTH = 1_000_000


def _describe_registry(registry: ModelVersionRegistry) -> dict[str, Any]:
    return {
        component: {
            "active_version": registry.get_active_version_id(component),
            "versions": [
                {
                    "version": v.version,
                    "description": v.description,
                    "registered_at": v.registered_at,
                    "is_active": v.version == registry.get_active_version_id(component),
                }
                for v in registry.history(component)
            ],
        }
        for component in registry.list_components()
    }


class _RawToolCache:
    """Caches one shared, process-wide `raw_tools` dict per distinct
    `answer_generator_version` requested. The registry's active version
    (built eagerly at `create_app()` time, same as Milestone 40's own
    `_default_tools()`) is the common, zero-extra-cost path; any other
    version a session explicitly requests pays the real `RagPipeline`
    build cost exactly once, the first time that version is requested --
    every session after that, for that same version, reuses it. Thread-
    safe via a single lock, same discipline every shared-state class in
    this repo (`RateLimiter`, `SessionStore`) already uses."""

    def __init__(self, registry: ModelVersionRegistry, rag_db_path: str) -> None:
        self._registry = registry
        self._rag_db_path = rag_db_path
        self._cache: dict[str | None, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def get(self, answer_generator_version: str | None) -> dict[str, Any]:
        with self._lock:
            cached = self._cache.get(answer_generator_version)
            if cached is not None:
                return cached
        built = build_default_raw_tools(
            self._registry,
            answer_generator_version=answer_generator_version,
            rag_db_path=self._rag_db_path,
        )
        with self._lock:
            self._cache.setdefault(answer_generator_version, built)
            return self._cache[answer_generator_version]


def create_app(
    *,
    registry: ModelVersionRegistry | None = None,
    raw_tool_cache: _RawToolCache | None = None,
    rag_db_path: str = ":memory:",
    max_retries: int = DEFAULT_MAX_RETRIES,
    rate_limit_max_requests: int = DEFAULT_RATE_LIMIT_MAX_REQUESTS,
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    max_content_length: int = DEFAULT_MAX_CONTENT_LENGTH,
    rate_limit_clock: Callable[[], float] = time.monotonic,
    log_stream: TextIO | None = None,
    log_level: int = logging.INFO,
) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length

    logger = configure_logging(stream=log_stream or sys.stdout, level=log_level)
    app.config["LOGGER"] = logger

    resolved_registry = registry if registry is not None else build_default_registry()
    app.config["REGISTRY"] = resolved_registry

    tool_build_error: str | None = None
    cache: _RawToolCache | None = None
    try:
        cache = raw_tool_cache or _RawToolCache(resolved_registry, rag_db_path)
        # Eagerly build the default (active-version) raw tools now, same
        # "must never 500 even if a future corpus/model change makes tool
        # construction fail, so fail fast and loud at startup" posture
        # Milestone 40's `_default_tools()` establishes.
        cache.get(None)
        logger.info("raw_tools_loaded", extra={})
    except Exception as exc:  # pragma: no cover - defensive
        tool_build_error = str(exc)
        logger.error("tool_load_failed", extra={"error": tool_build_error})
    app.config["TOOL_LOAD_ERROR"] = tool_build_error
    app.config["RAW_TOOL_CACHE"] = cache

    def _agent_factory(
        answer_generator_version: str | None, decomposer_version: str | None
    ):
        raw_tools = cache.get(answer_generator_version)
        return build_default_capstone_agent(
            registry=resolved_registry,
            raw_tools=raw_tools,
            decomposer_version=decomposer_version,
            max_retries=max_retries,
        )

    store = CapstoneSessionStore(lambda: _agent_factory(None, None)) if not tool_build_error else None
    app.config["SESSION_STORE"] = store
    app.config["AGENT_FACTORY"] = _agent_factory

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
        log_fn = logger.error if status >= 500 else logger.warning if status >= 400 else logger.info
        duration_ms = monotonic_ms(g.request_start) if hasattr(g, "request_start") else None
        # Same deliberate omission Milestones 25/40 make: never log the
        # raw chat message or the agent's reply text.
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
                error="rate limit exceeded", retry_after_seconds=round(exc.retry_after_seconds, 3)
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

    @app.get("/registry")
    def get_registry() -> Response:
        return jsonify(_describe_registry(app.config["REGISTRY"]))

    @app.post("/sessions")
    def create_session() -> Response | tuple[Response, int]:
        if app.config["TOOL_LOAD_ERROR"] is not None:
            return jsonify(error=app.config["TOOL_LOAD_ERROR"]), 503
        rate_limited = _check_rate_limit()
        if rate_limited is not None:
            return rate_limited

        body: Any = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify(error="request body must be a JSON object"), 422
        try:
            payload = CreateSessionRequest.model_validate(body)
        except ValidationError as exc:
            return jsonify(
                error="validation failed",
                details=[
                    {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
                    for err in exc.errors()
                ],
            ), 422

        store: CapstoneSessionStore = app.config["SESSION_STORE"]
        factory = app.config["AGENT_FACTORY"]
        agent = factory(payload.answer_generator_version, payload.decomposer_version)
        session_id = store.create_with_agent(agent, clock=time.time)
        return jsonify(
            session_id=session_id,
            created_at=time.time(),
            answer_generator_version=agent._answer_generator_version,  # noqa: SLF001
            decomposer_version=agent._decomposer_version,  # noqa: SLF001
        ), 201

    @app.get("/sessions/<session_id>")
    def get_session(session_id: str) -> Response | tuple[Response, int]:
        store: CapstoneSessionStore = app.config["SESSION_STORE"]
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
            answer_generator_version=agent._answer_generator_version,  # noqa: SLF001
            decomposer_version=agent._decomposer_version,  # noqa: SLF001
        )

    @app.get("/sessions/<session_id>/trace")
    def get_session_trace(session_id: str) -> Response | tuple[Response, int]:
        store: CapstoneSessionStore = app.config["SESSION_STORE"]
        try:
            agent = store.get(session_id)
        except SessionNotFoundError:
            return jsonify(error="unknown session_id"), 404
        return jsonify(session_id=session_id, **agent.tracer.to_dict())

    @app.delete("/sessions/<session_id>")
    def delete_session(session_id: str) -> Response | tuple[Response, int]:
        store: CapstoneSessionStore = app.config["SESSION_STORE"]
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

        store: CapstoneSessionStore = app.config["SESSION_STORE"]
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

        result = agent.handle_turn(payload.message)
        logger.info(
            "message_answered",
            extra={
                "session_id": session_id,
                "blocked": result.blocked,
                "tool_name": result.tool_name,
                "reply_length": len(result.final_reply),
                "trace_event_count": len(result.trace_events),
            },
        )
        return jsonify(session_id=session_id, **result.to_dict())

    return app


if __name__ == "__main__":  # pragma: no cover - manual local run only
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8004)
