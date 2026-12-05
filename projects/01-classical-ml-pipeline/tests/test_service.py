"""
Tests for the Milestone 3 model-serving API (service/app.py).

Uses Flask's built-in ``test_client()`` (the Flask equivalent of FastAPI's
``TestClient``) — no real network socket is opened, so these tests are
fast and hermetic.
"""
from __future__ import annotations

import math

import pytest

from service.app import create_app
from service.schemas import RAW_FEATURE_NAMES
from src import data as data_mod
from src import features as features_mod
from src import pipeline


@pytest.fixture(scope="module")
def pipeline_report():
    """Make sure a real, current model + report exist on disk before the
    service tests run (mirrors what the daily automation does), and hand
    back the report so tests can assert against it."""
    return pipeline.run_pipeline(random_state=42)


@pytest.fixture()
def client(pipeline_report):
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c


@pytest.fixture(scope="module")
def sample_rows():
    """A couple of real rows (one malignant, one benign ground truth) from
    the actual dataset, as plain {raw_column_name: value} dicts — these
    are genuine measurements, not hand-made numbers, so the test exercises
    the real preprocessing/scaling path end to end."""
    df = data_mod.load_raw_dataframe()
    malignant_row = df[df["diagnosis"] == 0].iloc[0]
    benign_row = df[df["diagnosis"] == 1].iloc[0]

    def to_payload(row) -> dict:
        return {name: float(row[name]) for name in RAW_FEATURE_NAMES}

    return {
        "malignant": to_payload(malignant_row),
        "benign": to_payload(benign_row),
    }


def test_health_returns_ok_and_model_name(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "ok"
    assert body["model_name"] in {"logistic_regression", "random_forest"}


def test_predict_valid_sample_returns_well_formed_response(client, sample_rows):
    resp = client.post("/predict", json=sample_rows["benign"])
    assert resp.status_code == 200
    body = resp.get_json()

    assert body["predicted_class"] in (0, 1)
    assert body["predicted_label"] in ("malignant", "benign")
    assert 0.0 <= body["probability_malignant"] <= 1.0
    assert 0.0 <= body["probability_benign"] <= 1.0
    assert math.isclose(
        body["probability_malignant"] + body["probability_benign"], 1.0, abs_tol=1e-6
    )


def test_predict_matches_the_underlying_trained_model_directly(
    client, sample_rows, pipeline_report
):
    """The API's prediction for a real sample must match what you get
    calling the trained model directly (via src/*), proving the service
    isn't silently reordering/mis-scaling features on the way in."""
    best_name = pipeline_report["best_model"]

    df = data_mod.load_raw_dataframe()
    df = features_mod.add_engineered_features(df)
    splits = data_mod.split_dataset(df, target_col="diagnosis", random_state=42)
    scaler = features_mod.fit_scaler(splits["X_train"])

    import pandas as pd
    from src import train as train_mod

    X_train = features_mod.transform(scaler, splits["X_train"])
    trained = {m.name: m.model for m in train_mod.train_all(X_train, splits["y_train"])}
    model = trained[best_name]

    for expected_label, raw_payload in sample_rows.items():
        row = pd.DataFrame([raw_payload], columns=RAW_FEATURE_NAMES)
        row = features_mod.add_engineered_features(row)
        scaled = features_mod.transform(scaler, row)
        direct_pred = int(model.predict(scaled)[0])

        resp = client.post("/predict", json=raw_payload)
        assert resp.status_code == 200
        api_pred = resp.get_json()["predicted_class"]

        assert api_pred == direct_pred, (
            f"API prediction for the real '{expected_label}' sample diverged "
            "from calling the same trained model directly"
        )


def test_predict_missing_field_returns_422(client, sample_rows):
    incomplete = dict(sample_rows["benign"])
    del incomplete["mean radius"]

    resp = client.post("/predict", json=incomplete)
    assert resp.status_code == 422
    body = resp.get_json()
    assert body["error"] == "validation failed"
    assert any("mean radius" in d["field"] for d in body["details"])


def test_predict_negative_value_rejected(client, sample_rows):
    bad = dict(sample_rows["benign"])
    bad["mean area"] = -5.0

    resp = client.post("/predict", json=bad)
    assert resp.status_code == 422
    body = resp.get_json()
    assert any("mean area" in d["field"] for d in body["details"])


def test_predict_wrong_type_rejected(client, sample_rows):
    bad = dict(sample_rows["benign"])
    bad["mean radius"] = "not-a-number"

    resp = client.post("/predict", json=bad)
    assert resp.status_code == 422


def test_predict_unknown_extra_field_rejected(client, sample_rows):
    bad = dict(sample_rows["benign"])
    bad["some_made_up_column"] = 1.0

    resp = client.post("/predict", json=bad)
    assert resp.status_code == 422


def test_predict_non_json_body_returns_400(client):
    resp = client.post(
        "/predict", data="not json at all", content_type="application/json"
    )
    assert resp.status_code == 400


def test_predict_empty_object_lists_all_missing_fields(client):
    resp = client.post("/predict", json={})
    assert resp.status_code == 422
    body = resp.get_json()
    assert len(body["details"]) == len(RAW_FEATURE_NAMES)


def test_predict_accepts_snake_case_field_names_too(client, sample_rows):
    """populate_by_name=True means callers can use Python-friendly
    snake_case keys instead of the dataset's original spaced names."""
    snake_payload = {
        name.replace(" ", "_"): value for name, value in sample_rows["benign"].items()
    }
    resp = client.post("/predict", json=snake_payload)
    assert resp.status_code == 200
