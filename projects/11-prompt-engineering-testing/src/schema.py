"""Milestone 22: a small, real JSON-Schema-*shaped* contract for "structured
LLM output" -- the thing this milestone's test suite actually checks across
prompt variants.

This is deliberately a hand-rolled validator, not `jsonschema` (confirmed
below, same substitution discipline as every prior milestone in this repo):

    $ python3 -c "import jsonschema"
    ModuleNotFoundError: No module named 'jsonschema'
    $ pip install jsonschema
    ERROR: pypi.org cannot be resolved (no network access, same constraint
    as every prior milestone's substitutions -- Milestones 3, 5, 8-11,
    13-14, 16-18, 21)

The contract models what a real "structured RAG answer" endpoint would
actually require from an LLM's JSON output -- the kind of thing a real
prompt-engineering test suite checks in CI before an LLM call is trusted by
a downstream service:

- required fields are present (``question``, ``answer``, ``sources``,
  ``confidence``, ``grounded``) -- a response missing any of these would
  break a real caller expecting this shape;
- each field's *type* matches (``sources`` must be a list of strings, not a
  single string -- a real, common LLM mistake);
- ``confidence`` is numeric and in the real probability range ``[0, 1]``
  (not, say, "0.95%" as a string, or 95 meaning 95%);
- a **cross-field** business rule a pure type-checker can't express on its
  own: if ``grounded`` is ``True`` the model is claiming its answer is
  backed by retrieved evidence, so ``sources`` must be non-empty -- a
  grounded answer citing zero sources is a real, meaningful contract
  violation, not just a type mismatch.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ValidationResult:
    """The result of validating one parsed LLM output against the schema."""

    valid: bool
    errors: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.valid


# The real field -> expected-Python-type contract for a structured RAG
# answer. `bool` is checked separately from `(int, float)` below because in
# Python `bool` is a subclass of `int` -- naively allowing `(int, float)`
# for `confidence` would silently accept `True`/`False` as a confidence
# score, which is a real, easy-to-miss validator bug this project's own
# tests pin down with a dedicated regression case.
REQUIRED_FIELDS: dict[str, type | tuple[type, ...]] = {
    "question": str,
    "answer": str,
    "sources": list,
    "confidence": (int, float),
    "grounded": bool,
}


def validate_structured_answer(obj: Any) -> ValidationResult:
    """Validate a parsed (already-``json.loads``-ed) object against the
    structured-RAG-answer contract described in this module's docstring.

    Collects *every* violation found rather than stopping at the first, so
    a caller (or this project's own tests) can see the full, real list of
    what's wrong with one malformed output in one pass.
    """
    errors: list[str] = []

    if not isinstance(obj, dict):
        return ValidationResult(valid=False, errors=[f"top-level value must be an object, got {type(obj).__name__}"])

    for field_name, expected_type in REQUIRED_FIELDS.items():
        if field_name not in obj:
            errors.append(f"missing required field: '{field_name}'")
            continue
        value = obj[field_name]
        if field_name == "confidence":
            # bool is a subclass of int/float in Python -- reject it
            # explicitly so True/False can never pass as a confidence score.
            if isinstance(value, bool) or not isinstance(value, expected_type):
                errors.append(
                    f"field 'confidence' must be a number, got {type(value).__name__}"
                )
            continue
        if field_name == "grounded":
            if not isinstance(value, bool):
                errors.append(f"field 'grounded' must be a bool, got {type(value).__name__}")
            continue
        if not isinstance(value, expected_type):
            type_name = getattr(expected_type, "__name__", str(expected_type))
            errors.append(f"field '{field_name}' must be a {type_name}, got {type(value).__name__}")

    if "answer" in obj and isinstance(obj["answer"], str) and not obj["answer"].strip():
        errors.append("field 'answer' must not be blank")

    if "sources" in obj and isinstance(obj["sources"], list):
        if not all(isinstance(s, str) for s in obj["sources"]):
            errors.append("field 'sources' must be a list of strings")

    if "confidence" in obj and isinstance(obj["confidence"], (int, float)) and not isinstance(
        obj["confidence"], bool
    ):
        if not (0.0 <= float(obj["confidence"]) <= 1.0):
            errors.append(f"field 'confidence' must be in [0, 1], got {obj['confidence']}")

    # Cross-field business rule: a grounded answer must cite at least one
    # source. Only checked when both fields independently passed their own
    # type checks, so one malformed field doesn't produce a confusing
    # second, derived error on top of the real one.
    if (
        "grounded" in obj
        and isinstance(obj["grounded"], bool)
        and "sources" in obj
        and isinstance(obj["sources"], list)
    ):
        if obj["grounded"] is True and len(obj["sources"]) == 0:
            errors.append("field 'grounded' is True but 'sources' is empty")

    return ValidationResult(valid=not errors, errors=errors)


__all__ = ["REQUIRED_FIELDS", "ValidationResult", "validate_structured_answer"]
