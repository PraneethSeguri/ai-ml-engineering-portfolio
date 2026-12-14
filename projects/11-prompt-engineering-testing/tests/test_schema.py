"""Unit tests for `schema.validate_structured_answer` -- the structured-RAG-
answer contract every prompt variant's output is checked against."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from schema import REQUIRED_FIELDS, validate_structured_answer  # noqa: E402

VALID = {
    "question": "What is overfitting?",
    "answer": "Overfitting is when a model memorizes training data.",
    "sources": ["doc-001"],
    "confidence": 0.9,
    "grounded": True,
}


def test_valid_object_passes() -> None:
    result = validate_structured_answer(VALID)
    assert result.valid
    assert result.errors == []
    assert bool(result) is True


def test_non_dict_top_level_fails() -> None:
    result = validate_structured_answer(["not", "a", "dict"])
    assert not result.valid
    assert "top-level value must be an object" in result.errors[0]


def test_missing_required_field_reported_for_every_missing_field() -> None:
    result = validate_structured_answer({"answer": "x"})
    assert not result.valid
    missing = {e for e in result.errors if e.startswith("missing required field")}
    expected_missing = set(REQUIRED_FIELDS) - {"answer"}
    assert len(missing) == len(expected_missing)


def test_sources_must_be_a_list_not_a_string() -> None:
    bad = dict(VALID, sources="doc-001")
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("sources" in e for e in result.errors)


def test_sources_list_items_must_be_strings() -> None:
    bad = dict(VALID, sources=[1, 2, 3])
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("list of strings" in e for e in result.errors)


def test_confidence_must_be_numeric() -> None:
    bad = dict(VALID, confidence="high")
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("confidence" in e and "number" in e for e in result.errors)


def test_confidence_bool_is_rejected_despite_bool_being_an_int_subclass() -> None:
    # Regression test for the real Python gotcha this validator documents:
    # isinstance(True, int) is True, so a naive (int, float) check would
    # silently accept True/False as a confidence score.
    bad = dict(VALID, confidence=True)
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("confidence" in e for e in result.errors)


def test_confidence_out_of_range_fails() -> None:
    bad = dict(VALID, confidence=1.5)
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("[0, 1]" in e for e in result.errors)


def test_confidence_at_exact_bounds_passes() -> None:
    assert validate_structured_answer(dict(VALID, confidence=0.0)).valid
    assert validate_structured_answer(dict(VALID, confidence=1.0)).valid


def test_grounded_must_be_bool_not_truthy_string() -> None:
    bad = dict(VALID, grounded="true")
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("grounded" in e for e in result.errors)


def test_blank_answer_fails() -> None:
    bad = dict(VALID, answer="   ")
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("must not be blank" in e for e in result.errors)


def test_grounded_true_with_empty_sources_fails_cross_field_rule() -> None:
    bad = dict(VALID, sources=[], grounded=True)
    result = validate_structured_answer(bad)
    assert not result.valid
    assert any("grounded' is True but 'sources' is empty" in e for e in result.errors)


def test_grounded_false_with_empty_sources_is_fine() -> None:
    ok = dict(VALID, sources=[], grounded=False)
    result = validate_structured_answer(ok)
    assert result.valid


def test_multiple_violations_are_all_collected_in_one_pass() -> None:
    bad = {"answer": "", "sources": "not-a-list", "confidence": 5, "grounded": "nope"}
    result = validate_structured_answer(bad)
    assert not result.valid
    # missing 'question' + blank answer + bad sources + out-of-range
    # confidence + bad grounded type == at least 5 distinct violations.
    assert len(result.errors) >= 5
