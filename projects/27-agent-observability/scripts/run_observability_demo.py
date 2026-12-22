"""Milestone 38 demo: runs a real multi-turn conversation (small talk, a
single tool call, a retried tool call, and a multi-step message) through
`ObservableAgent`, then writes the full, real structured trace to
`reports/observability_demo_trace.json` -- the kind of trace a real
on-call engineer would open to answer "what did the agent actually do, and
why did this turn take 40ms longer than that one?"

Run from this project's root: ``python3 scripts/run_observability_demo.py``
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SRC = Path(__file__).resolve().parents[1] / "src"
_M21_SRC = Path(__file__).resolve().parents[2] / "21-multi-tool-agent" / "src"
for _p in (_SRC, _M21_SRC):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from calculator_tool import CalculatorTool  # noqa: E402
from observability_access import MultiToolPlanner, RagQueryTool, ToolResult  # noqa: E402
from observable_agent import ObservableAgent, build_observable_agent_from_tools  # noqa: E402


@dataclass
class FlakyTool:
    wrapped: Any
    fail_times: int
    calls: int = 0

    @property
    def spec(self):
        return self.wrapped.spec

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError(f"simulated transient failure #{self.calls}")
        return self.wrapped.call(arguments)


def main() -> None:
    report: dict[str, Any] = {"runs": []}

    print("=== Milestone 38: Agent Observability Demo ===\n")

    # Run 1-3: ordinary agent, three different turn shapes.
    agent = ObservableAgent()
    turns = [
        "hi there!",
        "What is 12 * 4?",
        "What is 2 + 2? Also, what is retrieval-augmented generation?",
    ]
    for message in turns:
        run = agent.run(message)
        print(f"User: {message}")
        print(f"Agent: {run.result.final_reply}")
        tool_events = [e for e in run.trace_events if e.step_type == "tool_call"]
        print(f"  -> {len(run.trace_events)} trace events, {len(tool_events)} real tool call(s)\n")
        report["runs"].append(run.to_dict())

    # Run 4: a retried-then-recovered tool call, to show the retry
    # sequence actually shows up in the trace step by step.
    flaky = FlakyTool(wrapped=CalculatorTool(), fail_times=1)
    retry_agent = build_observable_agent_from_tools(
        {MultiToolPlanner.CALCULATE_TOOL_NAME: flaky, MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool()},
        max_retries=2,
    )
    retry_message = "What is 7 + 2?"
    retry_run = retry_agent.run(retry_message)
    print(f"User: {retry_message}  (tool configured to fail once, then recover)")
    print(f"Agent: {retry_run.result.final_reply}")
    for event in retry_run.trace_events:
        if event.step_type == "tool_call":
            print(f"  tool_call seq={event.seq} ok={event.ok} error={event.error}")
    print(f"  -> real tool invocation count (ground truth): {flaky.calls}\n")
    report["retry_demo"] = retry_run.to_dict()
    report["retry_demo"]["ground_truth_tool_call_count"] = flaky.calls

    out_path = Path(__file__).resolve().parents[1] / "reports" / "observability_demo_trace.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Full structured trace written to: {out_path}")


if __name__ == "__main__":
    main()
