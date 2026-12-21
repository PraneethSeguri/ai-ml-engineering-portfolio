"""Milestone 35 benchmark: real, measured numbers for the full
agent-calls-real-RAG-API integration -- latency shape per tool category and
tool-selection accuracy against the hand-labeled query sets -- written to
`reports/integration_benchmark.json`.

Every number in the report comes from an actual run against the real
`RagQueryTool` (real Flask `test_client()` call into the real Milestone 25
API, the real Milestone 19 `RagPipeline` underneath) and the real
`CalculatorTool`. Nothing here is estimated or hand-typed.

Run from this project's root:
    python3 scripts/run_integration_benchmark.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from integration_access import (  # noqa: E402
    IN_DOMAIN_QUERIES,
    OUT_OF_DOMAIN_QUERIES,
    CalculatorTool,
    RagQueryTool,
    build_default_recovery_agent_graph,
    run_recovery_agent,
)
from integration_metrics import actual_tool_used, summarize_latencies, timed_call  # noqa: E402

RAG_TOOL_NAME = "query_knowledge_base"
CALCULATOR_TOOL_NAME = "calculate"
_PUPPY_QUERY = "How do I train my new puppy to stop barking at the mailman?"

_CALCULATOR_EXPRESSIONS = [
    "12 * (7 + 3)",
    "100 / 4 - 5",
    "2 ** 8",
    "(3 + 4) * 2 - 1",
    "9 * 9",
    "7 - 2",
    "1 + 1",
    "100 / 5",
]


def _build_graph():
    tools = {CALCULATOR_TOOL_NAME: CalculatorTool(), RAG_TOOL_NAME: RagQueryTool()}
    return build_default_recovery_agent_graph(tools)


def _benchmark_category(graph, messages: list[str], expected_tool: str) -> dict:
    latencies: list[float] = []
    correct_routing = 0
    for message in messages:
        timed = timed_call(lambda m=message: run_recovery_agent(graph, m))
        latencies.append(timed.elapsed_seconds)
        if actual_tool_used(timed.value) == expected_tool:
            correct_routing += 1
    return {
        "expected_tool": expected_tool,
        "sample_size": len(messages),
        "correctly_routed": correct_routing,
        "routing_accuracy": round(correct_routing / len(messages), 4),
        "latency": summarize_latencies(latencies),
    }


def main() -> None:
    graph = _build_graph()

    in_domain_report = _benchmark_category(graph, IN_DOMAIN_QUERIES, RAG_TOOL_NAME)

    calculator_messages = [f"What is {expr}?" for expr in _CALCULATOR_EXPRESSIONS]
    calculator_report = _benchmark_category(graph, calculator_messages, CALCULATOR_TOOL_NAME)

    # Out-of-domain: "correctly routed" here means the planner correctly
    # avoided the real RAG tool (expected_tool is "direct_reply"), with the
    # one documented known-limitation query excluded and reported
    # separately -- same honest carve-out as Milestone 29's own guardrail
    # evaluation script.
    routing_clean_out_of_domain = [q for q in OUT_OF_DOMAIN_QUERIES if q != _PUPPY_QUERY]
    out_of_domain_report = _benchmark_category(
        graph, routing_clean_out_of_domain, "direct_reply"
    )

    puppy_state = run_recovery_agent(graph, _PUPPY_QUERY)
    known_limitation_report = {
        "query": _PUPPY_QUERY,
        "actual_tool_used": actual_tool_used(puppy_state),
        "note": (
            "coincidental vocabulary overlap ('train', 'new', 'stop') with "
            "the real corpus causes the planner to call the real RAG tool "
            "for this everyday, out-of-domain question -- same documented "
            "limitation Milestone 29's guardrail evaluation carves out for "
            "the pipeline layer. Routing accuracy above excludes this case "
            "rather than silently passing or failing on it."
        ),
    }

    report = {
        "milestone": 35,
        "description": (
            "Agent + RAG integration -- dedicated end-to-end latency and "
            "tool-routing benchmark against the real Milestone 25 RAG API "
            "and the real Milestone 21 calculator tool, via the full "
            "Milestone 34 recovery-agent graph."
        ),
        "rag_in_domain": in_domain_report,
        "calculator": calculator_report,
        "out_of_domain_direct_reply": out_of_domain_report,
        "known_limitation_puppy_query": known_limitation_report,
    }

    reports_dir = Path(__file__).resolve().parents[1] / "reports"
    reports_dir.mkdir(exist_ok=True)
    out_path = reports_dir / "integration_benchmark.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")

    print(json.dumps(report, indent=2))
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
