"""Milestone 25 -- RAG API service.

Wraps *both* the Milestone 19 imperative `RagPipeline` and the Milestone 21
LCEL `LangChainRagApp` behind one hardened Flask API, with the exact same
production hardening Milestone 3's classical-ML API got from Milestones 12
(rate limiting + request-size limits) and 14 (structured JSON logging) --
the hardening Milestone 19's own README explicitly deferred to "Milestone
25 (RAG API service)" (see `projects/09-rag-pipeline/README.md`,
"Architecture" section).

Framework note (same substitution as every prior API in this repo --
Milestones 3, 19): this environment's Bash network access doesn't reach
PyPI, so FastAPI still isn't installable (checked again this session:
`import fastapi` -> `ModuleNotFoundError`; `uvicorn` happens to already be
installed, but it has nothing to serve without FastAPI/ASGI app). Flask and
Pydantic are installed, so this is Flask + Pydantic request validation,
exactly like Milestones 3 and 19.

What's new over Milestone 19's own `/query` (deliberately scoped out of
that milestone -- see its README):
    - Sliding-window rate limiting per client IP (`service.middleware
      .RateLimiter`, imported unchanged from Milestone 12), 429 +
      `Retry-After` when exceeded, `X-RateLimit-*` headers on every
      `/query` response.
    - A request body size ceiling (`MAX_CONTENT_LENGTH`), 413 when
      exceeded, handled at the WSGI layer by Werkzeug (same as Milestone
      3/12).
    - One structured JSON log line per request (`service.logging_config
      .configure_logging`, imported unchanged from Milestone 14), with a
      request ID echoed back as `X-Request-ID`. Per that module's own
      design principle, carried over here too: the raw question text and
      generated answer are deliberately never logged -- a real RAG
      deployment answering questions over private/proprietary documents
      must not leak document content into log aggregation. Logs carry
      request metadata only (method, path, status, duration, client IP,
      request ID, engine used, n_results, answer length, source count).
    - An `engine` request field selecting which of the two pipelines
      (Milestone 19's `RagPipeline` or Milestone 21's `LangChainRagApp`)
      answers the question, so both engines are reachable and comparable
      behind the exact same hardened surface -- directly fulfilling "wrap
      Milestone 19/21 ... with tests."

Endpoints:
    GET  /health  -> 200 {"status": "ok", "engines": [...]} once both
                     engines are built and ready; 503 if either failed to
                     build.
    POST /query   -> body: {"question": str, "n_results": int (optional,
                     default 3, imperative engine only), "engine":
                     "imperative" | "lcel" (optional, default
                     "imperative")}. Returns the question, generated
                     answer, sources, supporting sentences, whether the
                     answer is grounded, and which engine answered.
                     400 on a non-JSON/empty body, 422 on a missing/blank/
                     oversized question, an out-of-range `n_results`, or an
                     unknown `engine`, 429 on rate limit, 413 on an
                     oversized body.

Note on `n_results` and the `lcel` engine: Milestone 21's `LangChainRagApp`
retrieves with a `k` fixed at build time (its own README's point of
comparison is composition style, not configurability), so `n_results` is
accepted but only honored by the `imperative` engine; a request with
`engine="lcel"` and a non-default `n_results` still succeeds (silently
ignoring `n_results`, which is documented here and asserted in
`tests/test_app.py`) rather than erroring, since a caller comparing the two
engines shouldn't have to omit the field to switch between them.
"""
from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from typing import Any, TextIO

from api_schemas import QueryRequest
from engine_access import (
    LangChainRagApp,
    RagPipeline,
    RateLimiter,
    RateLimitExceededError,
    build_default_lcel,
    configure_logging,
    monotonic_ms,
    new_request_id,
)
from flask import Flask, Response, g, jsonify, request
from pydantic import ValidationError

# Same defaults Milestone 12 chose for Milestone 3's API: generous for a
# legitimate single caller, still a real enforceable ceiling. Overridable
# per-app so tests can use a much smaller limit without sending 60+ real
# requests.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

# Same 1 MiB ceiling Milestone 12 chose for Milestone 3's API: this API's
# real payload (a question string, optionally a few bytes of `n_results`/
# `engine`) is well under 2 KB, so this is still a >500x safety margin for
# a legitimate request.
DEFAULT_MAX_CONTENT_LENGTH = 1_000_000


class EnginesNotReadyError(RuntimeError):
    pass


def _ask_imperative(pipeline: RagPipeline, question: str, n_results: int) -> dict[str, Any]:
    answer = pipeline.ask(question, n_results=n_results)
    return {
        "question": answer.question,
        "answer": answer.answer,
        "sources": answer.sources,
        "supporting_sentences": answer.supporting_sentences,
        "grounded": answer.grounded,
        "engine": "imperative",
    }


def _ask_lcel(app_: LangChainRagApp, question: str) -> dict[str, Any]:
    result = app_.ask(question)
    return {
        "question": result["question"],
        "answer": result["answer"],
        "sources": result["sources"],
        "supporting_sentences": result["supporting_sentences"],
        "grounded": result["grounded"],
        "engine": "lcel",
    }


def create_app(
    imperative_pipeline: RagPipeline | None = None,
    lcel_app: LangChainRagApp | None = None,
    *,
    rate_limit_max_requests: int = DEFAULT_RATE_LIMIT_MAX_REQUESTS,
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    max_content_length: int = DEFAULT_MAX_CONTENT_LENGTH,
    rate_limit_clock: Callable[[], float] = time.monotonic,
    log_stream: TextIO | None = None,
    log_level: int = logging.INFO,
) -> Flask:
    """Builds (unless injected -- every test in `test_app.py` injects both,
    to avoid rebuilding either index once per test) both engines and wraps
    them in one hardened Flask app."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length

    logger = configure_logging(stream=log_stream or sys.stdout, level=log_level)
    app.config["LOGGER"] = logger

    engines: dict[str, Any] = {}
    load_error: str | None = None
    try:
        engines["imperative"] = (
            imperative_pipeline
            if imperative_pipeline is not None
            else RagPipeline.build_default()
        )
        engines["lcel"] = lcel_app if lcel_app is not None else build_default_lcel()
        logger.info("engines_loaded", extra={"engines": sorted(engines)})
    except Exception as exc:  # pragma: no cover - defensive; build_default()
        # doesn't actually raise in this codebase's happy path, but /health
        # must never 500 even if a future corpus/model change makes it.
        load_error = str(exc)
        logger.error("engine_load_failed", extra={"error": load_error})
    app.config["ENGINES"] = engines
    app.config["ENGINE_LOAD_ERROR"] = load_error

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
        if request.path == "/query" and "X-RateLimit-Limit" not in response.headers:
            response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = str(
                rate_limiter.remaining(request.remote_addr or "unknown")
            )
        return response

    @app.get("/health")
    def health() -> Response | tuple[Response, int]:
        if app.config["ENGINE_LOAD_ERROR"] is not None:
            return jsonify(status="engines_not_loaded", error=app.config["ENGINE_LOAD_ERROR"]), 503
        current_engines = app.config["ENGINES"]
        not_ready = [
            name
            for name, eng in current_engines.items()
            if name == "imperative" and not eng.is_ready
        ]
        if not_ready:
            return jsonify(status="not_ready", engines_not_ready=not_ready), 503
        return jsonify(status="ok", engines=sorted(current_engines))

    @app.post("/query")
    def query() -> Response | tuple[Response, int]:
        if app.config["ENGINE_LOAD_ERROR"] is not None:
            return jsonify(error=app.config["ENGINE_LOAD_ERROR"]), 503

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
            return response

        body: Any = request.get_json(silent=True)
        if body is None:
            return jsonify(error="request body must be valid JSON"), 400
        if not isinstance(body, dict):
            return jsonify(error="request body must be a JSON object"), 422

        try:
            payload = QueryRequest.model_validate(body)
        except ValidationError as exc:
            return jsonify(
                error="validation failed",
                details=[
                    {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
                    for err in exc.errors()
                ],
            ), 422

        current_engines = app.config["ENGINES"]
        if payload.engine == "imperative":
            result = _ask_imperative(current_engines["imperative"], payload.question, payload.n_results)
        else:
            result = _ask_lcel(current_engines["lcel"], payload.question)

        logger.info(
            "query_answered",
            extra={
                "engine": result["engine"],
                "n_results_requested": payload.n_results,
                "answer_length": len(result["answer"]),
                "source_count": len(result["sources"]),
                "grounded": result["grounded"],
            },
        )
        return jsonify(**result)

    return app


if __name__ == "__main__":  # pragma: no cover - manual local run only
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8002)
