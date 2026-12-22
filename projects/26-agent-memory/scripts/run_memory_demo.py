"""Milestone 37 demo: runs a real multi-turn conversation through
`ConversationalAgent`, showing numeric context carry-over, knowledge-base
topic carry-over, a missing-context case, and an explicit `reset()`
mid-conversation -- then writes the full, real transcript to
`reports/memory_demo_report.json`.

Run from this project's root: ``python3 scripts/run_memory_demo.py``
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from conversational_agent import ConversationalAgent  # noqa: E402

TURNS: list[str] = [
    # 1-4: numeric context carried across turns, including one unrelated
    # RAG turn in the middle that must not erase it.
    "5 + 3",
    "multiply that by 2",
    "What is overfitting?",
    "add 4 to that",
    # 5-6: topic context carried across a turn.
    "What is RAG?",
    "tell me more about that",
    # 7: a reference with nothing to resolve against yet in a *new* memory
    # slot (topic, even though numeric context already exists) --
    # demonstrated after an explicit reset below instead, to show reset
    # really does clear everything, not just one field.
]

RESET_TURNS: list[str] = [
    "multiply that by 2",  # no prior numeric result after reset -> explained, not a crash
    "10 - 2",
    "multiply that by 3",
]


def main() -> None:
    agent = ConversationalAgent()
    transcript: list[dict] = []

    for message in TURNS:
        turn = agent.send(message)
        transcript.append(turn.to_dict())

    reset_marker = {"event": "reset", "memory_before_reset": {
        "last_numeric_result": agent.memory.last_numeric_result,
        "last_topic_question": agent.memory.last_topic_question,
    }}
    agent.reset()
    reset_marker["memory_after_reset"] = {
        "last_numeric_result": agent.memory.last_numeric_result,
        "last_topic_question": agent.memory.last_topic_question,
    }
    transcript.append(reset_marker)

    for message in RESET_TURNS:
        turn = agent.send(message)
        transcript.append(turn.to_dict())

    report_path = Path(__file__).resolve().parents[1] / "reports" / "memory_demo_report.json"
    report_path.parent.mkdir(exist_ok=True)
    report_path.write_text(json.dumps(transcript, indent=2) + "\n")

    print(f"Wrote {len(transcript)} transcript entries to {report_path}")
    for entry in transcript:
        if "event" in entry:
            print(f"  [reset] before={entry['memory_before_reset']} after={entry['memory_after_reset']}")
        else:
            print(
                f"  user: {entry['user_message']!r} -> resolved: {entry['resolved_message']!r} "
                f"-> reply: {entry['final_reply']!r}"
            )


if __name__ == "__main__":
    main()
