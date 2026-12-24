#!/usr/bin/env python3
"""Milestone 41 demo: drives a real `AgentEventPipeline` (real agent, real
SQS-style queue, real Lambda-style function, real analytics store) through
several real turns -- including one that exercises "that"-reference
resolution and one that forces a retry/dead-letter path -- and writes a
structured report to `reports/agent_event_pipeline_demo_report.json`, the
same "run the real thing and record real output" discipline every demo
script in this repo follows (see Milestone 40's
`run_agent_api_demo.py`).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from agent_event_access import CalculatorTool, MultiToolPlanner, RagQueryTool  # noqa: E402
from agent_event_pipeline import build_default_agent_event_pipeline  # noqa: E402
from event_source_mapping import EventSourceMapping  # noqa: E402
from lambda_emulator import LambdaRuntime  # noqa: E402


def _poison_handler(event, context):
    raise ValueError("simulated permanent failure for the demo's DLQ walkthrough")


def main() -> None:
    report: dict = {"generated_at": time.time(), "sections": []}

    # --- Section 1: a real multi-turn conversation driven end to end ----
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }
    pipeline = build_default_agent_event_pipeline(tools, max_retries=2)

    turns = [
        "what is 12 * 7?",
        "multiply that by 2",
        "search the docs for onboarding steps",
    ]
    turn_results = []
    for message in turns:
        result = pipeline.handle_turn(message)
        turn_results.append(
            {
                "message": message,
                "reply": result.traced_turn.turn.final_reply,
                "tool_name": result.traced_turn.turn.tool_name,
                "was_reference_resolved": result.traced_turn.turn.was_reference_resolved,
                "published_message_id": result.published_message_id,
                "poll_result": {
                    "succeeded": result.poll_result.succeeded_message_ids,
                    "failed": result.poll_result.failed_message_ids,
                },
            }
        )
    report["sections"].append(
        {
            "name": "real_multi_turn_conversation_through_full_pipeline",
            "turns": turn_results,
            "final_analytics": pipeline.analytics_store.to_dict(),
        }
    )

    # --- Section 2: force a real retry + dead-letter walkthrough --------
    # Mirrors exactly how `AgentEventPipeline.__init__` wires a queue to
    # its DLQ: the DLQ must exist before the queue that redrives into it.
    dlq = pipeline.backend.create_queue("demo-poison-dlq")
    poison_queue = pipeline.backend.create_queue(
        "demo-poison-queue",
        visibility_timeout=0.0,
        max_receive_count=2,
        dead_letter_queue_name="demo-poison-dlq",
    )
    poison_runtime = LambdaRuntime()
    poison_fn = poison_runtime.register("demo-poison-fn", _poison_handler)
    poison_mapping = EventSourceMapping(poison_queue, poison_fn)

    poison_queue.send_message(body="this message will always fail")
    pass_results = []
    for i in range(3):
        pass_result = poison_mapping.poll_once(now=float(i))
        pass_results.append(
            {
                "pass": i + 1,
                "invoked": pass_result.invoked_message_ids,
                "failed": pass_result.failed_message_ids,
                "redriven_to_dlq": pass_result.redriven_to_dlq_message_ids,
            }
        )
    dlq_messages = dlq.receive_messages(max_number_of_messages=1, now=2.0)
    report["sections"].append(
        {
            "name": "retry_then_dead_letter_walkthrough",
            "passes": pass_results,
            "handler_invocation_count": poison_fn.invocation_count,
            "handler_error_count": poison_fn.error_count,
            "dlq_message_count": len(dlq_messages),
            "dlq_message_body": dlq_messages[0].body if dlq_messages else None,
        }
    )

    out_path = PROJECT_ROOT / "reports" / "agent_event_pipeline_demo_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Wrote {out_path}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
