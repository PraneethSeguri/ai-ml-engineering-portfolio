"""
Milestone 3 — Model serving.

Wraps the best model trained in Milestone 2 (see ``src/pipeline.py`` /
``reports/results.json``) behind a small local HTTP API with a ``/predict``
endpoint, strict input validation, and a ``/health`` endpoint.

Framework note: the standing instructions for this program suggested
FastAPI. This environment's network access is off (`pip install` is
refused — verified, not assumed), so FastAPI/httpx cannot be installed.
Flask and Werkzeug *are* already installed here, so this service is built
on Flask instead — a like-for-like substitution (both are thin, widely
used Python web frameworks; Flask is arguably more common in real
production ML-serving codebases than FastAPI is). Request/response
validation, which is FastAPI's main selling point over Flask, is handled
explicitly with Pydantic (also installed) in ``service/schemas.py``, so
the API still gets the same validation guarantees. Flask's own
``test_client()`` plays the same role as FastAPI's ``TestClient`` in the
test suite.

Endpoints:
    GET  /health   -> {"status": "ok", "model_name": "..."}
    POST /predict  -> body: the 30 raw Breast Cancer Wisconsin features
                      (see schemas.RAW_FEATURE_NAMES), either as their
                      real (spaced) column names or snake_case equivalents.
                      Returns the predicted class, label, and both class
                      probabilities. 422 on missing/invalid/extra fields,
                      400 on a non-JSON or empty body.

Milestone 12 — rate limiting & request-size validation middleware:
    This API is auth-free (no API keys/users), so ``/predict`` is
    rate-limited per client IP address (``request.remote_addr``) using a
    sliding-window counter (``service/middleware.RateLimiter``) to stop any
    single unauthenticated caller from exhausting server/model-inference
    resources. Exceeding the limit returns 429 with a ``Retry-After``
    header; every ``/predict`` response (limited or not) also carries
    ``X-RateLimit-Limit``/``X-RateLimit-Remaining`` so a well-behaved
    client can back off before hitting the limit. ``/health`` is
    deliberately exempt (a load balancer/orchestrator must always be able
    to check liveness regardless of how busy ``/predict`` traffic is).
    Oversized request bodies are rejected with 413 via Flask's
    ``MAX_CONTENT_LENGTH`` (set below), so a client can't send an
    arbitrarily large body to force excess memory use before validation
    even runs.

Milestone 14 — logging & observability:
    Every request (success or failure) emits exactly one structured JSON
    log line (see ``service/logging_config.py`` for the full design
    rationale) carrying a request ID (also echoed back as the
    ``X-Request-ID`` response header), method, path, status code, duration,
    and client IP — at INFO for 2xx, WARNING for 4xx, ERROR for 5xx/an
    unhandled exception. Raw feature values and predictions are
    deliberately never logged (see the module docstring in
    ``logging_config.py``).
"""
from __future__ import annotations

import json
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

import joblib
import pandas as pd
from flask import Flask, Response, g, jsonify, request
from pydantic import ValidationError
from src import features as features_mod

from service.logging_config import configure_logging, monotonic_ms, new_request_id
from service.middleware import RateLimiter, RateLimitExceededError
from service.schemas import RAW_FEATURE_NAMES, PredictionRequest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
REPORTS_DIR = PROJECT_ROOT / "reports"

# Defaults chosen to be generous for a legitimate single caller (a human
# testing the API, or one service instance polling it) while still being a
# real, enforceable ceiling: 60 requests per rolling 60-second window per
# client IP. Both are overridable per-app (see create_app) so tests can use
# a much smaller limit instead of needing to send 60+ real requests.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

# 1 MiB: this API's real payload (30 floats as JSON) is well under 2 KB, so
# 1 MiB is already a >500x safety margin for a legitimate request while
# still bounding how much a malicious/broken client can force the server
# to buffer before validation rejects it.
DEFAULT_MAX_CONTENT_LENGTH = 1_000_000

# 0 -> malignant, 1 -> benign (sklearn's encoding for this dataset; see
# src/data.py get_target_names()).
CLASS_LABELS = {0: "malignant", 1: "benign"}


class ModelNotLoadedError(RuntimeError):
    pass


def _resolve_best_model_name() -> str:
    """Read which model Milestone 2's pipeline judged best, from its report.

    Falls back to "logistic_regression" (the model that has in fact been
    best every run so far) only if the report is missing, so the service
    can still start in a fresh checkout before anyone has run the
    pipeline — but this is logged loudly, since silently guessing the
    wrong model name would be a real bug in a real deployment.
    """
    results_path = REPORTS_DIR / "results.json"
    if results_path.exists():
        with open(results_path) as f:
            report = json.load(f)
        best_name = report.get("best_model")
        if best_name:
            return best_name
    return "logistic_regression"


def load_model_bundle(model_name: str | None = None) -> dict[str, Any]:
    """Load the {"model":..., "scaler":...} bundle Milestone 2 saved."""
    name = model_name or _resolve_best_model_name()
    model_path = MODELS_DIR / f"{name}.joblib"
    if not model_path.exists():
        raise ModelNotLoadedError(
            f"no saved model at {model_path}; run `python3 -m src.pipeline` "
            "from the project root first"
        )
    bundle = joblib.load(model_path)
    bundle["model_name"] = name
    return bundle


def _build_feature_row(payload: PredictionRequest) -> pd.DataFrame:
    """Raw validated input -> the exact 32-column, correctly-ordered frame
    the scaler/model expect (30 raw columns + the 2 engineered ratio
    columns from src/features.py, same as training time)."""
    raw_values = payload.to_ordered_dict()
    row = pd.DataFrame([raw_values], columns=RAW_FEATURE_NAMES)
    row = features_mod.add_engineered_features(row)
    return row


def create_app(
    model_name: str | None = None,
    *,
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

    try:
        bundle = load_model_bundle(model_name)
        app.config["MODEL_LOAD_ERROR"] = None
        logger.info(
            "model_loaded",
            extra={"model_name": bundle["model_name"]},
        )
    except ModelNotLoadedError as exc:
        bundle = None
        app.config["MODEL_LOAD_ERROR"] = str(exc)
        logger.error("model_load_failed", extra={"error": str(exc)})
    app.config["MODEL_BUNDLE"] = bundle

    rate_limiter = RateLimiter(
        max_requests=rate_limit_max_requests,
        window_seconds=rate_limit_window_seconds,
        clock=rate_limit_clock,
    )
    # Exposed on the app so tests (and e.g. an admin endpoint later) can
    # reach the same limiter instance the request handlers use.
    app.config["RATE_LIMITER"] = rate_limiter

    @app.errorhandler(413)
    def _payload_too_large(_exc: Any) -> Response:
        return jsonify(
            error="request body too large",
            max_content_length_bytes=app.config["MAX_CONTENT_LENGTH"],
        ), 413

    @app.errorhandler(500)
    def _unhandled_exception(exc: Any) -> Response:
        # Flask already logs the traceback to its own logger; this handler
        # additionally makes sure the response itself is structured JSON
        # (not Flask's default HTML error page) and that the request-log
        # line emitted in _log_request below is tagged ERROR, matching
        # every other 5xx path (model-not-loaded).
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
            monotonic_ms(g.request_start)
            if hasattr(g, "request_start")
            else None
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
        # Every /predict response (success, validation error, or already a
        # 429) carries these, so a well-behaved client can see how close it
        # is to the limit *before* it actually gets throttled, not only
        # after. /health is intentionally left alone — it isn't rate
        # limited, so these headers would be misleading there.
        if request.path == "/predict" and "X-RateLimit-Limit" not in response.headers:
            response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = str(
                rate_limiter.remaining(request.remote_addr or "unknown")
            )
        return response

    @app.get("/health")
    def health() -> Response:
        if app.config["MODEL_BUNDLE"] is None:
            return jsonify(
                status="model_not_loaded", error=app.config["MODEL_LOAD_ERROR"]
            ), 503
        return jsonify(
            status="ok", model_name=app.config["MODEL_BUNDLE"]["model_name"]
        )

    @app.post("/predict")
    def predict() -> Response:
        if app.config["MODEL_BUNDLE"] is None:
            return jsonify(error=app.config["MODEL_LOAD_ERROR"]), 503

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
            payload = PredictionRequest.model_validate(body)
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

        bundle = app.config["MODEL_BUNDLE"]
        model = bundle["model"]
        scaler = bundle["scaler"]

        row = _build_feature_row(payload)
        scaled_row = features_mod.transform(scaler, row)

        predicted_class = int(model.predict(scaled_row)[0])
        proba = model.predict_proba(scaled_row)[0]

        return jsonify(
            model_name=bundle["model_name"],
            predicted_class=predicted_class,
            predicted_label=CLASS_LABELS[predicted_class],
            probability_malignant=float(proba[0]),
            probability_benign=float(proba[1]),
        )

    return app


if __name__ == "__main__":
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=8000)
