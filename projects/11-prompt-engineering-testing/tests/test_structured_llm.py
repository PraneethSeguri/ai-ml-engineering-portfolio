"""Unit tests for `structured_llm.render_structured_output` -- that each
variant's render style actually produces the real, distinct text shape it
claims to, from the same real content."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from output_parser import extract_json  # noqa: E402
from prompts import VARIANTS_BY_NAME  # noqa: E402
from structured_llm import (  # noqa: E402
    GROUNDED_CONFIDENCE,
    UNGROUNDED_CONFIDENCE,
    render_structured_output,
)

QUESTION = "What is overfitting?"
ANSWER = "Overfitting is when a model memorizes training data."
SOURCES = ["ml-basics"]


def test_raw_json_variant_is_directly_parseable_with_no_extra_text() -> None:
    variant = VARIANTS_BY_NAME["strict_json_only"]
    rendered = render_structured_output(
        variant, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
    )
    parsed = json.loads(rendered)  # must parse with ZERO fallback handling
    assert parsed["question"] == QUESTION
    assert parsed["answer"] == ANSWER
    assert parsed["sources"] == SOURCES
    assert parsed["grounded"] is True
    assert parsed["confidence"] == GROUNDED_CONFIDENCE


def test_fenced_json_variant_wraps_output_in_a_json_code_block() -> None:
    variant = VARIANTS_BY_NAME["json_code_block"]
    rendered = render_structured_output(
        variant, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
    )
    assert rendered.startswith("```json")
    assert rendered.rstrip().endswith("```")
    extraction = extract_json(rendered)
    assert extraction.ok
    assert extraction.strategy == "fenced"


def test_prose_then_json_variant_has_real_leading_prose_before_the_object() -> None:
    variant = VARIANTS_BY_NAME["json_with_preamble"]
    rendered = render_structured_output(
        variant, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
    )
    assert not rendered.lstrip().startswith("{")
    extraction = extract_json(rendered)
    assert extraction.ok
    assert extraction.strategy == "brace_span"


def test_natural_language_variant_is_not_json_at_all() -> None:
    variant = VARIANTS_BY_NAME["loose_natural_language"]
    rendered = render_structured_output(
        variant, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
    )
    extraction = extract_json(rendered)
    assert not extraction.ok
    # It should still mention the real content, just not as JSON.
    assert ANSWER in rendered
    assert SOURCES[0] in rendered


def test_ungrounded_answers_get_the_low_confidence_heuristic_value() -> None:
    variant = VARIANTS_BY_NAME["strict_json_only"]
    rendered = render_structured_output(
        variant, question=QUESTION, answer="I don't know.", sources=[], grounded=False
    )
    parsed = json.loads(rendered)
    assert parsed["grounded"] is False
    assert parsed["confidence"] == UNGROUNDED_CONFIDENCE
    assert parsed["sources"] == []


def test_rendering_is_deterministic_for_the_same_inputs() -> None:
    variant = VARIANTS_BY_NAME["json_code_block"]
    first = render_structured_output(
        variant, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
    )
    second = render_structured_output(
        variant, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
    )
    assert first == second


def test_unknown_render_style_raises() -> None:
    from prompts import PromptVariant

    bogus = PromptVariant(name="bogus", instruction="x", render_style="not_a_real_style")
    try:
        render_structured_output(
            bogus, question=QUESTION, answer=ANSWER, sources=SOURCES, grounded=True
        )
        raise AssertionError("expected ValueError for unknown render_style")
    except ValueError:
        pass
