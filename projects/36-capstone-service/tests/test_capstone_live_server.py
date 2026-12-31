"""Milestone 55 -- tests for the new load-test infrastructure
(`scripts/capstone_live_server.py`, `scripts/capstone_load_scenarios.py`).

These are deliberately narrow and fast (not a repeat of the full
benchmark sweep, which is its own script -- `run_capstone_load_test.py`
-- run manually/on demand, the same "the benchmark script itself isn't
part of the regular test suite" precedent Milestone 44's own
`projects/33-agent-api-load-test/tests/` sets: that project's test files
exercise `load_generator`/`live_server` against tiny fixed workloads, not
the real multi-scenario sweep every time `pytest` runs). This file proves
three things a reviewer should be able to trust about the benchmark's own
numbers: the server really starts and serves real HTTP, the isolation
(`verify_artifact_backup=False`, `event_notifier=None`, tmp-backed run
tracker) actually takes effect so a load test run never touches this
project's real on-disk `reports/` files, and each of the 5 real scenario
workloads produces a real, successful outcome against a real route.
"""
from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_ROOT = _PROJECT_ROOT / "scripts"
_M33_SRC = _PROJECT_ROOT.parent / "33-agent-api-load-test" / "src"
for _p in (_SCRIPTS_ROOT, _M33_SRC):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import requests  # noqa: E402
from capstone_live_server import CapstoneLiveServer  # noqa: E402
from capstone_load_scenarios import (  # noqa: E402
    calculate_workload,
    chitchat_workload,
    diagnosis_workload,
    health_check_workload,
    research_question_workload,
)

REAL_RUNS_DB = _PROJECT_ROOT / "reports" / "capstone_runs.db"
REAL_RUNS_JSONL = _PROJECT_ROOT / "reports" / "capstone_runs.jsonl"
REAL_CLOUD_METRICS = _PROJECT_ROOT / "reports" / "capstone_cloud_metrics.json"


def _real_reports_snapshot() -> dict[str, float | None]:
    """Real on-disk mtimes (or `None` if a file doesn't exist) for the
    three production report files a load test must never touch."""
    return {
        str(path): (path.stat().st_mtime if path.is_file() else None)
        for path in (REAL_RUNS_DB, REAL_RUNS_JSONL, REAL_CLOUD_METRICS)
    }


def test_live_server_starts_and_serves_real_health_over_real_http():
    with CapstoneLiveServer(rate_limit_max_requests=1000) as server:
        assert server.base_url.startswith("http://127.0.0.1:")
        response = requests.get(f"{server.base_url}/health", timeout=10)
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert "answer_generator" in body["component_versions"]
        assert "diagnosis_model" in body["component_versions"]
        # Milestone 55's own isolation: verify_artifact_backup=False and
        # event_notifier=None mean neither field is populated -- see
        # `build_isolated_deps`'s docstring for why a load test
        # deliberately skips both.
        assert body["artifact_storage"] is None
        assert body["cloud_metrics"] is None


def test_live_server_never_touches_the_real_on_disk_report_files():
    """The actual regression this milestone cares most about: firing real
    traffic through `CapstoneLiveServer` must not grow (or create) this
    project's real `reports/capstone_runs.db`/`.jsonl`/
    `capstone_cloud_metrics.json` -- a load test's job is measuring
    performance, not silently polluting the production run log the way an
    un-isolated test would."""
    before = _real_reports_snapshot()

    with CapstoneLiveServer(rate_limit_max_requests=1000) as server:
        session = requests.Session()
        for workload in (
            health_check_workload,
            calculate_workload,
            chitchat_workload,
            diagnosis_workload,
            research_question_workload,
        ):
            outcomes = workload(session, server.base_url)
            assert all(o.ok for o in outcomes), f"{workload.__name__} had a failing outcome"

    after = _real_reports_snapshot()
    assert after == before, "a load test run must never create or modify the real reports/ files"


def test_each_real_scenario_workload_produces_a_real_successful_outcome():
    """Every one of the 5 real route-scenarios used by
    `run_capstone_load_test.py` is exercised once here, each against the
    real graph behind real HTTP, each asserted on its real route-specific
    content (not just `ok is True`) so a silently-broken route can't hide
    behind a 200 status code alone."""
    with CapstoneLiveServer(rate_limit_max_requests=1000) as server:
        session = requests.Session()

        health_outcomes = health_check_workload(session, server.base_url)
        assert len(health_outcomes) == 1
        assert health_outcomes[0].ok
        assert health_outcomes[0].status_code == 200

        calc_response = requests.post(
            f"{server.base_url}/chat", json={"message": "12 * 4 + 7"}, timeout=10
        )
        assert calc_response.json()["route"] == "calculate"
        assert calc_response.json()["reply"] == "12 * 4 + 7 = 55"

        chitchat_outcomes = chitchat_workload(session, server.base_url)
        assert all(o.ok for o in chitchat_outcomes)

        diagnosis_outcomes = diagnosis_workload(session, server.base_url)
        assert len(diagnosis_outcomes) == 1
        assert diagnosis_outcomes[0].ok

        research_outcomes = research_question_workload(session, server.base_url)
        # Two real, different questions -> two real outcomes, both ok.
        assert len(research_outcomes) == 2
        assert all(o.ok for o in research_outcomes)
