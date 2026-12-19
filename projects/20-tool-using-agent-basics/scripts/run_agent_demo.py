#!/usr/bin/env python3
"""Milestone 31: real, runnable demonstration of `SingleToolAgent`.

Builds the real `RagQueryTool` (which in turn builds the real, unmodified
Milestone 25 Flask app, Milestone 19/21 RAG engines, and Milestone 16's
indexed corpus), sends a fixed, representative conversation through
`build_default_agent()`, and prints/writes exactly which messages did and
didn't trigger a real tool call plus the real tool output behind each one.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agent import build_default_agent  # noqa: E402
from tools import RagQueryTool  # noqa: E402

CONVERSATION = [
    "hi there!",
    "What is retrieval-augmented generation?",
    "Explain overfitting to me",
    "What is embeddings, using 2 sources?",
    "What's the weather like in Tokyo today?",
    "thanks, that's helpful",
    "Using 20 results, what is chunking?",  # deliberately out-of-range n_results
]


def main() -> int:
    tool = RagQueryTool()
    if not tool.health_check():
        raise RuntimeError(
            "RagQueryTool.health_check() returned False -- the real Milestone 25 "
            "app isn't ready; refusing to run the demo against a broken tool."
        )

    agent = build_default_agent(tool)

    turns = []
    print("=" * 72)
    print("Milestone 31 -- Single-tool agent demo (real Milestone 25 RAG API tool)")
    print("=" * 72)
    started = time.perf_counter()
    for message in CONVERSATION:
        turn = agent.handle(message)
        turns.append(turn)
        print(f"\nUser: {message}")
        print(f"  called_a_tool={turn.called_a_tool}")
        if turn.called_a_tool:
            print(f"  function_call={turn.plan.to_dict()}")  # type: ignore[union-attr]
            print(f"  tool_result.ok={turn.tool_result.ok}")  # type: ignore[union-attr]
        print(f"Agent: {turn.final_reply}")
    elapsed = time.perf_counter() - started

    tool_calls = sum(1 for t in turns if t.called_a_tool)
    successful_tool_calls = sum(1 for t in turns if t.tool_result and t.tool_result.ok)
    failed_tool_calls = sum(
        1 for t in turns if t.tool_result and not t.tool_result.ok
    )

    print("\n" + "=" * 72)
    print("SUMMARY")
    print("=" * 72)
    print(f"total messages:          {len(turns)}")
    print(f"tool calls planned:      {tool_calls}")
    print(f"tool calls succeeded:    {successful_tool_calls}")
    print(f"tool calls failed:       {failed_tool_calls} (expected: 1 -- the out-of-range n_results case)")
    print(f"direct replies:          {len(turns) - tool_calls}")
    print(f"wall-clock time:         {elapsed:.4f}s for {len(turns)} turns")

    report = {
        "turns": [t.to_dict() for t in turns],
        "summary": {
            "total_messages": len(turns),
            "tool_calls_planned": tool_calls,
            "tool_calls_succeeded": successful_tool_calls,
            "tool_calls_failed": failed_tool_calls,
            "direct_replies": len(turns) - tool_calls,
            "wall_clock_seconds": elapsed,
        },
    }
    reports_dir = Path(__file__).resolve().parents[1] / "reports"
    reports_dir.mkdir(exist_ok=True)
    report_path = reports_dir / "agent_demo_report.json"
    report_path.write_text(json.dumps(report, indent=2))
    print(f"\nFull report written to {report_path}")

    if failed_tool_calls != 1:
        raise RuntimeError(
            f"Expected exactly 1 deliberately-failing tool call (out-of-range "
            f"n_results), got {failed_tool_calls} -- demo assumptions no longer "
            "hold, investigate before trusting this report."
        )
    if tool_calls < 4:
        raise RuntimeError(
            f"Expected at least 4 real tool calls in this fixed conversation, "
            f"got {tool_calls} -- routing logic may have regressed."
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
