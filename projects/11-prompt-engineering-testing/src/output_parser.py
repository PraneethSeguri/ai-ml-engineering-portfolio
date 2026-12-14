"""Milestone 22: robust extraction of a JSON object out of raw LLM output
text -- a real, necessary piece of any prompt-engineering test harness,
because even a well-instructed real LLM routinely wraps its JSON in
markdown fences or a short lead-in sentence despite being told not to.

Three real extraction strategies are tried, in order, and the result
records which one actually worked -- itself a useful signal reported per
prompt variant (see `scripts/run_prompt_variant_tests.py`): a variant that
only ever succeeds via strategy 3 is a *fragile* prompt even if its
pass rate looks fine, because strategy 3 is lower-precision than 1 or 2.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_BRACE_SPAN_RE = re.compile(r"\{.*\}", re.DOTALL)


@dataclass
class ExtractionResult:
    """The outcome of attempting to extract a JSON object from raw text."""

    ok: bool
    value: Any = None
    strategy: str | None = None
    error: str | None = None


def extract_json(raw_text: str) -> ExtractionResult:
    """Attempt, in order:

    1. ``direct`` -- the entire stripped text is valid JSON (the ideal
       case: a model that followed a strict "JSON only" instruction).
    2. ``fenced`` -- a ```json ... ``` (or bare ``` ... ```) code block
       containing a JSON object.
    3. ``brace_span`` -- the first ``{`` to the last ``}`` in the text,
       parsed as JSON (handles a short lead-in sentence before the object).

    Each strategy's own match is validated by actually calling
    ``json.loads`` on it -- a strategy "matching" text that isn't valid
    JSON is reported as that strategy failing, not silently falling
    through to report the wrong strategy as the one that worked.
    """
    stripped = raw_text.strip()

    try:
        value = json.loads(stripped)
        if isinstance(value, dict):
            return ExtractionResult(ok=True, value=value, strategy="direct")
    except (json.JSONDecodeError, ValueError):
        pass

    fenced_match = _FENCED_JSON_RE.search(raw_text)
    if fenced_match:
        try:
            return ExtractionResult(
                ok=True, value=json.loads(fenced_match.group(1)), strategy="fenced"
            )
        except (json.JSONDecodeError, ValueError) as exc:
            return ExtractionResult(ok=False, strategy="fenced", error=str(exc))

    brace_match = _BRACE_SPAN_RE.search(raw_text)
    if brace_match:
        try:
            return ExtractionResult(
                ok=True, value=json.loads(brace_match.group(0)), strategy="brace_span"
            )
        except (json.JSONDecodeError, ValueError) as exc:
            return ExtractionResult(ok=False, strategy="brace_span", error=str(exc))

    return ExtractionResult(ok=False, strategy=None, error="no JSON object found in text")


__all__ = ["ExtractionResult", "extract_json"]
