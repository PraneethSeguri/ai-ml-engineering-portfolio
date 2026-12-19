#!/usr/bin/env python3
"""Milestone 32: real, runnable demonstration of `MultiToolAgent` choosing
between two genuinely different tools (`calculate`, `query_knowledge_base`)
across a fixed conversation -- the same "fixed conversation, assert expected
routing, raise loudly on drift" discipline as Milestone 31's
`run_agent_demo.py`.

Run from this project's root:
    python3 scripts/run_multi_tool_demo.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from calculator_tool import CalculatorTool  # noqa: E402
from multi_tool_agent import build_default_agent  # noqa: E402
from tool_access import RagQueryTool  # noqa: E402

REPORT_PATH = Path(__file__).resolve().parents[1] / "reports" / "multi_tool_agent_demo_report.json"

# (message, expected_tool_or_None) -- covers both tools' happy paths, both
# tools' failure paths, the off-topic decline, small talk, and the
# math-vs-topic-keyword priority rule.
CONVERSATION: list[tuple[str, str | None]] = [
    ("hi there!", None),
    ("What is retrieval-augmented generation?", "query_knowledge_base"),
    ("What is 12 * 4?", "calculate"),
    ("Explain overfitting to me", "query_knowledge_base"),
    ("Compute (3 + 4) * 2", "calculate"),
    ("What is embeddings, using 2 sources?", "query_knowledge_base"),
    ("What's the weather like in Tokyo today?", None),
    ("thanks, that's helpful", None),
    ("What is 5 / 0?", "calculate"),  # real tool-level failure, not a routing failure
    ("Using 20 results, what is chunking?", "query_knowledge_base"),  # real validation failure
    ("overfitting is a thing, what is 9 ** 9999?", "calculate"),  # math-vs-topic priority rule
]


def main() -> None:
    tools = {"calculate": CalculatorTool(), "query_knowledge_base": RagQueryTool()}
    agent = build_default_agent(tools)

    turns = []
    mismatches = []
    for message, expected_tool in CONVERSATION:
        turn = agent.handle(message)
        turns.append(turn.to_dict())
        status = "OK" if turn.tool_name == expected_tool else "MISMATCH"
        if status == "MISMATCH":
            mismatches.append((message, expected_tool, turn.tool_name))
        outcome = "direct reply" if turn.tool_name is None else (
            "succeeded" if turn.tool_result.ok else f"failed ({turn.tool_result.error})"
        )
        print(f"[{status}] {message!r:55s} -> tool={turn.tool_name!r:25s} {outcome}")
        print(f"         reply: {turn.final_reply[:90]}")

    if mismatches:
        raise RuntimeError(f"unexpected tool routing for: {mismatches}")

    tool_call_count = sum(1 for t in turns if t["plan"].get("name"))
    calculator_calls = sum(1 for t in turns if t["plan"].get("name") == "calculate")
    rag_calls = sum(1 for t in turns if t["plan"].get("name") == "query_knowledge_base")
    successful_calls = sum(
        1 for t in turns if t["tool_result"] is not None and t["tool_result"]["ok"]
    )
    failed_calls = sum(
        1 for t in turns if t["tool_result"] is not None and not t["tool_result"]["ok"]
    )

    report = {
        "conversation_length": len(CONVERSATION),
        "tool_calls_total": tool_call_count,
        "calculator_calls": calculator_calls,
        "rag_calls": rag_calls,
        "direct_replies": len(CONVERSATION) - tool_call_count,
        "successful_tool_calls": successful_calls,
        "failed_tool_calls": failed_calls,
        "turns": turns,
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2))

    print()
    print(f"Tool calls: {tool_call_count}/{len(CONVERSATION)} "
          f"(calculator={calculator_calls}, rag={rag_calls}, "
          f"direct_replies={len(CONVERSATION) - tool_call_count})")
    print(f"Successful tool calls: {successful_calls}, failed (honest) tool calls: {failed_calls}")
    print(f"Full report written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
