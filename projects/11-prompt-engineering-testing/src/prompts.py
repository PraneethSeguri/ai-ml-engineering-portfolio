"""Milestone 22: four real, distinct prompt *variants* that all ask an LLM
for the same thing -- a structured RAG answer matching `schema.py`'s
contract -- but with deliberately different formatting instructions, the
real independent variable a prompt-engineering test suite exists to check.

This models a real, common situation: the same underlying request
("answer this question from the retrieved context and tell me how
confident you are and what you cited") can be phrased with instructions
that are more or less explicit about the *exact* output format an LLM must
produce. A well-known, realistic finding in prompt engineering is that
*how* you ask for structured output materially changes how reliably you
get it back in a machine-parseable shape -- vaguer instructions measurably
produce more malformed or unparseable output. `structured_llm.py`
deterministically renders each variant's real content, and this project's
test suite (`tests/test_contract_integration.py`) measures that real
difference across all four variants against the same 16 real hand-labeled
questions, rather than asserting it anecdotally.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PromptVariant:
    """One named prompt variant: its system instruction text (what would
    actually be sent to a real LLM) and a `render_style` tag `structured_llm.py`
    dispatches on to decide how to format the real pipeline output for that
    instruction."""

    name: str
    instruction: str
    render_style: str
    note: str = ""


PROMPT_VARIANTS: list[PromptVariant] = [
    PromptVariant(
        name="strict_json_only",
        instruction=(
            "Answer the question using only the provided context. "
            "Respond with ONLY a single raw JSON object and nothing else -- "
            "no prose, no markdown, no code fences. The object must have "
            "exactly these keys: question (string), answer (string), "
            "sources (array of strings), confidence (number between 0 and 1), "
            "grounded (boolean, true only if the answer is backed by the "
            "provided context)."
        ),
        render_style="raw_json",
        note="Most explicit and most constrained variant.",
    ),
    PromptVariant(
        name="json_code_block",
        instruction=(
            "Answer the question using only the provided context. "
            "Respond with a single JSON object inside a ```json code block, "
            "with keys: question, answer, sources, confidence, grounded. "
            "Do not include any text outside the code block."
        ),
        render_style="fenced_json",
        note="Equally explicit about the schema, but asks for markdown fencing "
        "(a very common real instruction-tuned-model default).",
    ),
    PromptVariant(
        name="json_with_preamble",
        instruction=(
            "Answer the question using only the provided context. "
            "First, briefly explain your reasoning in one short sentence. "
            "Then, on its own line, give a JSON object with keys: question, "
            "answer, sources, confidence, grounded."
        ),
        render_style="prose_then_json",
        note="Explicit about the schema, but explicitly invites leading "
        "prose before the JSON -- tests whether the parser can find JSON "
        "that isn't the very first character of the response.",
    ),
    PromptVariant(
        name="loose_natural_language",
        instruction=(
            "Answer the question based on the context. Mention which "
            "sources you used and how confident you are."
        ),
        render_style="natural_language",
        note="Deliberately vague about output *format* -- no JSON, no keys, "
        "no schema mentioned at all. Included as the negative control this "
        "milestone's test suite is specifically meant to catch: a real "
        "prompt this under-specified is not expected to reliably produce "
        "machine-parseable structured output, and the test suite should "
        "measure that failure, not paper over it.",
    ),
]

VARIANTS_BY_NAME: dict[str, PromptVariant] = {v.name: v for v in PROMPT_VARIANTS}


__all__ = ["PROMPT_VARIANTS", "VARIANTS_BY_NAME", "PromptVariant"]
