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


# ---------------------------------------------------------------------------
# Milestone 12 — rate limiting & request-size validation middleware tests.
# ---------------------------------------------------------------------------


class FakeClock:
    """A controllable clock for the rate limiter, mirroring
    tests/test_middleware.py's helper (duplicated rather than imported
    across test modules to keep each test file independently readable)."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


@pytest.fixture()
def rate_limited_client(pipeline_report):
    """A second, independently-configured app instance with a small,
    deterministic rate limit (3 requests / 10s) and a fake clock, so these
    tests don't have to send 60+ real requests or depend on real timing."""
    clock = FakeClock()
    app = create_app(
        rate_limit_max_requests=3,
        rate_limit_window_seconds=10.0,
        rate_limit_clock=clock,
    )
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c, clock


def test_predict_responses_carry_rate_limit_headers(client, sample_rows):
    resp = client.post("/predict", json=sample_rows["benign"])
    assert resp.status_code == 200
    assert "X-RateLimit-Limit" in resp.headers
    assert "X-RateLimit-Remaining" in resp.headers
    assert int(resp.headers["X-RateLimit-Remaining"]) == int(
        resp.headers["X-RateLimit-Limit"]
    ) - 1


def test_health_endpoint_never_carries_rate_limit_headers(client):
    """/health is explicitly exempt from rate limiting (a liveness check
    must always work), so it must not advertise a rate-limit budget it
    doesn't actually enforce."""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert "X-RateLimit-Limit" not in resp.headers
    assert "X-RateLimit-Remaining" not in resp.headers


def test_requests_within_the_limit_all_succeed(rate_limited_client, sample_rows):
    c, _clock = rate_limited_client
    for i in range(3):
        resp = c.post("/predict", json=sample_rows["benign"])
        assert resp.status_code == 200, f"request {i + 1}/3 should have succeeded"
        assert resp.headers["X-RateLimit-Remaining"] == str(2 - i)


def test_the_request_over_the_limit_returns_429_with_retry_after(
    rate_limited_client, sample_rows
):
    c, _clock = rate_limited_client
    for _ in range(3):
        resp = c.post("/predict", json=sample_rows["benign"])
        assert resp.status_code == 200

    resp = c.post("/predict", json=sample_rows["benign"])
    assert resp.status_code == 429
    body = resp.get_json()
    assert body["error"] == "rate limit exceeded"
    assert "retry_after_seconds" in body
    assert "Retry-After" in resp.headers
    assert int(resp.headers["Retry-After"]) >= 1
    assert resp.headers["X-RateLimit-Remaining"] == "0"


def test_rate_limit_recovers_once_the_window_slides(rate_limited_client, sample_rows):
    c, clock = rate_limited_client
    for _ in range(3):
        assert c.post("/predict", json=sample_rows["benign"]).status_code == 200

    assert c.post("/predict", json=sample_rows["benign"]).status_code == 429

    clock.advance(10.01)  # past the 10s window: the first 3 requests expire

    resp = c.post("/predict", json=sample_rows["benign"])
    assert resp.status_code == 200


def test_rate_limit_is_rejected_before_body_validation_runs(rate_limited_client):
    """A client already over budget should get 429, not 422 — the rate
    limit is meant to shed load cheaply, before any of the more expensive
    JSON-parsing/Pydantic-validation/model-inference work happens, even
    for a request whose body is garbage."""
    c, _clock = rate_limited_client
    for _ in range(3):
        c.post("/predict", json={})  # malformed bodies still count against the limit

    resp = c.post("/predict", json={"this is not": "a valid payload"})
    assert resp.status_code == 429


def test_rate_limit_is_tracked_independently_per_client_ip(
    rate_limited_client, sample_rows
):
    c, _clock = rate_limited_client
    for _ in range(3):
        resp = c.post(
            "/predict",
            json=sample_rows["benign"],
            environ_overrides={"REMOTE_ADDR": "10.0.0.1"},
        )
        assert resp.status_code == 200

    # client "10.0.0.1" is now at its limit...
    resp = c.post(
        "/predict",
        json=sample_rows["benign"],
        environ_overrides={"REMOTE_ADDR": "10.0.0.1"},
    )
    assert resp.status_code == 429

    # ...but a different client IP has its own, untouched budget.
    resp = c.post(
        "/predict",
        json=sample_rows["benign"],
        environ_overrides={"REMOTE_ADDR": "10.0.0.2"},
    )
    assert resp.status_code == 200


def test_health_endpoint_is_exempt_from_rate_limiting(rate_limited_client):
    """Exhaust /predict's budget, then confirm /health is still reachable
    — a load balancer/orchestrator's liveness probe must never be starved
    out by unrelated /predict traffic."""
    c, _clock = rate_limited_client
    for _ in range(3):
        c.get("/health")  # /health calls must not consume /predict's budget

    resp = c.get("/health")
    assert resp.status_code == 200


def test_oversized_request_body_is_rejected_with_413(client):
    # create_app's default MAX_CONTENT_LENGTH is 1_000_000 bytes; send a
    # body well past that (a real attacker wouldn't politely stop at a
    # few KB over, so this test doesn't either).
    huge_body = b'{"padding": "' + (b"x" * 2_000_000) + b'"}'
    resp = client.post(
        "/predict", data=huge_body, content_type="application/json"
    )
    assert resp.status_code == 413
    body = resp.get_json()
    assert "too large" in body["error"]


def test_a_reasonably_sized_body_near_but_under_the_limit_is_not_rejected_for_size(
    client, sample_rows
):
    """Guards against an overly-aggressive size check: a real, legitimate
    30-feature payload (under 2KB) must never be rejected as 'too large'."""
    resp = client.post("/predict", json=sample_rows["benign"])
    assert resp.status_code != 413


def test_custom_max_content_length_is_honored(pipeline_report, sample_rows):
    """The limit is configurable per-app (not a hardcoded global), so a
    deployment can tune it without touching the middleware's code."""
    import json as json_mod

    app = create_app(max_content_length=100)  # smaller than a real payload
    app.config.update(TESTING=True)
    with app.test_client() as c:
        body = json_mod.dumps(sample_rows["benign"]).encode()
        assert len(body) > 100  # sanity check: the real payload exceeds this limit
        resp = c.post("/predict", data=body, content_type="application/json")
        assert resp.status_code == 413
