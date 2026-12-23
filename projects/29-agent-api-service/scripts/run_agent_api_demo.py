#!/usr/bin/env python3
"""Milestone 40 demo: drives the real Flask app (via its own `test_client()`,
no mocked routing) through a real multi-session, multi-turn conversation and
writes a structured report to `reports/agent_api_demo_report.json`, the same
"run the real thing and record real output" discipline every demo script in
this repo follows (see Milestone 38's `run_observability_demo.py`).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from agent_api_app import create_app  # noqa: E402


def main() -> None:
    app = create_app()
    app.testing = True
    client = app.test_client()

    report: dict = {"generated_at": time.time(), "sessions": []}

    # Session 1: a multi-turn calculator conversation exercising reference
    # resolution across two real HTTP requests.
    session_id = client.post("/sessions").get_json()["session_id"]
    turns = []
    for message in ("what is 12 + 8", "multiply that by 3", "subtract 10 from that"):
        response = client.post(f"/sessions/{session_id}/messages", json={"message": message})
        turns.append({"request": message, "status": response.status_code, "response": response.get_json()})
    history = client.get(f"/sessions/{session_id}").get_json()
    report["sessions"].append({"session_id": session_id, "kind": "calculator_followups", "turns": turns, "final_history": history})

    # Session 2: a knowledge-base question, demonstrating the RAG tool
    # route and its trace.
    # NOTE: "What is overfitting?" is used here rather than, say, "What is a
    # vector database?" because the latter does not route to the
    # knowledge-base tool through the unmodified Milestone 31/32 router --
    # a pre-existing routing gap documented in Milestone 37's README and
    # left unfixed there (out of that milestone's scope). This project
    # reuses that router unchanged, so the same gap exists here; this demo
    # picks a question known to route correctly rather than papering over
    # it.
    session_id_2 = client.post("/sessions").get_json()["session_id"]
    rag_question = "What is overfitting?"
    rag_response = client.post(f"/sessions/{session_id_2}/messages", json={"message": rag_question})
    report["sessions"].append(
        {
            "session_id": session_id_2,
            "kind": "knowledge_base_question",
            "turns": [{"request": rag_question, "status": rag_response.status_code, "response": rag_response.get_json()}],
        }
    )

    # Session isolation check: a fresh session has no memory of session 1's
    # calculator result.
    session_id_3 = client.post("/sessions").get_json()["session_id"]
    isolation_response = client.post(
        f"/sessions/{session_id_3}/messages", json={"message": "multiply that by 2"}
    )
    report["isolation_check"] = {
        "status": isolation_response.status_code,
        "final_reply": isolation_response.get_json()["turn"]["final_reply"],
    }

    report["health"] = client.get("/health").get_json()

    report_path = PROJECT_ROOT / "reports" / "agent_api_demo_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Wrote {report_path}")
    print(f"Session 1 final reply: {turns[-1]['response']['turn']['final_reply']}")
    print(f"Session 2 tool used: {rag_response.get_json()['turn']['tool_name']}")
    print(f"Isolation check reply: {report['isolation_check']['final_reply']!r}")


if __name__ == "__main__":
    main()
