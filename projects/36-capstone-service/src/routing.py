"""Milestone 47: the new 3-way route decision the Milestone 46 design doc's
build plan calls for -- "a `route` node (keyword/intent-based dispatch to
RAG tool vs. diagnosis tool vs. calculator vs. plain conversation) ... this
extends the same `plan()`-style priority logic to 3 heterogeneous tools,
one of which (diagnosis) needs *structured numeric* input, not free text --
a genuinely new input-shape problem."

No real tool is wired in yet (that's Milestones 48-50) -- this module only
decides *which branch* a message should take through `capstone_graph.py`'s
`route` node. The four possible outcomes are:

  - ``"calculate"``        -- a valid arithmetic expression was found.
  - ``"diagnosis_request"``-- a non-question message that both uses a
                              diagnosis/classification action verb
                              ("classify", "diagnose", "predict") *and*
                              either mentions a clinical-sample noun
                              ("patient", "tumor", "sample") or carries a
                              structured numeric feature payload
                              (``key=value`` pairs, e.g.
                              ``radius_mean=14.2``).
  - ``"research_question"``-- anything else that looks like a genuine
                              question (reusing Milestone 31's
                              `_looks_like_a_question`).
  - ``"chitchat"``          -- the fallback: neither arithmetic, a
                              diagnosis request, nor a question.

**Routing priority, deliberately designed and tested (same discipline
Milestone 32's `multi_tool_planner.py` docstring used for its own 2-way
priority rule):**

1. **Arithmetic first.** Same precedent as Milestone 32: an expression
   that parses as valid Python arithmetic is an unambiguous, low-false-
   positive signal, so it's trusted outright even over a message that also
   happens to contain clinical-domain words (e.g. "patient's radius is
   14.2 + 1, what's the total?" prefers `calculate`, matching Milestone
   32's own `test_message_with_both_a_math_expression_and_a_topic_keyword_
   prefers_calculator` precedent extended to a third tool).
2. **Diagnosis request next, but only for a non-question, action-verb
   message.** This is the one genuinely new decision boundary this project
   adds: a message that merely *mentions* the clinical domain in question
   form (e.g. "What does a high mean radius mean for a tumor?") is
   deliberately **not** routed to `diagnosis_request` -- it has no
   `classify`/`diagnose`/`predict` action verb, and it *is* a question, so
   it falls through to `research_question` instead. This is the exact
   adversarial case the Milestone 46 design doc flagged in advance under
   "Routing ambiguity" and is pinned by a dedicated regression test in
   `tests/test_routing.py` so it can't silently regress once Milestone 48
   wires in a real RAG tool here.
3. **Research question third.** Any remaining message that looks like a
   genuine question (reusing `_looks_like_a_question` unchanged) --
   including a question that happens to use a diagnosis verb
   informationally ("How do doctors diagnose breast cancer?" is a
   question, so it routes here, not to `diagnosis_request`, even though
   "diagnose" is one of the action verbs checked above -- a second,
   narrower regression test for the same ambiguity class).
4. **Chitchat, the fallback.** Anything matching none of the above (a
   greeting, thanks, small talk).
"""
from __future__ import annotations

import re

from capstone_access import find_arithmetic_expression, looks_like_a_question

CALCULATE_ROUTE = "calculate"
DIAGNOSIS_ROUTE = "diagnosis_request"
RESEARCH_ROUTE = "research_question"
CHITCHAT_ROUTE = "chitchat"

ALL_ROUTES = frozenset({CALCULATE_ROUTE, DIAGNOSIS_ROUTE, RESEARCH_ROUTE, CHITCHAT_ROUTE})

# Deliberately narrow and explicit (not a general verb list) -- a message
# needs one of these to even be *eligible* for the diagnosis route, exactly
# the same narrow-extraction-then-validate discipline Milestone 32's
# `_find_arithmetic_expression` docstring already uses for its own char
# class.
_DIAGNOSIS_ACTION_VERB_RE = re.compile(r"\b(classify|diagnose|predict)\b", re.IGNORECASE)
_CLINICAL_SAMPLE_NOUN_RE = re.compile(r"\b(patient|tumor|sample)\b", re.IGNORECASE)
# A structured `key=value` feature payload, e.g. "radius_mean=14.2" or
# "texture_mean = 20.1" -- the demo convention Milestone 50's design doc
# risk entry calls for, checked here only as a *routing* signal (Milestone
# 50's `DiagnosisTool` will do real parsing/validation of the full payload).
_STRUCTURED_FEATURE_RE = re.compile(r"\b[a-z_]+\s*=\s*-?\d+(\.\d+)?\b", re.IGNORECASE)


def _looks_like_diagnosis_request(message: str) -> bool:
    if looks_like_a_question(message):
        # A question about the clinical domain is informational, not a
        # classification request -- see module docstring, priority rule 2.
        return False
    if not _DIAGNOSIS_ACTION_VERB_RE.search(message):
        return False
    return bool(_CLINICAL_SAMPLE_NOUN_RE.search(message) or _STRUCTURED_FEATURE_RE.search(message))


def classify_route(message: str) -> str:
    """Returns one of `ALL_ROUTES` for `message`. Never raises -- an empty
    or whitespace-only message falls through to `CHITCHAT_ROUTE`, the same
    "no crash on empty input" guarantee Milestone 31/32's planners already
    give their own callers."""
    if not message or not message.strip():
        return CHITCHAT_ROUTE

    if find_arithmetic_expression(message) is not None:
        return CALCULATE_ROUTE

    if _looks_like_diagnosis_request(message):
        return DIAGNOSIS_ROUTE

    if looks_like_a_question(message):
        return RESEARCH_ROUTE

    return CHITCHAT_ROUTE
