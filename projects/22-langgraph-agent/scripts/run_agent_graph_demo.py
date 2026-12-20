#!/usr/bin/env python3
"""Milestone 33: real, runnable demonstration of the LangGraph-shaped
`agent_graph` -- the same fixed conversation Milestone 32's
`run_multi_tool_demo.py` used (so the two reports can be diffed directly),
plus one extra scripted scenario that drives the graph's error/retry path
with a real injected transient failure and a real give-up-after-exhausting-
retries case.

Run from this project's root:
    python3 scripts/run_agent_graph_demo.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agent_graph import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    build_agent_graph,
    build_default_agent_graph,
    run,
)
from calculator_tool import CalculatorTool  # noqa: E402
from graph_access import (  # noqa: E402
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    derive_topic_keywords,
)

REPORT_PATH = Path(__file__).resolve().parents[1] / "reports" / "agent_graph_demo_report.json"

# Same conversation (minus a couple of pure-small-talk repeats) as
# Milestone 32's run_multi_tool_demo.py, for an apples-to-apples routing
# comparison.
CONVERSATION: list[tuple[str, str | None]] = [
    ("hi there!", None),
    ("What is retrieval-augmented generation?", "query_knowledge_base"),
    ("What is 12 * 4?", "calculate"),
    ("Explain overfitting to me", "query_knowledge_base"),
    ("Compute (3 + 4) * 2", "calculate"),
    ("What's the weather like in Tokyo today?", None),
    ("What is 5 / 0?", "calculate"),  # real tool-level failure, not transient -- no retry
    ("Using 20 results, what is chunking?", "query_knowledge_base"),  # real validation failure
    ("overfitting is a thing, what is 9 ** 9999?", "calculate"),  # math-vs-topic priority rule
]


class FlakyCalculatorTool:
    """Demo-only stand-in: raises a real exception (simulating a timeout)
    for its first `fail_times` calls, then delegates to a real
    `CalculatorTool`. Lets this script show the retry loop and the
    give-up path actually firing, not just described."""

    spec = CalculatorTool.spec

    def __init__(self, fail_times: int) -> None:
        self._fail_times = fail_times
        self._calculator = CalculatorTool()
        self.calls = 0

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self._fail_times:
            raise TimeoutError(f"simulated transient timeout (call {self.calls})")
        return self._calculator.call(arguments)


class AlwaysFailingTool:
    """Demo-only stand-in for the retries-exhausted give_up path: every
    call raises, as if a dependency were permanently down."""

    spec = CalculatorTool.spec

    def __init__(self) -> None:
        self.calls = 0

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        raise ConnectionError(f"simulated permanent dependency outage (call {self.calls})")


def main() -> None:
    tools = {"calculate": CalculatorTool(), "query_knowledge_base": RagQueryTool()}
    graph = build_default_agent_graph(tools)

    turns = []
    mismatches = []
    for message, expected_tool in CONVERSATION:
        result = run(graph, message)
        turns.append(
            {
                "user_message": message,
                "tool_name": result.get("tool_name"),
                "attempts": result.get("attempts"),
                "trace": result["__trace__"],
                "final_reply": result["final_reply"],
            }
        )
        status = "OK" if result.get("tool_name") == expected_tool else "MISMATCH"
        if status == "MISMATCH":
            mismatches.append((message, expected_tool, result.get("tool_name")))
        print(f"[{status}] {message!r:50s} -> tool={result.get('tool_name')!r:25s} trace={result['__trace__']}")
        print(f"         reply: {result['final_reply'][:90]}")

    if mismatches:
        raise RuntimeError(f"unexpected tool routing for: {mismatches}")

    # --- Error/retry path demo, with real injected failures ---------------
    print()
    print("--- error/retry path demo (real injected failures) ---")

    def planner_for(tools_dict):
        tool_specs = {name: tool.spec for name, tool in tools_dict.items()}
        tool_specs.setdefault(MultiToolPlanner.RAG_TOOL_NAME, RagQueryTool.spec)
        return MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())

    retry_scenarios = []

    # Scenario A: fails twice (transient), third attempt (real tool) succeeds.
    flaky = FlakyCalculatorTool(fail_times=2)
    flaky_tools = {"calculate": flaky}
    flaky_graph = build_agent_graph(flaky_tools, planner_for(flaky_tools), max_retries=3)
    flaky_result = run(flaky_graph, "What is 12 * 4?", max_retries=3)
    print(
        f"[retry-then-succeed] calls={flaky.calls} attempts={flaky_result['attempts']} "
        f"trace={flaky_result['__trace__']} reply={flaky_result['final_reply']!r}"
    )
    retry_scenarios.append(
        {
            "scenario": "retry_then_succeed",
            "real_tool_calls": flaky.calls,
            "attempts": flaky_result["attempts"],
            "trace": flaky_result["__trace__"],
            "retries_exhausted": flaky_result["retries_exhausted"],
            "final_reply": flaky_result["final_reply"],
        }
    )
    if flaky_result["final_reply"] != "12 * 4 = 48" or flaky_result["retries_exhausted"] is not False:
        raise RuntimeError(f"retry-then-succeed scenario behaved unexpectedly: {flaky_result}")

    # Scenario B: always fails transiently -> retries exhausted -> give_up.
    always_fails = AlwaysFailingTool()
    fail_tools = {"calculate": always_fails}
    fail_graph = build_agent_graph(fail_tools, planner_for(fail_tools), max_retries=2)
    fail_result = run(fail_graph, "What is 12 * 4?", max_retries=2)
    print(
        f"[retries-exhausted]  calls={always_fails.calls} attempts={fail_result['attempts']} "
        f"trace={fail_result['__trace__']} reply={fail_result['final_reply']!r}"
    )
    retry_scenarios.append(
        {
            "scenario": "retries_exhausted_give_up",
            "real_tool_calls": always_fails.calls,
            "attempts": fail_result["attempts"],
            "trace": fail_result["__trace__"],
            "retries_exhausted": fail_result["retries_exhausted"],
            "final_reply": fail_result["final_reply"],
        }
    )
    if fail_result["retries_exhausted"] is not True or "gave up after 2 attempt(s)" not in fail_result["final_reply"]:
        raise RuntimeError(f"retries-exhausted scenario behaved unexpectedly: {fail_result}")

    tool_call_count = sum(1 for t in turns if t["tool_name"])
    report = {
        "conversation_length": len(CONVERSATION),
        "tool_calls_total": tool_call_count,
        "direct_replies": len(CONVERSATION) - tool_call_count,
        "max_retries_default": DEFAULT_MAX_RETRIES,
        "turns": turns,
        "retry_path_scenarios": retry_scenarios,
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2))

    print()
    print(f"Tool calls: {tool_call_count}/{len(CONVERSATION)}, direct replies: "
          f"{len(CONVERSATION) - tool_call_count}")
    print(f"Full report written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
