"""Tests for `output_validation.py` -- the schema checks that catch a tool
call that returned `ok=True` with a malformed payload (Milestone 34's
"bad tool output" failure class)."""
from __future__ import annotations

from output_validation import (
    build_output_validators,
    validate_calculator_output,
    validate_rag_output,
)

# ---------------------------------------------------------------------------
# validate_calculator_output
# ---------------------------------------------------------------------------


def test_valid_calculator_output_passes():
    assert validate_calculator_output({"expression": "2 + 2", "result": 4}) is None


def test_valid_calculator_output_with_float_result_passes():
    assert validate_calculator_output({"expression": "1 / 2", "result": 0.5}) is None


def test_calculator_output_missing_expression_fails():
    reason = validate_calculator_output({"result": 4})
    assert reason is not None
    assert "expression" in reason


def test_calculator_output_blank_expression_fails():
    reason = validate_calculator_output({"expression": "   ", "result": 4})
    assert reason is not None
    assert "expression" in reason


def test_calculator_output_missing_result_fails():
    reason = validate_calculator_output({"expression": "2 + 2"})
    assert reason is not None
    assert "result" in reason


def test_calculator_output_non_numeric_result_fails():
    reason = validate_calculator_output({"expression": "2 + 2", "result": "four"})
    assert reason is not None
    assert "result" in reason


def test_calculator_output_bool_result_fails():
    # bool is an int subclass in Python -- `True`/`False` must never pass
    # as a valid numeric "result", the same gotcha Milestone 20/22 guard
    # against in the opposite (input-validation) direction.
    reason = validate_calculator_output({"expression": "1 == 1", "result": True})
    assert reason is not None


def test_calculator_output_nan_result_fails():
    reason = validate_calculator_output({"expression": "0/0 (simulated)", "result": float("nan")})
    assert reason is not None


def test_calculator_output_infinite_result_fails():
    reason = validate_calculator_output({"expression": "1/0 (simulated)", "result": float("inf")})
    assert reason is not None


# ---------------------------------------------------------------------------
# validate_rag_output
# ---------------------------------------------------------------------------


def test_valid_rag_output_passes():
    out = {"answer": "RAG stands for retrieval-augmented generation.", "sources": ["doc1.txt"], "grounded": True}
    assert validate_rag_output(out) is None


def test_valid_rag_output_with_no_sources_passes():
    out = {"answer": "I'm not sure.", "sources": [], "grounded": False}
    assert validate_rag_output(out) is None


def test_rag_output_missing_answer_fails():
    reason = validate_rag_output({"sources": [], "grounded": True})
    assert reason is not None
    assert "answer" in reason


def test_rag_output_blank_answer_fails():
    reason = validate_rag_output({"answer": "", "sources": [], "grounded": True})
    assert reason is not None
    assert "answer" in reason


def test_rag_output_missing_sources_fails():
    reason = validate_rag_output({"answer": "hi", "grounded": True})
    assert reason is not None
    assert "sources" in reason


def test_rag_output_sources_wrong_type_fails():
    reason = validate_rag_output({"answer": "hi", "sources": "doc1.txt", "grounded": True})
    assert reason is not None
    assert "sources" in reason


def test_rag_output_sources_with_non_string_entries_fails():
    reason = validate_rag_output({"answer": "hi", "sources": [1, 2], "grounded": True})
    assert reason is not None
    assert "sources" in reason


def test_rag_output_missing_grounded_fails():
    reason = validate_rag_output({"answer": "hi", "sources": []})
    assert reason is not None
    assert "grounded" in reason


def test_rag_output_grounded_wrong_type_fails():
    reason = validate_rag_output({"answer": "hi", "sources": [], "grounded": "yes"})
    assert reason is not None
    assert "grounded" in reason


# ---------------------------------------------------------------------------
# build_output_validators
# ---------------------------------------------------------------------------


def test_build_output_validators_routes_to_the_right_function():
    validators = build_output_validators(calculator_tool_name="calculate", rag_tool_name="query_knowledge_base")
    assert validators["calculate"] is validate_calculator_output
    assert validators["query_knowledge_base"] is validate_rag_output


def test_build_output_validators_only_has_the_two_known_tools():
    validators = build_output_validators(calculator_tool_name="calculate", rag_tool_name="query_knowledge_base")
    assert set(validators) == {"calculate", "query_knowledge_base"}
