#!/usr/bin/env python3
"""Milestone 42 demo: drives a real `AgentGcpEventPipeline` (real agent,
real Pub/Sub-style topic with two fan-out subscriptions, real Cloud
Function-style handlers, two real independent stores) through several real
turns, then separately forces a message to fail against a real
`max_delivery_attempts=2` subscription and walks it through real polling
passes to a genuine dead-letter topic -- the same "run the real thing and
record real output" discipline Milestone 41's own `run_demo.py` follows.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from agent_gcp_access import CalculatorTool, MultiToolPlanner, RagQueryTool  # noqa: E402
from agent_gcp_event_pipeline import build_default_agent_gcp_event_pipeline  # noqa: E402
from cloud_function_emulator import CloudFunctionRuntime  # noqa: E402
from pubsub_emulator import DeadLetterPolicy, PubSubBackend  # noqa: E402
from pubsub_event_trigger import PubSubEventTrigger  # noqa: E402


def _poison_handler(cloud_event: dict) -> None:
    raise ValueError("simulated permanent failure for the demo's dead-letter walkthrough")


def main() -> None:
    report: dict = {"generated_at": time.time(), "sections": []}

    # --- Section 1: a real multi-turn conversation, fanned out to two ----
    # --- independent consumers through one publish per turn --------------
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }
    pipeline = build_default_agent_gcp_event_pipeline(tools, max_retries=2)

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
                "analytics_pull_result": {
                    "acked": result.analytics_pull_result.acked_message_ids,
                    "nacked": result.analytics_pull_result.nacked_message_ids,
                },
                "audit_log_pull_result": {
                    "acked": result.audit_log_pull_result.acked_message_ids,
                    "nacked": result.audit_log_pull_result.nacked_message_ids,
                },
            }
        )
    report["sections"].append(
        {
            "name": "real_multi_turn_conversation_fanned_out_to_two_consumers",
            "turns": turn_results,
            "final_analytics": pipeline.analytics_store.to_dict(),
            "final_audit_log": pipeline.audit_log_store.to_dict(),
            "note": (
                "Every turn above was published to the Pub/Sub topic exactly "
                "once; both the analytics store and the audit log store "
                "independently reflect all turns, because one publish fans "
                "out to both subscriptions natively -- no second publish "
                "call was made."
            ),
        }
    )

    # --- Section 2: force a real retry + dead-letter walkthrough ---------
    # Mirrors how `AgentGcpEventPipeline.__init__` wires a topic's
    # subscriptions to a shared dead-letter topic: the DLQ topic must exist
    # before the subscription that dead-letters into it.
    backend = PubSubBackend()
    dlq_topic = backend.create_topic("demo-poison-dlq")
    dlq_check_sub = dlq_topic.create_subscription("demo-poison-dlq-check")
    poison_topic = backend.create_topic("demo-poison-topic")
    poison_sub = poison_topic.create_subscription(
        "demo-poison-sub",
        ack_deadline_seconds=1.0,
        dead_letter_policy=DeadLetterPolicy(dlq_topic, max_delivery_attempts=2),
    )
    poison_runtime = CloudFunctionRuntime()
    poison_fn = poison_runtime.deploy("demo-poison-fn", _poison_handler)
    poison_trigger = PubSubEventTrigger(poison_sub, poison_fn)

    poison_topic.publish(data=b"this message will always fail")
    pass_results = []
    for i in range(3):
        pass_result = poison_trigger.pull_once(now=float(i))
        pass_results.append(
            {
                "pass": i + 1,
                "invoked": pass_result.invoked_message_ids,
                "nacked": pass_result.nacked_message_ids,
                "dead_lettered": pass_result.dead_lettered_message_ids,
            }
        )
    dlq_messages = dlq_check_sub.pull(max_messages=1, now=10.0)
    report["sections"].append(
        {
            "name": "retry_then_dead_letter_walkthrough",
            "passes": pass_results,
            "handler_invocation_count": poison_fn.stats.invocation_count,
            "handler_error_count": poison_fn.stats.error_count,
            "dlq_message_count": len(dlq_messages),
            "dlq_message_data": dlq_messages[0][1].data.decode("utf-8") if dlq_messages else None,
        }
    )

    out_path = PROJECT_ROOT / "reports" / "agent_gcp_event_pipeline_demo_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Wrote {out_path}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
