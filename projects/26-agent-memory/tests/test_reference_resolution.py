from __future__ import annotations

import re

import pytest
from reference_resolution import (
    looks_like_numeric_followup,
    looks_like_topic_followup,
    resolve_numeric_reference,
    resolve_topic_reference,
)

_SIMPLE_EXPR_RE = re.compile(r"^\((-?[\d.]+)\)\s*([+\-*/])\s*\((-?[\d.]+)\)$")
_SIMPLE_OPS = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b, "/": lambda a, b: a / b}


def _eval_simple_expr(expression: str) -> float:
    """Evaluate one of this module's own `"(x) <op> (y)"` expressions
    without `eval()` -- a hand-rolled regex match over the one fixed shape
    `resolve_numeric_reference` ever produces, not a general evaluator."""
    match = _SIMPLE_EXPR_RE.match(expression)
    assert match is not None, f"not a simple '(x) op (y)' expression: {expression!r}"
    left, op, right = match.groups()
    return _SIMPLE_OPS[op](float(left), float(right))


class TestResolveNumericReference:
    @pytest.mark.parametrize(
        "message,expected",
        [
            ("multiply that by 2", "(8.0) * (2)"),
            ("multiply it by 2", "(8.0) * (2)"),
            ("divide that by 4", "(8.0) / (4)"),
            ("add 5 to that", "(8.0) + (5)"),
            ("subtract 3 from that", "(8.0) - (3)"),
            ("that plus 5", "(8.0) + (5)"),
            ("that minus 3", "(8.0) - (3)"),
            ("that times 2", "(8.0) * (2)"),
            ("that divided by 4", "(8.0) / (4)"),
            ("MULTIPLY THAT BY 2", "(8.0) * (2)"),
        ],
    )
    def test_known_phrasings_resolve_to_the_right_expression(self, message, expected):
        assert resolve_numeric_reference(message, 8.0) == expected

    def test_resolved_expression_evaluates_to_the_right_value(self):
        # subtract/divide are direction-sensitive -- this is the real
        # regression check that `(last) <op> (operand)` is applied in the
        # right order, not just that *an* expression comes back.
        assert _eval_simple_expr(resolve_numeric_reference("subtract 3 from that", 10.0)) == 7.0
        assert _eval_simple_expr(resolve_numeric_reference("divide that by 4", 8.0)) == 2.0

    def test_returns_none_when_there_is_no_prior_value(self):
        assert resolve_numeric_reference("multiply that by 2", None) is None

    def test_returns_none_for_a_message_with_no_reference(self):
        assert resolve_numeric_reference("5 + 3", 8.0) is None

    def test_returns_none_for_an_unrecognized_phrasing(self):
        assert resolve_numeric_reference("what's double that", 8.0) is None

    def test_negative_last_value_is_handled(self):
        assert resolve_numeric_reference("that plus 5", -8.0) == "(-8.0) + (5)"


class TestLooksLikeNumericFollowup:
    @pytest.mark.parametrize(
        "message",
        ["multiply that by 2", "add 5 to it", "that times 2", "subtract 1 from that"],
    )
    def test_true_for_reference_plus_operation_cue(self, message):
        assert looks_like_numeric_followup(message) is True

    @pytest.mark.parametrize(
        "message",
        ["5 + 3", "what is overfitting?", "hello there", "multiply 5 by 2"],
    )
    def test_false_without_both_a_reference_word_and_an_operation_cue(self, message):
        assert looks_like_numeric_followup(message) is False


class TestResolveTopicReference:
    @pytest.mark.parametrize(
        "message",
        [
            "tell me more about that",
            "tell me more about it",
            "what about that",
            "what about it?",
            "can you elaborate on that",
            "explain that further",
        ],
    )
    def test_known_phrasings_resolve_to_the_prior_question(self, message):
        assert resolve_topic_reference(message, "What is overfitting?") == "What is overfitting?"

    def test_returns_none_when_there_is_no_prior_topic(self):
        assert resolve_topic_reference("tell me more about that", None) is None

    def test_returns_none_for_a_message_with_no_topic_reference(self):
        assert resolve_topic_reference("what is a vector database?", "What is overfitting?") is None


class TestLooksLikeTopicFollowup:
    def test_true_for_known_phrasings(self):
        assert looks_like_topic_followup("tell me more about that") is True
        assert looks_like_topic_followup("what about it?") is True

    def test_false_for_an_ordinary_question(self):
        assert looks_like_topic_followup("what is overfitting?") is False
