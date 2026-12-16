"""Unit tests for `QueryRequest` validation."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from api_schemas import MAX_QUESTION_LENGTH, QueryRequest  # noqa: E402
from pydantic import ValidationError  # noqa: E402


def test_defaults_are_imperative_engine_and_three_results():
    payload = QueryRequest.model_validate({"question": "What is overfitting?"})
    assert payload.engine == "imperative"
    assert payload.n_results == 3


def test_accepts_explicit_lcel_engine():
    payload = QueryRequest.model_validate({"question": "What is overfitting?", "engine": "lcel"})
    assert payload.engine == "lcel"


def test_rejects_unknown_engine():
    with pytest.raises(ValidationError):
        QueryRequest.model_validate({"question": "x", "engine": "gpt5"})


def test_rejects_blank_question():
    with pytest.raises(ValidationError):
        QueryRequest.model_validate({"question": "   "})


def test_rejects_missing_question():
    with pytest.raises(ValidationError):
        QueryRequest.model_validate({})


def test_rejects_oversized_question():
    with pytest.raises(ValidationError):
        QueryRequest.model_validate({"question": "x" * (MAX_QUESTION_LENGTH + 1)})


def test_strips_surrounding_whitespace():
    payload = QueryRequest.model_validate({"question": "  What is RAG?  "})
    assert payload.question == "What is RAG?"


@pytest.mark.parametrize("n_results", [0, -1, 11])
def test_rejects_out_of_range_n_results(n_results):
    with pytest.raises(ValidationError):
        QueryRequest.model_validate({"question": "x", "n_results": n_results})


@pytest.mark.parametrize("n_results", [1, 5, 10])
def test_accepts_in_range_n_results(n_results):
    payload = QueryRequest.model_validate({"question": "x", "n_results": n_results})
    assert payload.n_results == n_results
