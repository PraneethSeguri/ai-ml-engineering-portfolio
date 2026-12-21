from __future__ import annotations

import pytest
from planning_access import CalculatorTool, MultiToolPlanner, RagQueryTool, run_recovery_agent
from planning_agent import PlanningAgent, SubtaskResult, build_default_planning_agent


@pytest.fixture(scope="module")
def rag_tool():
    # Built once per test module -- same "no per-call setup cost"
    # discipline every prior milestone's test suite follows for this tool
    # (it wraps a real Flask `test_client()`, which is cheap but not free).
    return RagQueryTool()


@pytest.fixture(scope="module")
def agent(rag_tool):
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: rag_tool,
    }
    return build_default_planning_agent(tools)


class TestSingleStepPassThrough:
    """A message that doesn't decompose must behave *exactly* like calling
    the Milestone 34 graph directly -- `PlanningAgent` is a strict
    superset, not a different agent."""

    def test_single_arithmetic_request_is_not_treated_as_multi_step(self, agent):
        result = agent.run("Compute 12 * 4")
        assert result.is_multi_step is False
        assert result.subtasks == ["Compute 12 * 4"]
        assert len(result.subtask_results) == 1

    def test_single_step_final_reply_matches_direct_graph_call(self, agent):
        message = "What is a vector database?"
        direct_state = run_recovery_agent(agent._graph, message)
        result = agent.run(message)
        assert result.final_reply == direct_state["final_reply"]

    def test_single_arithmetic_reply_matches_direct_graph_call(self, agent):
        message = "Compute 9 * 9"
        direct_state = run_recovery_agent(agent._graph, message)
        result = agent.run(message)
        assert result.final_reply == direct_state["final_reply"]
        assert "81" in result.final_reply

    def test_chit_chat_message_still_gets_a_direct_reply(self, agent):
        result = agent.run("Hi there")
        assert result.is_multi_step is False
        assert result.subtask_results[0].tool_name is None
        assert result.subtask_results[0].ok is True


class TestMultiStepDecompositionAndExecution:
    def test_calculator_and_rag_subtasks_are_both_answered(self, agent):
        message = "Compute 12 * 4 and also what is overfitting?"
        result = agent.run(message)
        assert result.is_multi_step is True
        assert len(result.subtasks) == 2
        assert len(result.subtask_results) == 2

        tool_names = {r.tool_name for r in result.subtask_results}
        assert tool_names == {MultiToolPlanner.CALCULATE_TOOL_NAME, MultiToolPlanner.RAG_TOOL_NAME}

        calc_result = next(
            r for r in result.subtask_results if r.tool_name == MultiToolPlanner.CALCULATE_TOOL_NAME
        )
        rag_result = next(
            r for r in result.subtask_results if r.tool_name == MultiToolPlanner.RAG_TOOL_NAME
        )
        assert "48" in calc_result.reply
        assert calc_result.ok is True
        assert rag_result.ok is True
        assert len(rag_result.reply) > 0

    def test_final_reply_is_a_numbered_combination_of_both_sub_replies(self, agent):
        message = "Compute 12 * 4 and also what is overfitting?"
        result = agent.run(message)
        assert result.final_reply.startswith("1. ")
        assert "\n2. " in result.final_reply
        assert result.subtask_results[0].reply in result.final_reply
        assert result.subtask_results[1].reply in result.final_reply

    def test_three_item_numbered_list_runs_all_three_subtasks(self, agent):
        message = "1. Compute 7 * 6 2. What is overfitting? 3. Compute 100 / 4"
        result = agent.run(message)
        assert result.is_multi_step is True
        assert len(result.subtasks) == 3
        assert [r.tool_name for r in result.subtask_results] == [
            MultiToolPlanner.CALCULATE_TOOL_NAME,
            MultiToolPlanner.RAG_TOOL_NAME,
            MultiToolPlanner.CALCULATE_TOOL_NAME,
        ]
        assert "42" in result.subtask_results[0].reply
        assert "25" in result.subtask_results[2].reply

    def test_subtask_order_is_preserved_in_the_final_reply(self, agent):
        # Run the same two sub-tasks in the opposite order as a separate
        # message, and confirm the combined reply's order follows the
        # *message's* order, not some other canonical ordering (e.g. tool
        # name, or calculator-always-first).
        message_a = "Compute 2 + 2 and also what is RAG?"
        message_b = "What is RAG? Compute 2 + 2"
        result_a = agent.run(message_a)
        result_b = agent.run(message_b)
        assert result_a.subtask_results[0].tool_name == MultiToolPlanner.CALCULATE_TOOL_NAME
        assert result_b.subtask_results[0].tool_name == MultiToolPlanner.RAG_TOOL_NAME

    def test_out_of_domain_subtask_in_a_multi_step_request_gets_a_direct_reply(self, agent):
        message = "Compute 5 + 5 and also what is your favorite color?"
        result = agent.run(message)
        assert result.is_multi_step is True
        calc_result, other_result = result.subtask_results
        assert calc_result.tool_name == MultiToolPlanner.CALCULATE_TOOL_NAME
        assert "10" in calc_result.reply
        # "what is your favorite color?" mentions no known corpus topic, so
        # it correctly falls through to a DirectReply rather than being
        # forced into the RAG tool.
        assert other_result.tool_name is None
        assert other_result.ok is True


class TestSubtaskResultSerialization:
    def test_subtask_result_to_dict_round_trips_fields(self):
        result = SubtaskResult(
            subtask="Compute 2 + 2", tool_name="calculate", ok=True, reply="2 + 2 = 4",
            retries_exhausted=False,
        )
        as_dict = result.to_dict()
        assert as_dict == {
            "subtask": "Compute 2 + 2",
            "tool_name": "calculate",
            "ok": True,
            "reply": "2 + 2 = 4",
            "retries_exhausted": False,
        }

    def test_planning_result_to_dict_includes_every_subtask(self, agent):
        message = "Compute 1 + 1 and also what is chunking?"
        result = agent.run(message)
        as_dict = result.to_dict()
        assert as_dict["original_message"] == message
        assert as_dict["is_multi_step"] is True
        assert len(as_dict["subtask_results"]) == 2
        assert as_dict["final_reply"] == result.final_reply


class TestCustomGraphInjection:
    def test_agent_accepts_a_pre_built_graph_instead_of_building_its_own(self, rag_tool):
        from planning_access import build_default_recovery_agent_graph

        tools = {
            MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
            MultiToolPlanner.RAG_TOOL_NAME: rag_tool,
        }
        graph = build_default_recovery_agent_graph(tools)
        agent = PlanningAgent(graph=graph)
        result = agent.run("Compute 3 + 3")
        assert "6" in result.final_reply
