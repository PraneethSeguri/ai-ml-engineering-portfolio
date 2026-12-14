"""Sanity checks on the 4 prompt variants themselves -- that they're
genuinely distinct and each names a `render_style` `structured_llm.py`
actually knows how to handle."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from prompts import PROMPT_VARIANTS, VARIANTS_BY_NAME  # noqa: E402
from structured_llm import render_structured_output  # noqa: E402

KNOWN_RENDER_STYLES = {"raw_json", "fenced_json", "prose_then_json", "natural_language"}


def test_at_least_four_variants_defined() -> None:
    assert len(PROMPT_VARIANTS) >= 4


def test_variant_names_are_unique() -> None:
    names = [v.name for v in PROMPT_VARIANTS]
    assert len(names) == len(set(names))


def test_variants_by_name_matches_the_list() -> None:
    assert set(VARIANTS_BY_NAME) == {v.name for v in PROMPT_VARIANTS}
    for v in PROMPT_VARIANTS:
        assert VARIANTS_BY_NAME[v.name] is v


def test_every_variant_instruction_is_non_empty_and_distinct() -> None:
    instructions = [v.instruction for v in PROMPT_VARIANTS]
    assert all(instr.strip() for instr in instructions)
    assert len(instructions) == len(set(instructions))


def test_every_render_style_is_handled_by_structured_llm() -> None:
    for v in PROMPT_VARIANTS:
        assert v.render_style in KNOWN_RENDER_STYLES
        # Exercise it for real -- a variant naming a style
        # `render_structured_output` doesn't implement should fail loudly
        # here, not at test-suite run time deep in an integration test.
        rendered = render_structured_output(
            v, question="q", answer="a", sources=["s"], grounded=True
        )
        assert isinstance(rendered, str) and rendered.strip()


def test_exactly_one_variant_is_the_deliberately_vague_negative_control() -> None:
    vague = [v for v in PROMPT_VARIANTS if v.render_style == "natural_language"]
    assert len(vague) == 1
    assert vague[0].name == "loose_natural_language"
