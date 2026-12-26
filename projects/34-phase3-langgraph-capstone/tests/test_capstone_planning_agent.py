"""Tests for `RegistryPlanningAgent`: it decomposes with a registry-
resolved decomposer instead of Milestone 36's hardcoded one, `v1`
registered openers produce identical behavior to the stock `PlanningAgent`
(parity), and `v2` genuinely splits a sentence Milestone 36's own module
docstring names as a documented limitation that `v1` misses.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_access import (  # noqa: E402
    CalculatorTool,
    MultiToolPlanner,
    PlanningAgent,
    RagQueryTool,
    ToolResult,
    build_default_registry,
)
from capstone_planning_agent import build_registry_planning_agent  # noqa: E402

# The exact sentence Milestone 36's own `task_decomposer.py` module
# docstring names as a known gap: "'What is RAG and summarize chunking'
# also isn't split, because 'summarize' isn't in the opener list."
_V1_MISS_SENTENCE = "What is RAG and summarize chunking"


class _StubRag:
    spec = RagQueryTool.spec

    def call(self, arguments):
        return ToolResult(
            tool_name=self.spec.name,
            arguments=arguments,
            ok=True,
            output={"answer": f"stub answer for: {arguments.get('question')}", "sources": []},
        )


def _tools():
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: _StubRag(),
    }


def test_v1_decomposer_matches_stock_planning_agent_on_the_known_miss():
    registry = build_default_registry()
    registry_agent = build_registry_planning_agent(registry, _tools(), decomposer_version="v1")
    stock_agent = PlanningAgent()

    registry_result = registry_agent.run(_V1_MISS_SENTENCE)
    stock_result = stock_agent.run(_V1_MISS_SENTENCE)

    assert registry_result.subtasks == stock_result.subtasks
    assert registry_result.subtasks == [_V1_MISS_SENTENCE]  # not split -- the documented v1 gap


def test_v2_decomposer_splits_a_v1_miss():
    registry = build_default_registry()
    agent = build_registry_planning_agent(registry, _tools(), decomposer_version="v2")

    result = agent.run(_V1_MISS_SENTENCE)

    assert len(result.subtasks) == 2
    assert result.subtasks[0].strip() == "What is RAG"
    assert "summarize chunking" in result.subtasks[1]


def test_resolved_decomposer_version_is_reported():
    registry = build_default_registry()
    agent = build_registry_planning_agent(registry, _tools(), decomposer_version="v2")
    assert agent.resolved_decomposer_version == "v2"


def test_single_subtask_pass_through_parity_with_stock_agent():
    """Milestone 36's own parity guarantee -- a message that isn't
    actually multi-step produces exactly the sub-task's own reply, not a
    synthesized wrapper -- must still hold through the registry-driven
    decomposer."""
    registry = build_default_registry()
    agent = build_registry_planning_agent(registry, _tools(), decomposer_version="v1")

    result = agent.run("5 + 3")

    assert result.subtasks == ["5 + 3"]
    assert result.final_reply == "5 + 3 = 8"
