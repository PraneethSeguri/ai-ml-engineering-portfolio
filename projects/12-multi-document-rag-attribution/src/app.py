"""Milestone 23's API-shaped entry point: a small Flask service wrapping
`MultiDocRagPipeline` behind `/health` and `/query`, following the exact
Flask + Pydantic substitution Milestone 3 and Milestone 19 already
established and documented (no PyPI access in this environment to install
FastAPI; Flask and Pydantic are already installed).

The one real difference from Milestone 19's `/query` response: `sources`
here is a list of structured per-document attribution objects (`doc_id`,
`title`, `sentences`, `sentence_count`, `top_relevance`, `mean_relevance`),
plus top-level `document_count` and `is_multi_document` fields -- not a
flattened list of source-name strings. That structured attribution, in the
actual API response, is this milestone's deliverable; see
`attribution.py`'s module docstring for the full "why" behind the data
shape.

Deliberately out of scope, same rationale Milestone 19 already stated for
its own API: rate limiting, structured per-request logging, and
request-size limits are Milestone 25's job, not this one's.
"""
from __future__ import annotations

from typing import Any

from flask import Flask, Response, jsonify, request
from multi_doc_pipeline import MultiDocRagPipeline
from pipeline_access import QueryRequest
from pydantic import ValidationError


def create_app(pipeline: MultiDocRagPipeline | None = None) -> Flask:
    """Builds (unless one is injected, which every test in `test_app.py`
    does to avoid rebuilding the index once per test) a
    `MultiDocRagPipeline` and wraps it in a Flask app."""
    app = Flask(__name__)
    app.config["PIPELINE"] = (
        pipeline if pipeline is not None else MultiDocRagPipeline.build_default()
    )

    @app.get("/health")
    def health() -> tuple[Response, int] | Response:
        rag: MultiDocRagPipeline = app.config["PIPELINE"]
        if not rag.is_ready:
            return jsonify(status="not_ready"), 503
        return jsonify(status="ok")

    @app.post("/query")
    def query() -> tuple[Response, int] | Response:
        rag: MultiDocRagPipeline = app.config["PIPELINE"]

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
        return jsonify(answer.to_dict())

    return app


if __name__ == "__main__":  # pragma: no cover - manual local run only
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8002)
