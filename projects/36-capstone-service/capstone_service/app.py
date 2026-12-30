"""
Milestone 53 -- the capstone's HTTP layer: deployment packaging.

**Naming note.** This package is `capstone_service`, not the more obvious
`service` -- deliberately, for the exact same module-name-collision reason
`capstone_access.py`'s own docstring documents for Milestone 34's
identically-named `capstone_access.py`/`capstone_graph.py`: Project 01
already has its own top-level `service` package
(`projects/01-classical-ml-pipeline/service/`), and this module needs
*both* packages importable at once -- Project 01's real `service.
middleware`/`service.logging_config` (reused below) *and* this project's
own app/schemas modules. A same-named `service` package here would shadow
Project 01's the moment this project's own root landed on `sys.path`
ahead of it (whichever root is inserted later wins, since `sys.path.
insert(0, ...)` always goes to the front) -- confirmed the hard way
first: an earlier version of this file under `service/app.py` made `from
service.app import create_app` resolve to Project 01's `create_app`
instead of this project's own, failing every test with `TypeError:
create_app() got an unexpected keyword argument 'deps'`. Renaming this
project's own package sidesteps the collision entirely, the same "give
the second same-shaped thing its own name" fix `capstone_access.py` used
file-path loading for; a plain rename is simpler here since (unlike
Milestone 34's `capstone_access.py`/`capstone_graph.py`) nothing else in
this repo already depends on this package being named `service`.

**Why this didn't exist before now.** Milestones 47-52 proved the capstone
*graph* itself works -- `scripts/demo_skeleton.py` builds one
`CapstoneGraphDeps`/compiled graph and calls `run_capstone_turn()` directly
from a Python process, and every existing test file does the same. That's
the right order (prove the control flow and every real tool wiring before
building a transport around it), but "a Python object someone imports"
still isn't how anyone *deploys* the capstone -- the exact same gap
Milestone 25 closed for the Phase 2 RAG pipeline (`14-rag-api-service`) and
Milestone 40 closed for the Phase 3 agent (`29-agent-api-service`). This
module is that same step for Phase 4's capstone: one real, hardened Flask
API in front of `capstone_graph.run_capstone_turn()`, so Milestone 53's
`Dockerfile`/`docker-compose.yml` have something to containerize and a
human/another service can actually reach this project over HTTP instead of
only from a test file or a demo script.

**Reuse, not reinvention -- again.** Every piece of request-handling
*infrastructure* below is Project 01's own `service/middleware.py`
(`RateLimiter`) and `service/logging_config.py` (`configure_logging`,
`new_request_id`, `monotonic_ms`), imported unchanged via the same
`sys.path` insert `diagnosis_tool.py` already performs at import time
(Milestone 50) -- by the time this module runs, `capstone_access` (which
imports `diagnosis_tool`) has already put Project 01's root on
`sys.path`, so `from service.middleware import RateLimiter` below resolves
to Project 01's real module, not a second copy of it. This mirrors
Milestone 40's own API, which reused Milestone 12/14's rate
limiter/logging unchanged for the agent API; this project reuses the
*same* two modules a second time, for a third API, rather than each
service growing its own.

**What's genuinely new here**: everything that's specific to serving the
*capstone graph itself* rather than a single-tool service --
`create_app()` builds exactly one `CapstoneGraphDeps`/compiled graph per
process (the same "expensive dependencies built once, shared across every
request" shape `CapstoneGraphDeps`'s own docstring describes for a
"service/session"), and `POST /chat` is a thin, single endpoint that
hands one message to `run_capstone_turn()` and reports back the route it
took, whether it was blocked, and the final reply -- deliberately *not* a
session-based API with per-conversation memory like Milestone 40's
`POST /sessions/<id>/messages` (that would be real, separate scope: this
project's `ConversationalAgent` memory, per `CapstoneGraphDeps.
conversational_agent`, already lives for the lifetime of one process the
same way `rag_tool`/`diagnosis_tool` do -- multiple callers sharing one
process today implicitly share that memory, which is an honest,
documented limitation of this milestone, not a silent bug -- see
README "Milestone 53" for the follow-up this flags for a future
milestone).

Endpoints:
    GET  /health -> {"status": "ok", "component_versions": {...}}
    POST /chat   -> body: {"message": "<text>"}
                    returns: {"route", "blocked", "block_reason", "reply"}
                    422 on a missing/blank/oversized message, 400 on a
                    non-JSON body, 429 (with Retry-After) over the rate
                    limit.
"""
from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from flask import Flask, Response, g, jsonify, request
from pydantic import ValidationError

_THIS_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_SRC_ROOT = _THIS_PROJECT_ROOT / "src"
if str(_SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(_SRC_ROOT))

# Importing `capstone_access` (transitively, via `capstone_graph`) is what
# puts Project 01's root onto `sys.path` (see `diagnosis_tool.py`'s own
# module docstring) -- `capstone_graph` must be imported before the
# `service.middleware`/`service.logging_config` imports below for that
# reason, not just for its own symbols.
from capstone_graph import CapstoneGraphDeps, build_capstone_graph, run_capstone_turn  # noqa: E402
from service.logging_config import configure_logging, monotonic_ms, new_request_id  # noqa: E402
from service.middleware import RateLimiter, RateLimitExceededError  # noqa: E402
from tracer import Tracer  # noqa: E402

from capstone_service.schemas import ChatRequest  # noqa: E402

# Same defaults Project 01's own `/predict` uses (60 requests / rolling
# 60s window per client IP) -- a chat turn through this graph is at most
# as expensive as a single RAG/diagnosis/agent call those limits were
# already sized for, so there's no reason for a different budget here.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

# A chat message is capped at 4000 chars (`ChatRequest`); comfortably
# generous headroom above that as a raw-body ceiling, same "real payload
# is tiny, this is a safety margin against a malicious/broken client, not
# a real limit" reasoning as Project 01's own `DEFAULT_MAX_CONTENT_LENGTH`.
DEFAULT_MAX_CONTENT_LENGTH = 200_000


def create_app(
    deps: CapstoneGraphDeps | None = None,
    *,
    rate_limit_max_requests: int = DEFAULT_RATE_LIMIT_MAX_REQUESTS,
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    max_content_length: int = DEFAULT_MAX_CONTENT_LENGTH,
    rate_limit_clock: Callable[[], float] = time.monotonic,
    log_stream: TextIO | None = None,
    log_level: int = logging.INFO,
) -> Flask:
    """Builds the Flask app around exactly one `CapstoneGraphDeps`/compiled
    graph (built once here, not per-request) -- a caller/test can pass its
    own `deps` (e.g. with `track_runs=False` or a `tmp_path`-backed
    `CapstoneRunTracker`, the same isolation pattern Milestone 51/52's own
    tests already use) instead of paying for the real default one
    (`RegistryDrivenRagTool` cold-starting a full `RagPipeline`,
    `DiagnosisTool` loading Project 01's real trained model) in every
    test."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length

    logger = configure_logging(stream=log_stream or sys.stdout, level=log_level)
    app.config["LOGGER"] = logger

    graph_deps = deps if deps is not None else CapstoneGraphDeps(tracer=Tracer())
    app.config["CAPSTONE_DEPS"] = graph_deps
    app.config["COMPILED_GRAPH"] = build_capstone_graph(graph_deps)
    logger.info(
        "capstone_graph_built",
        extra={"component_versions": graph_deps.active_component_versions},
    )

    rate_limiter = RateLimiter(
        max_requests=rate_limit_max_requests,
        window_seconds=rate_limit_window_seconds,
        clock=rate_limit_clock,
    )
    app.config["RATE_LIMITER"] = rate_limiter

    @app.errorhandler(413)
    def _payload_too_large(_exc: Any) -> Response:
        return jsonify(
            error="request body too large",
            max_content_length_bytes=app.config["MAX_CONTENT_LENGTH"],
        ), 413

    @app.errorhandler(500)
    def _unhandled_exception(exc: Any) -> Response:
        # Same discipline as Project 01's own handler: the graph's own
        # nodes already catch a failing tool call and report it in the
        # reply (`_act_research_question`/`_act_diagnosis_request` never
        # let a tool exception reach this far -- see their own
        # docstrings), so a 500 here means a genuine bug in this HTTP
        # layer itself, not an ordinary "the RAG tool was down" case.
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

        duration_ms = (
            monotonic_ms(g.request_start) if hasattr(g, "request_start") else None
        )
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
        if request.path == "/chat" and "X-RateLimit-Limit" not in response.headers:
            response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = str(
                rate_limiter.remaining(request.remote_addr or "unknown")
            )
        return response

    @app.get("/health")
    def health() -> Response:
        # Milestone 54: surfaces the AWS half's artifact-backup/
        # verification status (`capstone_artifact_storage.py`, resolved
        # once at `CapstoneGraphDeps.__post_init__`) and the GCP half's
        # cloud-event-driven metrics rollup (`capstone_event_notifier.py`,
        # updated on every served turn via `record_run_node`) alongside the
        # existing component-version snapshot -- all three answer the same
        # kind of question a real `/health` endpoint should: is what's
        # actually running the thing we think is running, and is it
        # behaving.
        cloud_metrics = (
            graph_deps.event_notifier.metrics.to_dict() if graph_deps.event_notifier is not None else None
        )
        return jsonify(
            status="ok",
            component_versions=graph_deps.active_component_versions,
            artifact_storage=graph_deps.artifact_backup_status or None,
            cloud_metrics=cloud_metrics,
        )

    @app.post("/chat")
    def chat() -> Response:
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

        body = request.get_json(silent=True)
        if body is None:
            return jsonify(error="request body must be valid JSON"), 400
        if not isinstance(body, dict):
            return jsonify(error="request body must be a JSON object"), 422

        try:
            payload = ChatRequest.model_validate(body)
        except ValidationError as exc:
            return jsonify(
                error="validation failed",
                details=[
                    {
                        "field": ".".join(str(p) for p in err["loc"]),
                        "message": err["msg"],
                    }
                    for err in exc.errors()
                ],
            ), 422

        state = run_capstone_turn(app.config["COMPILED_GRAPH"], payload.message)

        return jsonify(
            route=state.get("route"),
            blocked=bool(state.get("blocked", False)),
            block_reason=state.get("block_reason"),
            reply=state.get("final_reply"),
        )

    return app


if __name__ == "__main__":
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8010)
