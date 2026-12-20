#!/usr/bin/env python3
"""Milestone 34: real, runnable demonstration of the agent-error-recovery
graph -- a real timeout, a real bad-output failure, and a real fallback,
each shown both "retry then succeed" and "retries exhausted."

Run from this project's root:
    python3 scripts/run_recovery_demo.py
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _PROJECT_ROOT.parent
for _p in (
    _PROJECT_ROOT / "src",
    _PORTFOLIO_ROOT / "22-langgraph-agent" / "src",
    _PORTFOLIO_ROOT / "21-multi-tool-agent" / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from calculator_tool import CalculatorTool  # noqa: E402  (Milestone 21)
from recovery_access import (  # noqa: E402
    MultiToolPlanner,
    RagQueryTool,
    ToolResult,
    derive_topic_keywords,
)
from recovery_graph import build_recovery_agent_graph, run  # noqa: E402

REPORT_PATH = Path(__file__).resolve().parents[1] / "reports" / "recovery_demo_report.json"

FALLBACK_MESSAGES = {
    "calculate": "The calculator is temporarily unavailable. Please try your calculation again shortly.",
    "query_knowledge_base": "The knowledge base search is temporarily unavailable. Please try again shortly.",
}


@dataclass
class SlowCalculatorTool:
    """Sleeps past the configured timeout for its first `slow_times`
    calls, then answers normally."""

    slow_times: int
    delay_seconds: float = 0.2
    calls: int = 0

    spec = CalculatorTool.spec

    def __post_init__(self) -> None:
        self._calculator = CalculatorTool()

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.slow_times:
            time.sleep(self.delay_seconds)
        return self._calculator.call(arguments)


@dataclass
class AlwaysSlowCalculatorTool:
    delay_seconds: float = 0.2
    calls: int = 0

    spec = CalculatorTool.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        time.sleep(self.delay_seconds)
        return ToolResult(tool_name=self.spec.name, arguments=arguments, ok=True, output={})


@dataclass
class BadOutputCalculatorTool:
    """Returns a real tool-reported success (`ok=True`) whose `output` is
    missing the "result" field for its first `bad_times` calls, then
    answers normally."""

    bad_times: int
    calls: int = 0

    spec = CalculatorTool.spec

    def __post_init__(self) -> None:
        self._calculator = CalculatorTool()

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.bad_times:
            return ToolResult(
                tool_name=self.spec.name,
                arguments=arguments,
                ok=True,
                output={"expression": arguments.get("expression", "")},
            )
        return self._calculator.call(arguments)


@dataclass
class AlwaysBadOutputRagTool:
    calls: int = 0
    spec = RagQueryTool.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        return ToolResult(
            tool_name=self.spec.name,
            arguments=arguments,
            ok=True,
            output={"answer": "", "sources": "not-a-list", "grounded": "yes"},
        )


def _planner_for(tools: dict[str, Any]) -> MultiToolPlanner:
    tool_specs = {name: tool.spec for name, tool in tools.items()}
    tool_specs.setdefault(MultiToolPlanner.RAG_TOOL_NAME, RagQueryTool.spec)
    return MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())


def _run_scenario(name: str, tools: dict[str, Any], message: str, **graph_kwargs) -> dict[str, Any]:
    graph = build_recovery_agent_graph(
        tools, _planner_for(tools), fallback_messages=FALLBACK_MESSAGES, **graph_kwargs
    )
    start = time.monotonic()
    result = run(graph, message, max_retries=graph_kwargs.get("max_retries", 2))
    elapsed = time.monotonic() - start
    record = {
        "scenario": name,
        "attempts": result["attempts"],
        "trace": result["__trace__"],
        "retries_exhausted": result["retries_exhausted"],
        "failure_kind": result.get("failure_kind"),
        "final_reply": result["final_reply"],
        "elapsed_seconds": round(elapsed, 4),
    }
    print(f"[{name}] attempts={record['attempts']} trace={record['trace']} "
          f"kind={record['failure_kind']} elapsed={record['elapsed_seconds']}s")
    print(f"         reply: {record['final_reply'][:100]}")
    return record


def main() -> None:
    scenarios: list[dict[str, Any]] = []

    print("--- timeout failure class ---")
    slow = SlowCalculatorTool(slow_times=1)
    scenarios.append(
        _run_scenario(
            "timeout_retry_then_succeed",
            {"calculate": slow},
            "What is 12 * 4?",
            max_retries=2,
            timeout_seconds=0.05,
        )
    )
    always_slow = AlwaysSlowCalculatorTool()
    scenarios.append(
        _run_scenario(
            "timeout_retries_exhausted_falls_back",
            {"calculate": always_slow},
            "What is 12 * 4?",
            max_retries=1,
            timeout_seconds=0.03,
        )
    )

    print()
    print("--- bad/malformed tool output failure class ---")
    bad_then_good = BadOutputCalculatorTool(bad_times=1)
    scenarios.append(
        _run_scenario(
            "bad_output_retry_then_succeed",
            {"calculate": bad_then_good},
            "What is 12 * 4?",
            max_retries=2,
        )
    )
    rag_tools = {"calculate": CalculatorTool(), "query_knowledge_base": AlwaysBadOutputRagTool()}
    scenarios.append(
        _run_scenario(
            "bad_rag_output_retries_exhausted_falls_back",
            rag_tools,
            "What is retrieval-augmented generation?",
            max_retries=1,
        )
    )

    print()
    print("--- fatal (non-retryable) failure, for contrast ---")
    scenarios.append(
        _run_scenario(
            "fatal_division_by_zero_never_retried",
            {"calculate": CalculatorTool(), "query_knowledge_base": RagQueryTool()},
            "What is 5 / 0?",
            max_retries=3,
        )
    )

    for s in scenarios:
        if s["scenario"].endswith("falls_back"):
            if not s["retries_exhausted"] or "I couldn't get an answer" in s["final_reply"]:
                raise RuntimeError(f"fallback scenario behaved unexpectedly: {s}")
        if s["scenario"] == "fatal_division_by_zero_never_retried":
            if s["attempts"] != 1 or s["retries_exhausted"]:
                raise RuntimeError(f"fatal scenario behaved unexpectedly: {s}")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps({"scenarios": scenarios}, indent=2))
    print()
    print(f"Full report written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
