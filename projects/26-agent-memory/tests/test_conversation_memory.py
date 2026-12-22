from __future__ import annotations

from conversation_memory import ConversationMemory


class TestFreshMemory:
    def test_starts_with_no_turns_and_no_context(self):
        memory = ConversationMemory()
        assert memory.turns == ()
        assert memory.last_numeric_result is None
        assert memory.last_topic_question is None


class TestRecordTurn:
    def test_recording_a_numeric_turn_updates_last_numeric_result(self):
        memory = ConversationMemory()
        turn = memory.record_turn(
            user_message="5 + 3",
            resolved_message="5 + 3",
            final_reply="5 + 3 = 8.0",
            tool_name="calculate",
            numeric_result=8.0,
            topic_question=None,
        )
        assert turn.turn_index == 0
        assert memory.last_numeric_result == 8.0
        assert memory.turns == (turn,)

    def test_recording_a_topic_turn_updates_last_topic_question(self):
        memory = ConversationMemory()
        memory.record_turn(
            user_message="What is overfitting?",
            resolved_message="What is overfitting?",
            final_reply="Overfitting is ...",
            tool_name="query_knowledge_base",
            numeric_result=None,
            topic_question="What is overfitting?",
        )
        assert memory.last_topic_question == "What is overfitting?"
        assert memory.last_numeric_result is None

    def test_a_turn_with_no_numeric_result_does_not_clear_a_prior_one(self):
        """A knowledge-base turn in between two calculator turns must not
        wipe out the still-relevant last numeric result -- see
        `conversation_memory.py`'s module docstring for why."""
        memory = ConversationMemory()
        memory.record_turn(
            user_message="5 + 3",
            resolved_message="5 + 3",
            final_reply="5 + 3 = 8.0",
            tool_name="calculate",
            numeric_result=8.0,
            topic_question=None,
        )
        memory.record_turn(
            user_message="What is overfitting?",
            resolved_message="What is overfitting?",
            final_reply="Overfitting is ...",
            tool_name="query_knowledge_base",
            numeric_result=None,
            topic_question="What is overfitting?",
        )
        assert memory.last_numeric_result == 8.0
        assert memory.last_topic_question == "What is overfitting?"
        assert len(memory.turns) == 2

    def test_a_second_numeric_turn_overwrites_the_first(self):
        memory = ConversationMemory()
        memory.record_turn(
            user_message="5 + 3", resolved_message="5 + 3", final_reply="5 + 3 = 8.0",
            tool_name="calculate", numeric_result=8.0, topic_question=None,
        )
        memory.record_turn(
            user_message="(8.0) * (2)", resolved_message="(8.0) * (2)",
            final_reply="(8.0) * (2) = 16.0", tool_name="calculate",
            numeric_result=16.0, topic_question=None,
        )
        assert memory.last_numeric_result == 16.0

    def test_turn_was_reference_resolved_flag(self):
        memory = ConversationMemory()
        unresolved = memory.record_turn(
            user_message="5 + 3", resolved_message="5 + 3", final_reply="5 + 3 = 8.0",
            tool_name="calculate", numeric_result=8.0, topic_question=None,
        )
        resolved = memory.record_turn(
            user_message="multiply that by 2", resolved_message="(8.0) * (2)",
            final_reply="(8.0) * (2) = 16.0", tool_name="calculate",
            numeric_result=16.0, topic_question=None,
        )
        assert unresolved.was_reference_resolved is False
        assert resolved.was_reference_resolved is True

    def test_to_dict_round_trips_fields(self):
        memory = ConversationMemory()
        turn = memory.record_turn(
            user_message="5 + 3", resolved_message="5 + 3", final_reply="5 + 3 = 8.0",
            tool_name="calculate", numeric_result=8.0, topic_question=None,
        )
        payload = turn.to_dict()
        assert payload["user_message"] == "5 + 3"
        assert payload["numeric_result"] == 8.0
        assert payload["was_reference_resolved"] is False


class TestReset:
    def test_reset_clears_turns_and_both_context_fields(self):
        memory = ConversationMemory()
        memory.record_turn(
            user_message="5 + 3", resolved_message="5 + 3", final_reply="5 + 3 = 8.0",
            tool_name="calculate", numeric_result=8.0, topic_question=None,
        )
        memory.record_turn(
            user_message="What is overfitting?", resolved_message="What is overfitting?",
            final_reply="Overfitting is ...", tool_name="query_knowledge_base",
            numeric_result=None, topic_question="What is overfitting?",
        )
        memory.reset()
        assert memory.turns == ()
        assert memory.last_numeric_result is None
        assert memory.last_topic_question is None

    def test_memory_is_fully_usable_again_after_reset(self):
        memory = ConversationMemory()
        memory.record_turn(
            user_message="5 + 3", resolved_message="5 + 3", final_reply="5 + 3 = 8.0",
            tool_name="calculate", numeric_result=8.0, topic_question=None,
        )
        memory.reset()
        turn = memory.record_turn(
            user_message="10 - 1", resolved_message="10 - 1", final_reply="10 - 1 = 9.0",
            tool_name="calculate", numeric_result=9.0, topic_question=None,
        )
        assert turn.turn_index == 0
        assert memory.last_numeric_result == 9.0
