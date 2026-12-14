"""Unit tests for `output_parser.extract_json`'s three real extraction
strategies, each tested in isolation against hand-written text (not routed
through the real pipeline -- that's `test_contract_integration.py`'s job)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from output_parser import extract_json  # noqa: E402


def test_direct_strategy_on_raw_json() -> None:
    result = extract_json('{"answer": "x", "confidence": 0.9}')
    assert result.ok
    assert result.strategy == "direct"
    assert result.value == {"answer": "x", "confidence": 0.9}


def test_direct_strategy_tolerates_surrounding_whitespace() -> None:
    result = extract_json('   \n  {"a": 1}  \n ')
    assert result.ok
    assert result.strategy == "direct"


def test_fenced_strategy_on_json_code_block() -> None:
    text = 'Here you go:\n```json\n{"a": 1, "b": [1, 2]}\n```\nThanks.'
    result = extract_json(text)
    assert result.ok
    assert result.strategy == "fenced"
    assert result.value == {"a": 1, "b": [1, 2]}


def test_fenced_strategy_on_bare_code_block_without_json_language_tag() -> None:
    text = '```\n{"a": 1}\n```'
    result = extract_json(text)
    assert result.ok
    assert result.strategy == "fenced"


def test_brace_span_strategy_on_leading_prose() -> None:
    text = 'Based on the context, here is my answer.\n{"a": 1, "b": 2}'
    result = extract_json(text)
    assert result.ok
    assert result.strategy == "brace_span"
    assert result.value == {"a": 1, "b": 2}


def test_brace_span_strategy_on_trailing_prose() -> None:
    text = '{"a": 1}\nI hope that helps!'
    result = extract_json(text)
    assert result.ok
    # The whole-string "direct" parse fails because of the trailing prose,
    # so this correctly falls through to brace_span.
    assert result.strategy == "brace_span"


def test_no_json_object_anywhere_fails_cleanly() -> None:
    result = extract_json("I used doc-001 and I'm fairly confident.")
    assert not result.ok
    assert result.value is None
    assert result.error is not None


def test_malformed_fenced_json_is_reported_as_a_fenced_failure_not_silently_skipped() -> None:
    text = "```json\n{not valid json at all}\n```"
    result = extract_json(text)
    assert not result.ok
    assert result.strategy == "fenced"
    assert result.error is not None


def test_empty_string_fails_cleanly() -> None:
    result = extract_json("")
    assert not result.ok


def test_json_array_at_top_level_is_not_treated_as_an_object() -> None:
    # extract_json is specifically about *objects* (dicts) -- a bare JSON
    # array should not accidentally satisfy any of the three strategies,
    # since this project's schema always expects a top-level object.
    result = extract_json("[1, 2, 3]")
    assert not result.ok
