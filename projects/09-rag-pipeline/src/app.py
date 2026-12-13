"""Milestone 19's "proper API-shaped entry point": a small Flask service
wrapping `pipeline.RagPipeline` behind `/health` and `/query`.

Framework note (same substitution as Milestone 3's `service/app.py`,
re-stated here rather than just cross-referenced, since this is a different
project): this environment's Bash network access doesn't reach PyPI, so
FastAPI can't be installed. Flask and Pydantic *are* already installed, so
this API is built on Flask with Pydantic request validation -- a like-for-
like substitution, not a reduced one. Flask's own `test_client()` plays the
role FastAPI's `TestClient` would in `tests/test_app.py`.

Deliberately out of scope for *this* milestone (see `pipeline.py`'s module
docstring for the full rationale): rate limiting, structured per-request
JSON logging, and request-size limits. Milestone 3's API already has all
three (Milestones 12 and 14), and Milestone 25 ("RAG API service") is where
this API gets the same hardening -- scoped out here deliberately so this
milestone stays about end-to-end pipeline *correctness*, not re-doing that
earlier hardening work a second time.

Endpoints:
    GET  /health  -> 200 {"status": "ok"} once the index is built and
                     populated; 503 {"status": "not_ready"} if somehow not
                     (defensive -- `create_app` always builds the pipeline
                     before serving, so this should only ever be reachable
                     if a future caller passes an unbuilt pipeline in).
    POST /query   -> body: {"question": str, "n_results": int (optional,
                     default 3)}. Returns the question, generated answer,
                     sources, supporting sentences, and whether the answer
                     is grounded. 400 on a non-JSON/empty body, 422 on a
                     missing/blank/oversized question or an out-of-range
                     `n_results`.
"""
from __future__ import annotations

from typing import Any

from flask import Flask, Response, jsonify, request
from pipeline import RagPipeline
from pydantic import ValidationError
from schemas import QueryRequest


def create_app(pipeline: RagPipeline | None = None) -> Flask:
    """Builds (unless one is injected, which every test in `test_app.py`
    does to avoid rebuilding the index once per test) a `RagPipeline` and
    wraps it in a Flask app."""
    app = Flask(__name__)
    app.config["PIPELINE"] = pipeline if pipeline is not None else RagPipeline.build_default()

    @app.get("/health")
    def health() -> tuple[Response, int] | Response:
        rag: RagPipeline = app.config["PIPELINE"]
        if not rag.is_ready:
            return jsonify(status="not_ready"), 503
        return jsonify(status="ok")

    @app.post("/query")
    def query() -> tuple[Response, int] | Response:
        rag: RagPipeline = app.config["PIPELINE"]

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

        answer = rag.ask(payload.question, n_results=payload.n_results)
        return jsonify(
            question=answer.question,
            answer=answer.answer,
            sources=answer.sources,
            supporting_sentences=answer.supporting_sentences,
            grounded=answer.grounded,
            backend=answer.backend,
        )

    return app


if __name__ == "__main__":  # pragma: no cover - manual local run only
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8001)
