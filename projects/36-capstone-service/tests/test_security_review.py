"""Milestone 56 -- "Capstone security review pass: checklist of what was/
wasn't hardened, documented honestly (this is a learning portfolio, not a
claim of production-readiness)."

Every earlier security-flavored milestone (32/43's prompt-injection
defense, Project 01's Milestone 12 rate limiter, Milestone 14's PII-free
logging) was tested *in isolation*, in its own project, for its own
narrow claim. This file is new: it re-verifies the handful of those
claims that actually matter at the *capstone's* integration surface (the
real Flask app `capstone_service.app.create_app()` serves), plus checks
a few things nothing before this milestone ever tested at all -- whether
a crash leaks a stack trace over HTTP, whether the one hand-built SQL
string-interpolation site (`CapstoneRunTracker.get_runs(limit=...)`) is
actually safe against an adversarial `limit`, and whether the raw user
message (which could contain PII in a non-benchmark deployment, or the
prompt-injection payload itself) ever reaches a log line or an on-disk
run record. None of these are "new defenses" -- they are **real, run,
pass/fail checks confirming (or refuting) a claim the README's security
checklist makes**, which is the whole point of a review pass: findings
backed by a test, not an assertion.

See `projects/36-capstone-service/README.md`'s "Milestone 56: security
review" section for the full checklist (hardened / not hardened / out of
scope, each with a reason) that these tests back up.
"""
from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SRC_ROOT = _PROJECT_ROOT / "src"
for _p in (_PROJECT_ROOT, _SRC_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pytest  # noqa: E402
from capstone_graph import CapstoneGraphDeps  # noqa: E402
from capstone_run_tracker import CapstoneRunTracker  # noqa: E402
from capstone_service.app import create_app  # noqa: E402
from tracer import Tracer  # noqa: E402


@pytest.fixture
def deps(tmp_path: Path) -> CapstoneGraphDeps:
    graph_deps = CapstoneGraphDeps(
        tracer=Tracer(),
        run_tracker=CapstoneRunTracker(
            db_path=tmp_path / "capstone_runs.db",
            jsonl_path=tmp_path / "capstone_runs.jsonl",
        ),
    )
    yield graph_deps
    graph_deps.rag_tool.close()


@pytest.fixture
def client(deps: CapstoneGraphDeps):
    app = create_app(deps=deps, rate_limit_max_requests=1000, rate_limit_window_seconds=60.0)
    return app.test_client()


# ---------------------------------------------------------------------------
# Finding: no raw user message, in any form, ever lands in a log line or an
# on-disk run record -- confirmed, not assumed, by driving a real request
# containing an unmistakable marker string through the real app and
# scanning every captured log line and every persisted run row for it.
# ---------------------------------------------------------------------------


def test_raw_message_never_appears_in_logs(deps: CapstoneGraphDeps):
    import io

    log_stream = io.StringIO()
    app = create_app(
        deps=deps,
        rate_limit_max_requests=1000,
        rate_limit_window_seconds=60.0,
        log_stream=log_stream,
    )
    client = app.test_client()

    marker = "UNMISTAKABLE-PII-MARKER-93f7a2"
    response = client.post("/chat", json={"message": f"what is the capital of France {marker}"})
    assert response.status_code == 200

    emitted = log_stream.getvalue()
    assert marker not in emitted, (
        "the raw chat message leaked into a structured log line -- in a "
        "non-benchmark deployment this would be logging user-submitted "
        "(potentially PII-bearing) content, the exact anti-pattern "
        "Milestone 14's logging design deliberately avoids"
    )


def test_raw_message_never_appears_in_persisted_run_record(client, deps: CapstoneGraphDeps):
    marker = "UNMISTAKABLE-PII-MARKER-93f7a2"
    response = client.post("/chat", json={"message": f"what is the capital of France {marker}"})
    assert response.status_code == 200

    [run] = deps.run_tracker.get_runs()
    record_text = str(run.to_dict())
    assert marker not in record_text, (
        "the raw chat message leaked into the persisted run record -- "
        "CapstoneRunTracker is meant to log metadata about a turn "
        "(route/blocked/latency/risk level), never the message content "
        "itself"
    )

    jsonl_text = (Path(deps.run_tracker.jsonl_path)).read_text(encoding="utf-8")
    assert marker not in jsonl_text


# ---------------------------------------------------------------------------
# Finding: a genuine unhandled exception in the HTTP layer returns a flat
# "internal server error" message, never a Python traceback or file path --
# confirmed by forcing the compiled graph itself to raise, not by trusting
# the error handler's docstring claim.
# ---------------------------------------------------------------------------


def test_unhandled_exception_does_not_leak_a_traceback_over_http(deps: CapstoneGraphDeps, monkeypatch):
    app = create_app(deps=deps, rate_limit_max_requests=1000, rate_limit_window_seconds=60.0)
    client = app.test_client()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("synthetic failure for test_security_review -- should never reach the client")

    monkeypatch.setattr(
        sys.modules["capstone_service.app"], "run_capstone_turn", _boom
    )

    response = client.post("/chat", json={"message": "12 * 4"})

    assert response.status_code == 500
    body = response.get_json()
    assert body == {"error": "internal server error"}
    raw_text = response.get_data(as_text=True)
    assert "Traceback" not in raw_text
    assert "RuntimeError" not in raw_text
    assert "synthetic failure" not in raw_text
    assert ".py" not in raw_text, "a leaked file path would indicate a stack trace in the response body"


# ---------------------------------------------------------------------------
# Finding: CapstoneRunTracker.get_runs(limit=...) builds its SQL string with
# an f-string (`query += f" LIMIT {int(limit)}"`), the one hand-assembled
# SQL fragment in this project that is not a plain `?` placeholder. It is
# safe *because* of the `int(limit)` cast immediately before interpolation
# (a non-integer input raises inside Python, never reaches SQLite as a
# string) -- confirmed here by driving genuinely adversarial inputs through
# the real public method rather than taking the cast's safety on faith.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "adversarial_limit",
    [
        "1; DROP TABLE runs; --",
        "1 OR 1=1",
        "'; DELETE FROM runs WHERE '1'='1",
    ],
)
def test_get_runs_limit_rejects_sql_injection_payloads(tmp_path, adversarial_limit):
    tracker = CapstoneRunTracker(db_path=tmp_path / "runs.db", jsonl_path=tmp_path / "runs.jsonl")
    tracker.log_run({"route": "chitchat", "blocked": False, "tool_ok": True})

    with pytest.raises(ValueError):
        tracker.get_runs(limit=adversarial_limit)  # type: ignore[arg-type]

    # The table must still exist and still hold the one row logged above --
    # a real `DROP TABLE`/`DELETE` would have executed before `int()` ever
    # got a chance to reject it, if the cast weren't actually guarding the
    # interpolation.
    assert tracker.count_runs() == 1


def test_get_runs_limit_accepts_a_real_integer(tmp_path):
    tracker = CapstoneRunTracker(db_path=tmp_path / "runs.db", jsonl_path=tmp_path / "runs.jsonl")
    for _ in range(3):
        tracker.log_run({"route": "chitchat", "blocked": False, "tool_ok": True})

    assert len(tracker.get_runs(limit=2)) == 2


# ---------------------------------------------------------------------------
# Finding: there is no authentication/authorization anywhere in this
# project's HTTP layer -- `/chat` and `/health` are open to any caller who
# can reach the port. This is documented as an honest, *not*-hardened gap
# (see README), confirmed here rather than merely asserted: an entirely
# bare request with no credentials of any kind succeeds.
# ---------------------------------------------------------------------------


def test_chat_endpoint_requires_no_credentials_at_all(client):
    response = client.post("/chat", json={"message": "12 * 4"})
    assert response.status_code == 200
    # No WWW-Authenticate challenge, no 401/403 anywhere in this path --
    # confirming the absence of auth, not merely its absence from the code.
    assert response.status_code not in (401, 403)


# ---------------------------------------------------------------------------
# Finding: no CORS headers are ever added (Flask emits none by default and
# this project never installs flask-cors), so a browser enforces the
# same-origin policy against this API on this project's own behalf -- a
# real, if incidental, hardening property worth confirming rather than
# assuming, since a single stray `flask_cors.CORS(app)` call would silently
# remove it.
# ---------------------------------------------------------------------------


def test_no_cors_headers_are_ever_added(client):
    response = client.post(
        "/chat",
        json={"message": "12 * 4"},
        headers={"Origin": "https://evil.example.com"},
    )
    assert response.status_code == 200
    assert "Access-Control-Allow-Origin" not in response.headers
    assert "Access-Control-Allow-Credentials" not in response.headers


# ---------------------------------------------------------------------------
# Finding: the rate limiter keys on `request.remote_addr` with no reverse-
# proxy trust configuration (no `ProxyFix`, no `X-Forwarded-For` handling
# anywhere in this project or the Project 01 middleware it reuses) -- so a
# client that can set its own `X-Forwarded-For` header gets no benefit from
# it (confirming the limiter is *not* trivially bypassable that way) but
# also means a real deployment behind a reverse proxy would need `ProxyFix`
# (or equivalent) wired in before `remote_addr` reflects the real client,
# or every caller behind the proxy shares one rate-limit bucket (the proxy's
# own address) -- a real, documented gap, not a silent one.
# ---------------------------------------------------------------------------


def test_spoofed_x_forwarded_for_header_does_not_change_the_rate_limit_bucket(deps: CapstoneGraphDeps):
    app = create_app(deps=deps, rate_limit_max_requests=2, rate_limit_window_seconds=60.0)
    client = app.test_client()

    # Two requests claiming two different "forwarded" client IPs, from the
    # same test client (same real remote_addr as far as Werkzeug is
    # concerned) -- both count against the *same* bucket, because nothing
    # in this app reads X-Forwarded-For. A third request then trips the
    # real limit, proving the header had zero effect either way.
    r1 = client.post("/chat", json={"message": "1+1"}, headers={"X-Forwarded-For": "1.2.3.4"})
    r2 = client.post("/chat", json={"message": "2+2"}, headers={"X-Forwarded-For": "5.6.7.8"})
    r3 = client.post("/chat", json={"message": "3+3"}, headers={"X-Forwarded-For": "9.9.9.9"})

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429, (
        "expected the third request to be rate-limited from the same real "
        "remote_addr bucket regardless of the spoofed X-Forwarded-For "
        "header on each request"
    )


# ---------------------------------------------------------------------------
# Finding: an oversized request body is rejected at the WSGI layer
# (`MAX_CONTENT_LENGTH`) before this project's own validation ever runs --
# confirmed with a real oversized body, not just a config-value assertion.
# ---------------------------------------------------------------------------


def test_oversized_request_body_is_rejected_with_413(deps: CapstoneGraphDeps):
    app = create_app(deps=deps, max_content_length=1000)
    client = app.test_client()

    oversized_message = "x" * 2000
    response = client.post("/chat", json={"message": oversized_message})

    assert response.status_code == 413
    body = response.get_json()
    assert body["max_content_length_bytes"] == 1000
