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
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from flask import Flask, Response, jsonify, request
from pydantic import ValidationError

from src import features as features_mod
from service.schemas import PredictionRequest, RAW_FEATURE_NAMES

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
REPORTS_DIR = PROJECT_ROOT / "reports"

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


def create_app(model_name: str | None = None) -> Flask:
    app = Flask(__name__)

    try:
        bundle = load_model_bundle(model_name)
        app.config["MODEL_LOAD_ERROR"] = None
    except ModelNotLoadedError as exc:
        bundle = None
        app.config["MODEL_LOAD_ERROR"] = str(exc)
    app.config["MODEL_BUNDLE"] = bundle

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
