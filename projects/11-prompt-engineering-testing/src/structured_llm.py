"""Milestone 22: `render_structured_output()` -- the thing standing in for
"an LLM following a given prompt variant's formatting instructions", so
this project's test suite has real, variant-specific text to parse and
validate.

**Why this is a deterministic renderer and not a real generative LLM call,
stated as plainly as every prior milestone's substitution:** this
account's Bash network access still doesn't reach PyPI or any hosted LLM
API (same constraint behind Milestones 3, 5, 8-11, 13-14, 16-18, 21). This
milestone's actual deliverable per `ROADMAP.md` is "a small test suite that
checks LLM output structure/constraints ... across prompt variants" -- the
*test harness*, not a new generative model. The content every variant
renders is real, not fabricated: it's Milestone 19's real `RagPipeline`
answer (`RagAnswer.answer`, `.sources`, `.grounded`), computed from real
retrieval + real extractive generation over the real corpus. What this
module honestly stands in for is *formatting compliance* -- how a given
instruction's explicitness about output shape changes whether the
resulting text is machine-parseable -- which is a real, well-documented
prompt-engineering phenomenon independent of which underlying model
produces the words. A confidence score is derived with one explicit,
documented heuristic rule (not a trained calibration model): grounded
answers report a high, fixed confidence; ungrounded ones report a low,
fixed confidence. This is stated as a simplification in the project
README, not presented as a real calibrated probability.
"""
from __future__ import annotations

import json
from typing import Any

from prompts import PromptVariant

# A real, documented, deliberately simple confidence heuristic: an
# ungrounded extractive answer (Milestone 18's generator found no context
# sentence similar enough to the question) is honestly low-confidence; a
# grounded one is honestly high-confidence. Not a trained/calibrated score.
GROUNDED_CONFIDENCE = 0.9
UNGROUNDED_CONFIDENCE = 0.15


def _structured_payload(question: str, answer: str, sources: list[str], grounded: bool) -> dict[str, Any]:
    confidence = GROUNDED_CONFIDENCE if grounded else UNGROUNDED_CONFIDENCE
    return {
        "question": question,
        "answer": answer,
        "sources": list(sources),
        "confidence": confidence,
        "grounded": grounded,
    }


def render_structured_output(
    variant: PromptVariant,
    *,
    question: str,
    answer: str,
    sources: list[str],
    grounded: bool,
) -> str:
    """Render the real pipeline's answer as raw "LLM output" text, formatted
    the way `variant.render_style` says a model following that variant's
    instruction would actually format it. Returns a plain string -- exactly
    what `output_parser.extract_json()` has to work with, same as a real
    LLM API response's text content.
    """
    payload = _structured_payload(question, answer, sources, grounded)

    if variant.render_style == "raw_json":
        return json.dumps(payload)

    if variant.render_style == "fenced_json":
        return "```json\n" + json.dumps(payload, indent=2) + "\n```"

    if variant.render_style == "prose_then_json":
        reasoning = (
            "Based on the retrieved context, here is my structured answer."
        )
        return reasoning + "\n" + json.dumps(payload)

    if variant.render_style == "natural_language":
        # Deliberately NOT JSON at all -- the negative control. A real
        # model given this under-specified a prompt has no schema to
        # follow, so it (honestly, realistically) doesn't produce one.
        if sources:
            source_text = ", ".join(sources)
            confidence_word = "fairly confident" if grounded else "not very confident"
            return (
                f"{answer} I used the following sources: {source_text}. "
                f"I'm {confidence_word} in this answer."
            )
        return f"{answer} I don't have a source for this, so I'm not confident in this answer."

    raise ValueError(f"unknown render_style: {variant.render_style!r}")


__all__ = ["GROUNDED_CONFIDENCE", "UNGROUNDED_CONFIDENCE", "render_structured_output"]
