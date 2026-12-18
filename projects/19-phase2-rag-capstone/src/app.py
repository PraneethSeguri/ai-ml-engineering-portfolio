"""Milestone 30 -- Phase 2 capstone API.

The same production hardening Milestone 25 gave Milestones 19/21
(sliding-window rate limiting, a request-size ceiling, one structured
JSON log line per request with a request ID, never logging raw question/
document text), now in front of the capstone's own combined pipeline
(`CapstoneRagPipeline`: guardrails + query cache + async ingestion),
imported unchanged from `capstone_access`/`capstone_pipeline` exactly the
way Milestone 25's `app.py` imports Milestone 19/21 unchanged.

Endpoints:
    GET  /health   -> 200 {"status": "ok", "collection_ready": true} once
                      the pipeline's vector collection holds chunks; 503
                      if the pipeline failed to build.
    POST /query    -> body: {"question": str, "n_results": int (optional,
                      default 3)}. Returns the guarded answer: question,
                      answer, whether it was refused, sources, and the
                      full guardrail report (which check(s) passed/failed
                      and why) -- the audit trail Milestone 29 built.
                      400 non-JSON body, 422 validation error, 429 rate
                      limited, 413 oversized body.
    POST /ingest   -> body: {"doc_id", "title", "source", "text"}.
                      Enqueues the document onto the real Milestone 26 SQS
                      queue and returns the message ID; the document is
                      *not* yet retrievable (see `/ingest/process`).
                      Same validation/rate-limit/size-limit treatment as
                      `/query`.
    POST /ingest/process -> drains the ingestion queue: chunks every
                      valid message, extends the live vector index, and
                      invalidates the query cache. Returns real counts
                      (documents ingested, chunks added, poison-message
                      retries, dead-lettered message IDs) -- never
                      invented, always read back from
                      `CapstoneRagPipeline.process_ingestion_queue()`.
    GET  /stats    -> real running counters: cache hit/miss, answered/
                      refused, documents ingested, chunks added via
                      ingestion. What `scripts/run_capstone_eval.py` and
                      this project's README's real numbers come from.
"""
from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from typing import Any, TextIO

from capstone_access import (
    RateLimiter,
    RateLimitExceededError,
    configure_logging,
    monotonic_ms,
    new_request_id,
)
from capstone_pipeline import CapstoneRagPipeline
from capstone_schemas import IngestRequest, QueryRequest
from flask import Flask, Response, g, jsonify, request
from pydantic import ValidationError

# Same defaults Milestone 12/25 chose: generous for one legitimate caller,
# still a real enforceable ceiling; overridable per-app so tests don't
# need 60+ real requests to exercise the 429 path.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

# Same 1 MiB ceiling Milestone 12/25 chose for a question-sized payload;
# `/ingest`'s own per-field `MAX_DOCUMENT_TEXT_LENGTH` (50 KB, Pydantic-
# enforced) stays comfortably under this WSGI-layer ceiling too.
DEFAULT_MAX_CONTENT_LENGTH = 1_000_000


def create_app(
    pipeline: CapstoneRagPipeline | None = None,
    *,
    rate_limit_max_requests: int = DEFAULT_RATE_LIMIT_MAX_REQUESTS,
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    max_content_length: int = DEFAULT_MAX_CONTENT_LENGTH,
    rate_limit_clock: Callable[[], float] = time.monotonic,
    log_stream: TextIO | None = None,
    log_level: int = logging.INFO,
) -> Flask:
    """Builds (unless injected -- every test in `test_app.py` injects one,
    to avoid rebuilding the index + starting a new SQS emulator server
    per test) the capstone pipeline and wraps it in one hardened Flask
    app."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length

    logger = configure_logging(stream=log_stream or sys.stdout, level=log_level)
    app.config["LOGGER"] = logger

    load_error: str | None = None
    active_pipeline = pipeline
    try:
        if active_pipeline is None:
            active_pipeline = CapstoneRagPipeline.build_default()
        logger.info("capstone_pipeline_loaded", extra={})
    except Exception as exc:  # pragma: no cover - defensive; build_default()
        # doesn't actually raise in this codebase's happy path, but
        # /health must never 500 even if a future change makes it.
        load_error = str(exc)
        logger.error("capstone_pipeline_load_failed", extra={"error": load_error})
    app.config["PIPELINE"] = active_pipeline
    app.config["PIPELINE_LOAD_ERROR"] = load_error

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

    def _rate_limited(path: str) -> tuple[Response, int] | None:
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

    @app.after_request
    def _add_rate_limit_headers(response: Response) -> Response:
        if request.path in ("/query", "/ingest") and "X-RateLimit-Limit" not in response.headers:
            response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = str(
                rate_limiter.remaining(request.remote_addr or "unknown")
            )
        return response

    @app.get("/health")
    def health() -> Response | tuple[Response, int]:
        if app.config["PIPELINE_LOAD_ERROR"] is not None:
            return jsonify(status="not_loaded", error=app.config["PIPELINE_LOAD_ERROR"]), 503
        current_pipeline: CapstoneRagPipeline = app.config["PIPELINE"]
        if not current_pipeline.is_ready:
            return jsonify(status="not_ready"), 503
        return jsonify(status="ok", collection_ready=True)

    @app.post("/query")
    def query() -> Response | tuple[Response, int]:
        if app.config["PIPELINE_LOAD_ERROR"] is not None:
            return jsonify(error=app.config["PIPELINE_LOAD_ERROR"]), 503

        limited = _rate_limited("/query")
        if limited is not None:
            return limited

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

        current_pipeline: CapstoneRagPipeline = app.config["PIPELINE"]
        result = current_pipeline.ask(payload.question, n_results=payload.n_results)

        logger.info(
            "query_answered",
            extra={
                "refused": result["refused"],
                "n_results_requested": payload.n_results,
                "answer_length": len(result["answer"]),
                "source_count": len(result["sources"]),
            },
        )
        return jsonify(**result)

    @app.post("/ingest")
    def ingest() -> Response | tuple[Response, int]:
        if app.config["PIPELINE_LOAD_ERROR"] is not None:
            return jsonify(error=app.config["PIPELINE_LOAD_ERROR"]), 503

        limited = _rate_limited("/ingest")
        if limited is not None:
            return limited

        body: Any = request.get_json(silent=True)
        if body is None:
            return jsonify(error="request body must be valid JSON"), 400
        if not isinstance(body, dict):
            return jsonify(error="request body must be a JSON object"), 422

        try:
            payload = IngestRequest.model_validate(body)
        except ValidationError as exc:
            return jsonify(
                error="validation failed",
                details=[
                    {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
                    for err in exc.errors()
                ],
            ), 422

        current_pipeline: CapstoneRagPipeline = app.config["PIPELINE"]
        message_id = current_pipeline.ingest_document(payload.model_dump())
        logger.info("document_enqueued", extra={"doc_id": payload.doc_id})
        return jsonify(message_id=message_id, status="queued"), 202

    @app.post("/ingest/process")
    def ingest_process() -> Response:
        current_pipeline: CapstoneRagPipeline = app.config["PIPELINE"]
        result = current_pipeline.process_ingestion_queue()
        logger.info(
            "ingestion_queue_processed",
            extra={
                "documents_ingested": len(result.document_ids_ingested),
                "chunks_produced": result.chunks_produced,
                "poison_message_retries": result.poison_message_retries,
                "dead_lettered_count": len(result.dead_lettered_message_ids),
            },
        )
        return jsonify(
            documents_ingested=result.document_ids_ingested,
            chunks_produced=result.chunks_produced,
            poison_message_retries=result.poison_message_retries,
            dead_lettered_message_ids=result.dead_lettered_message_ids,
        )

    @app.get("/stats")
    def stats() -> Response:
        current_pipeline: CapstoneRagPipeline = app.config["PIPELINE"]
        return jsonify(
            pipeline=current_pipeline.stats.to_dict(),
            cache=current_pipeline.cache_stats(),
        )

    return app


if __name__ == "__main__":  # pragma: no cover - manual local run only
    flask_app = create_app()
    flask_app.run(host="0.0.0.0", port=8003)  # noqa: S104 -- container-facing dev server
