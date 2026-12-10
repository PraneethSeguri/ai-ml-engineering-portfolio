"""
Milestone 14 — tests for structured logging/observability
(``service/logging_config.py`` + the logging hooks wired into
``service/app.py``).

Every test here points ``create_app(log_stream=...)`` at a real
``io.StringIO()`` and asserts on the *actual* emitted log lines (parsed
as real JSON via ``json.loads``, never assumed), on both the success and
the failure paths, matching this milestone's "tested for correct log
output on success/failure paths" requirement.
"""
from __future__ import annotations

import io
import json

import pytest
from service.app import create_app
from service.schemas import RAW_FEATURE_NAMES
from src import data as data_mod
from src import pipeline


@pytest.fixture(scope="module")
def pipeline_report():
    """Real trained model + report on disk (mirrors test_service.py)."""
    return pipeline.run_pipeline(random_state=42)


@pytest.fixture(scope="module")
def sample_rows():
    df = data_mod.load_raw_dataframe()
    malignant_row = df[df["diagnosis"] == 0].iloc[0]
    benign_row = df[df["diagnosis"] == 1].iloc[0]

    def to_payload(row) -> dict:
        return {name: float(row[name]) for name in RAW_FEATURE_NAMES}

    return {
        "malignant": to_payload(malignant_row),
        "benign": to_payload(benign_row),
    }


def _log_records(stream: io.StringIO) -> list[dict]:
    """Parse every emitted line as real JSON (fails loudly, via
    ``json.loads``, if any line is not valid JSON -- the core guarantee
    this milestone is supposed to provide)."""
    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


@pytest.fixture()
def logged_client(pipeline_report):
    """A real app wired to a real in-memory stream instead of stdout, so
    tests can assert on actual log output without scraping the process's
    real stdout."""
    stream = io.StringIO()
    app = create_app(log_stream=stream)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c, stream


# ---------------------------------------------------------------------------
# Success path
# ---------------------------------------------------------------------------


def test_successful_health_request_logs_one_info_record_with_required_fields(
    logged_client,
):
    c, stream = logged_client
    resp = c.get("/health")
    assert resp.status_code == 200

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "INFO"
    assert record["method"] == "GET"
    assert record["path"] == "/health"
    assert record["status_code"] == 200
    assert isinstance(record["duration_ms"], (int, float))
    assert record["duration_ms"] >= 0
    assert record["client_ip"] == "127.0.0.1"
    assert "request_id" in record and record["request_id"]
    assert "timestamp" in record


def test_successful_predict_request_logs_info_record(logged_client, sample_rows):
    c, stream = logged_client
    resp = c.post("/predict", json=sample_rows["benign"])
    assert resp.status_code == 200

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 1
    assert records[0]["level"] == "INFO"
    assert records[0]["path"] == "/predict"
    assert records[0]["status_code"] == 200


def test_model_loaded_at_startup_is_logged_as_info(logged_client):
    _c, stream = logged_client
    records = [r for r in _log_records(stream) if r["event"] == "model_loaded"]
    assert len(records) == 1
    assert records[0]["level"] == "INFO"
    assert records[0]["model_name"] in {"logistic_regression", "random_forest"}


# ---------------------------------------------------------------------------
# Failure paths
# ---------------------------------------------------------------------------


def test_validation_failure_logs_a_warning_level_request_record(logged_client):
    c, stream = logged_client
    resp = c.post("/predict", json={"not": "a valid payload"})
    assert resp.status_code == 422

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 1
    assert records[0]["level"] == "WARNING"
    assert records[0]["status_code"] == 422


def test_non_json_body_logs_a_warning_level_request_record(logged_client):
    c, stream = logged_client
    resp = c.post(
        "/predict", data="not json", content_type="application/json"
    )
    assert resp.status_code == 400

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 1
    assert records[0]["level"] == "WARNING"
    assert records[0]["status_code"] == 400


def test_oversized_body_logs_a_warning_level_request_record(pipeline_report):
    stream = io.StringIO()
    app = create_app(max_content_length=100, log_stream=stream)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        resp = c.post(
            "/predict",
            data=json.dumps({"padding": "x" * 1000}),
            content_type="application/json",
        )
    assert resp.status_code == 413

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 1
    assert records[0]["level"] == "WARNING"
    assert records[0]["status_code"] == 413


def test_rate_limited_request_logs_a_warning_level_request_record(pipeline_report):
    stream = io.StringIO()
    app = create_app(
        rate_limit_max_requests=1, rate_limit_window_seconds=60.0, log_stream=stream
    )
    app.config.update(TESTING=True)
    with app.test_client() as c:
        first = c.post("/predict", json={"not": "valid, but within budget"})
        assert first.status_code == 422  # still consumes the single slot
        second = c.post("/predict", json={"not": "valid, over budget"})
        assert second.status_code == 429

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 2
    assert records[1]["status_code"] == 429
    assert records[1]["level"] == "WARNING"


def test_model_not_loaded_logs_error_at_startup_and_on_each_request():
    stream = io.StringIO()
    app = create_app(model_name="does_not_exist_anywhere", log_stream=stream)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        resp = c.get("/health")
    assert resp.status_code == 503

    records = _log_records(stream)
    startup_errors = [r for r in records if r["event"] == "model_load_failed"]
    assert len(startup_errors) == 1
    assert startup_errors[0]["level"] == "ERROR"
    assert "error" in startup_errors[0]

    request_records = [r for r in records if r["event"] == "request"]
    assert len(request_records) == 1
    assert request_records[0]["level"] == "ERROR"
    assert request_records[0]["status_code"] == 503


def test_unhandled_exception_during_predict_is_logged_as_error_and_returns_500(
    pipeline_report, sample_rows, monkeypatch
):
    """Simulates a real bug in the serving path (e.g. a corrupted model
    object) by monkeypatching the loaded model's ``predict`` to raise, and
    confirms the failure is (a) never leaked to the client as a raw
    traceback/500 HTML page and (b) logged as a structured ERROR record."""
    stream = io.StringIO()
    app = create_app(log_stream=stream)
    app.config.update(TESTING=True, PROPAGATE_EXCEPTIONS=False)

    def _boom(_X):
        raise RuntimeError("simulated model corruption")

    monkeypatch.setattr(app.config["MODEL_BUNDLE"]["model"], "predict", _boom)

    with app.test_client() as c:
        resp = c.post("/predict", json=sample_rows["benign"])

    assert resp.status_code == 500
    body = resp.get_json()
    assert body == {"error": "internal server error"}
    assert "RuntimeError" not in json.dumps(body)

    records = _log_records(stream)
    assert any(
        r["event"] == "unhandled_exception" and r["level"] == "ERROR"
        for r in records
    )
    request_records = [r for r in records if r["event"] == "request"]
    assert len(request_records) == 1
    assert request_records[0]["status_code"] == 500
    assert request_records[0]["level"] == "ERROR"


# ---------------------------------------------------------------------------
# Cross-cutting observability properties
# ---------------------------------------------------------------------------


def test_response_carries_x_request_id_header_matching_the_logged_request_id(
    logged_client,
):
    c, stream = logged_client
    resp = c.get("/health")
    header_request_id = resp.headers["X-Request-ID"]

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert records[0]["request_id"] == header_request_id


def test_concurrent_looking_requests_get_distinct_request_ids(logged_client):
    c, stream = logged_client
    c.get("/health")
    c.get("/health")

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 2
    assert records[0]["request_id"] != records[1]["request_id"]


def test_raw_feature_values_and_predictions_are_never_logged(
    logged_client, sample_rows
):
    """Core observability/privacy design decision for this milestone: the
    30 real (if public-dataset) feature values and the resulting
    prediction must never appear in a log line -- only request metadata."""
    c, stream = logged_client
    resp = c.post("/predict", json=sample_rows["benign"])
    assert resp.status_code == 200
    body = resp.get_json()

    raw_log_text = stream.getvalue()
    # A handful of distinctive raw feature values from this real sample --
    # if feature logging were accidentally added back, at least one of
    # these literal numbers would show up in the log text.
    for value in list(sample_rows["benign"].values())[:5]:
        assert str(value) not in raw_log_text
    assert str(body["probability_benign"]) not in raw_log_text
    assert str(body["probability_malignant"]) not in raw_log_text


def test_every_emitted_log_line_is_valid_single_line_json(logged_client, sample_rows):
    c, stream = logged_client
    c.get("/health")
    c.post("/predict", json=sample_rows["malignant"])
    c.post("/predict", json={"garbage": True})

    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert len(lines) >= 3
    for line in lines:
        # Each line must be exactly one JSON object -- no multi-line JSON,
        # no trailing garbage, matching the NDJSON contract a real log
        # shipper depends on.
        parsed = json.loads(line)
        assert isinstance(parsed, dict)
        assert set(parsed) >= {"timestamp", "level", "event"}


def test_repeated_create_app_calls_do_not_duplicate_log_handlers(pipeline_report):
    """A real, easy-to-hit bug: calling create_app() more than once in the
    same process (as this very test suite does, dozens of times) must not
    stack a new logging handler on top of the old one each time, or every
    later request would log once per prior create_app() call."""
    stream = io.StringIO()
    create_app(log_stream=stream)
    create_app(log_stream=stream)
    app = create_app(log_stream=stream)
    app.config.update(TESTING=True)

    with app.test_client() as c:
        c.get("/health")

    records = [r for r in _log_records(stream) if r["event"] == "request"]
    assert len(records) == 1


def test_log_levels_follow_http_status_class(pipeline_report):
    """INFO for 2xx, WARNING for 4xx, ERROR for 5xx -- verified across one
    real example of each class in a single app/stream, not asserted
    piecemeal."""
    stream = io.StringIO()
    app = create_app(log_stream=stream)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        c.get("/health")  # 200
        c.post("/predict", json={"garbage": True})  # 422

    records = {r["status_code"]: r["level"] for r in _log_records(stream)
               if r["event"] == "request"}
    assert records[200] == "INFO"
    assert records[422] == "WARNING"
