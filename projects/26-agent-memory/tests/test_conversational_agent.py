from __future__ import annotations

import pytest
from conversational_agent import (
    NO_PRIOR_NUMERIC_RESULT_REPLY,
    NO_PRIOR_TOPIC_REPLY,
    ConversationalAgent,
)
from memory_access import (
    CalculatorTool,
    MultiToolPlanner,
    RagQueryTool,
    build_default_planning_agent,
)


@pytest.fixture(scope="module")
def rag_tool():
    # Built once per test module -- real Flask `test_client()` underneath,
    # same discipline as every prior milestone's test suite for this tool.
    return RagQueryTool()


@pytest.fixture
def agent(rag_tool):
    # Function-scoped (unlike `rag_tool`) because each test needs its own,
    # fresh `ConversationMemory` -- these tests are specifically about
    # cross-turn state, so sharing an agent (and its memory) across tests
    # would make them order-dependent.
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: rag_tool,
    }
    return ConversationalAgent(planning_agent=build_default_planning_agent(tools))


class TestOrdinaryMessagesPassThroughUnchanged:
    def test_a_message_with_no_reference_is_not_rewritten(self, agent):
        turn = agent.send("5 + 3")
        assert turn.resolved_message == "5 + 3"
        assert turn.was_reference_resolved is False
        assert "8" in turn.final_reply

    def test_chit_chat_is_unaffected(self, agent):
        turn = agent.send("Hi there")
        assert turn.tool_name is None
        assert turn.resolved_message == "Hi there"


class TestNumericContextCarryOver:
    def test_a_follow_up_resolves_against_the_previous_result(self, agent):
        first = agent.send("5 + 3")
        assert first.numeric_result == 8.0

        second = agent.send("multiply that by 2")
        assert second.was_reference_resolved is True
        assert second.resolved_message == "(8.0) * (2)"
        assert second.tool_name == MultiToolPlanner.CALCULATE_TOOL_NAME
        assert second.numeric_result == 16.0
        assert "16" in second.final_reply

    def test_a_chain_of_follow_ups_keeps_resolving_against_the_latest_result(self, agent):
        agent.send("5 + 3")  # -> 8.0
        agent.send("multiply that by 2")  # -> 16.0
        third = agent.send("add 4 to that")  # -> 20.0
        assert third.resolved_message == "(16.0) + (4)"
        assert third.numeric_result == 20.0

    def test_an_unrelated_rag_turn_does_not_erase_the_numeric_context(self, agent):
        agent.send("5 + 3")  # -> 8.0
        rag_turn = agent.send("What is overfitting?")
        assert rag_turn.tool_name == MultiToolPlanner.RAG_TOOL_NAME
        assert agent.memory.last_numeric_result == 8.0

        follow_up = agent.send("multiply that by 2")
        assert follow_up.resolved_message == "(8.0) * (2)"
        assert follow_up.numeric_result == 16.0

    def test_missing_numeric_context_gives_a_direct_explanatory_reply(self, agent):
        turn = agent.send("multiply that by 2")
        assert turn.final_reply == NO_PRIOR_NUMERIC_RESULT_REPLY
        assert turn.tool_name is None
        assert turn.numeric_result is None


class TestTopicContextCarryOver:
    def test_a_follow_up_re_asks_the_previous_topic_question(self, agent):
        first = agent.send("What is overfitting?")
        assert first.tool_name == MultiToolPlanner.RAG_TOOL_NAME
        assert agent.memory.last_topic_question == "What is overfitting?"

        second = agent.send("tell me more about that")
        assert second.was_reference_resolved is True
        assert second.resolved_message == "What is overfitting?"
        assert second.tool_name == MultiToolPlanner.RAG_TOOL_NAME
        assert second.final_reply == first.final_reply

    def test_missing_topic_context_gives_a_direct_explanatory_reply(self, agent):
        turn = agent.send("tell me more about that")
        assert turn.final_reply == NO_PRIOR_TOPIC_REPLY
        assert turn.tool_name is None


class TestReset:
    def test_reset_clears_numeric_context(self, agent):
        agent.send("5 + 3")
        assert agent.memory.last_numeric_result == 8.0

        agent.reset()
        assert agent.memory.last_numeric_result is None
        assert agent.memory.turns == ()

        turn = agent.send("multiply that by 2")
        assert turn.final_reply == NO_PRIOR_NUMERIC_RESULT_REPLY

    def test_reset_clears_topic_context(self, agent):
        agent.send("What is overfitting?")
        assert agent.memory.last_topic_question == "What is overfitting?"

        agent.reset()
        turn = agent.send("tell me more about that")
        assert turn.final_reply == NO_PRIOR_TOPIC_REPLY

    def test_conversation_works_normally_again_after_reset(self, agent):
        agent.send("5 + 3")
        agent.reset()
        first = agent.send("10 - 2")
        assert first.numeric_result == 8.0
        second = agent.send("multiply that by 3")
        assert second.resolved_message == "(8.0) * (3)"
        assert second.numeric_result == 24.0
