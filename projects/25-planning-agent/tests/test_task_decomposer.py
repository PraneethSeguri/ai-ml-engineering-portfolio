from __future__ import annotations

import pytest
from task_decomposer import decompose_into_subtasks, is_multi_step


class TestNoSplitCases:
    """Messages that must stay a single sub-task -- the baseline every
    other test implicitly relies on: a decomposer that over-splits is as
    broken as one that never splits."""

    def test_empty_message_returns_single_empty_subtask(self):
        assert decompose_into_subtasks("") == [""]

    def test_whitespace_only_message_returns_single_empty_subtask(self):
        assert decompose_into_subtasks("   \n  ") == [""]

    def test_plain_single_question_is_not_split(self):
        assert decompose_into_subtasks("What is a vector database?") == [
            "What is a vector database?"
        ]

    def test_plain_arithmetic_is_not_split(self):
        assert decompose_into_subtasks("Compute (3 + 4) * 2") == ["Compute (3 + 4) * 2"]

    def test_decimal_arithmetic_is_not_mistaken_for_a_numbered_list(self):
        # "2.5" must never be read as list-marker "2." + item text "5 * 4".
        assert decompose_into_subtasks("Compute 2.5 * 4") == ["Compute 2.5 * 4"]

    def test_and_joining_two_nouns_is_not_split(self):
        assert decompose_into_subtasks("I'd like salt and pepper on my eggs") == [
            "I'd like salt and pepper on my eggs"
        ]

    def test_and_joining_two_adjectives_is_not_split(self):
        assert decompose_into_subtasks("Make it quick and easy") == ["Make it quick and easy"]

    def test_single_numbered_marker_alone_is_not_treated_as_a_list(self):
        assert decompose_into_subtasks("1. What is RAG?") == ["1. What is RAG?"]

    def test_is_multi_step_false_for_single_request(self):
        assert is_multi_step("What is a vector database?") is False


class TestNumberedListSplit:
    def test_two_item_numbered_list_with_periods(self):
        message = "1. Compute 12 * 4 2. What is a vector database?"
        assert decompose_into_subtasks(message) == [
            "Compute 12 * 4",
            "What is a vector database?",
        ]

    def test_three_item_numbered_list_with_parens(self):
        message = "1) What is RAG? 2) What is chunking? 3) Compute 9 * 9"
        assert decompose_into_subtasks(message) == [
            "What is RAG?",
            "What is chunking?",
            "Compute 9 * 9",
        ]

    def test_non_sequential_numbers_fall_through_to_question_split(self):
        # "1." and "3." with no "2." isn't a real sequential list, so the
        # numbered-list strategy itself declines to split it -- but this
        # particular message still gets split correctly by the weaker
        # question-sentence strategy below it, since each numbered item
        # also happens to end in "?".
        message = "1. What is RAG? 3. What is chunking?"
        assert decompose_into_subtasks(message) == [
            "1. What is RAG?",
            "3. What is chunking?",
        ]


class TestSemicolonSplit:
    def test_two_clauses_split_on_semicolon(self):
        message = "What is a vector database; what is an embedding?"
        assert decompose_into_subtasks(message) == [
            "What is a vector database",
            "what is an embedding?",
        ]

    def test_three_clauses_split_on_semicolons(self):
        message = "Compute 2 + 2; compute 3 + 3; compute 4 + 4"
        assert decompose_into_subtasks(message) == [
            "Compute 2 + 2",
            "compute 3 + 3",
            "compute 4 + 4",
        ]


class TestQuestionSentenceSplit:
    def test_two_question_sentences_are_split(self):
        message = "What is RAG? What is a vector database?"
        assert decompose_into_subtasks(message) == [
            "What is RAG?",
            "What is a vector database?",
        ]


class TestThenAndAlsoSplit:
    def test_and_then_splits_into_two_steps(self):
        message = "Compute 12 * 4 and then tell me what an embedding is"
        assert decompose_into_subtasks(message) == [
            "Compute 12 * 4",
            "tell me what an embedding is",
        ]

    def test_bare_then_splits_into_two_steps(self):
        message = "Calculate 10 / 2 then calculate 20 / 4"
        assert decompose_into_subtasks(message) == [
            "Calculate 10 / 2",
            "calculate 20 / 4",
        ]

    def test_also_splits_into_two_steps(self):
        message = "What is overfitting? Also, what is a vector database?"
        # The leading "?" already splits this via the stronger
        # question-sentence strategy before "also" is ever tried -- this
        # test documents *which* strategy actually fires, not just the
        # end result.
        assert decompose_into_subtasks(message) == [
            "What is overfitting?",
            "Also, what is a vector database?",
        ]

    def test_also_alone_splits_a_single_sentence(self):
        message = "What is overfitting and also what is a vector database"
        assert decompose_into_subtasks(message) == [
            "What is overfitting",
            "what is a vector database",
        ]

    def test_bare_then_at_the_very_end_of_a_sentence_does_not_split(self):
        # The "then"/"also" strategies both require trailing whitespace
        # after the word (`r"...then\s+"` / `r"...also\s+"`), so "then"
        # used as a sentence-final adverb ("...then?" with no words after
        # it) never matches in the first place -- this is *not* the
        # documented limitation (see the next test for that); it's here to
        # pin that this specific, easy-to-get-wrong case is already safe.
        message = "What should I do then?"
        assert decompose_into_subtasks(message) == [message]

    def test_known_limitation_also_can_false_positive_mid_sentence(self):
        # Documented limitation from this module's docstring: "also" used
        # in a genuinely single-request sense still splits whenever both
        # sides happen to clear the minimum-segment-length bar, because
        # this decomposer does no deeper grammar check. This test pins
        # today's actual (imperfect) behavior rather than silently
        # assuming it's fine -- what matters here is *that* it splits a
        # single-request message, which is the acknowledged limitation.
        message = "Please also check the weather"
        assert is_multi_step(message) is True


class TestAndWithRequestOpener:
    def test_and_followed_by_what_splits(self):
        message = "What is RAG and how does chunking work?"
        assert decompose_into_subtasks(message) == [
            "What is RAG",
            "how does chunking work?",
        ]

    def test_and_followed_by_compute_splits(self):
        message = "Tell me what an embedding is and compute 7 * 6"
        assert decompose_into_subtasks(message) == [
            "Tell me what an embedding is",
            "compute 7 * 6",
        ]

    def test_and_followed_by_non_opener_word_does_not_split(self):
        # "pepper" is not a recognized request-opener, so this stays whole
        # -- the documented recall gap from the module docstring.
        message = "What is RAG and vector databases in general?"
        assert decompose_into_subtasks(message) == [message]


class TestMinimumSegmentLength:
    def test_split_dropping_below_two_real_segments_falls_back_to_whole_message(self):
        # The semicolon strategy does split this into ["ok", "What is a
        # vector database?"], but "ok" is below the minimum real-segment
        # length and is filtered out -- leaving only one segment, which
        # isn't a two-part plan. The decomposer graceful-degrades to
        # returning the message whole (via a later strategy, or unchanged)
        # rather than silently discarding the "ok" fragment's content.
        message = "ok; What is a vector database?"
        result = decompose_into_subtasks(message)
        assert result == [message]
        assert sum(len(s) for s in result) == len(message)


@pytest.mark.parametrize(
    "message",
    [
        "What is a vector database?",
        "Compute 3 + 4",
        "Hi there",
    ],
)
def test_single_step_messages_round_trip_unchanged(message):
    assert decompose_into_subtasks(message) == [message]
    assert is_multi_step(message) is False
