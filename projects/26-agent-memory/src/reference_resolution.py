"""Milestone 37: rule-based resolution of a "that"/"it" reference in a
follow-up message into the plain, self-contained message Milestone 36's
unchanged `PlanningAgent` already knows how to route and answer.

**Why resolve into plain text instead of teaching the planner about
memory:** Milestones 31-36's routing (`MultiToolPlanner._find_arithmetic_
expression`, `_mentions_known_topic`) only ever look at the literal text of
one message -- "multiply that by 2" contains no digit-and-operator
contiguous span, so it would never route to `calculate` no matter how smart
the planner's regex got, and "tell me more about that" mentions no known
ML-topic keyword, so it would never route to `query_knowledge_base` either.
Rather than modifying that routing logic (which every earlier milestone's
test suite already pins), this module rewrites the *message itself* --
substituting the actual last numeric value or the actual last question text
-- before handing it to the unchanged planner. A resolved message is
indistinguishable from one the user could have typed directly, which is
exactly why it is safe to hand to a planner that has never heard of
"memory."

**Known, honest limitation (same discipline as every prior milestone):**
this is a small, fixed set of regex patterns for the most common English
phrasings of "do X to the previous result" / "tell me more about the
previous topic" -- not a general anaphora resolver. Phrasings outside this
set (e.g. "what's double that") are not recognized as a reference at all
and pass through unresolved, which is a correctly-scoped limitation for
Milestone 37 ("short-term conversational state ... tested for correct
context carry-over"), not a claim of full natural-language understanding.
"""
from __future__ import annotations

import re

_NUM = r"(-?\d+(?:\.\d+)?)"

# Each pattern's single capture group is the operand supplied by the
# follow-up message itself; `_apply` always evaluates as
# `(last_value) <op> (operand)`, which gives the right answer for every
# pattern below, including the two (subtract/divide-direction-sensitive)
# ones where naive operand-order would be wrong:
#   "subtract 5 from that"  -> last - 5   (NOT 5 - last)
#   "divide that by 4"      -> last / 4   (NOT 4 / last)
_NUMERIC_REFERENCE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"\bmultiply\s+(?:that|it)\s+by\s+{_NUM}\b", re.IGNORECASE), "*"),
    (re.compile(rf"\bdivide\s+(?:that|it)\s+by\s+{_NUM}\b", re.IGNORECASE), "/"),
    (re.compile(rf"\badd\s+{_NUM}\s+to\s+(?:that|it)\b", re.IGNORECASE), "+"),
    (re.compile(rf"\bsubtract\s+{_NUM}\s+from\s+(?:that|it)\b", re.IGNORECASE), "-"),
    (re.compile(rf"\b(?:that|it)\s+plus\s+{_NUM}\b", re.IGNORECASE), "+"),
    (re.compile(rf"\b(?:that|it)\s+minus\s+{_NUM}\b", re.IGNORECASE), "-"),
    (re.compile(rf"\b(?:that|it)\s+times\s+{_NUM}\b", re.IGNORECASE), "*"),
    (re.compile(rf"\b(?:that|it)\s+divided\s+by\s+{_NUM}\b", re.IGNORECASE), "/"),
)

# Used only to decide *whether the user was trying to refer back to a
# previous numeric result at all* (so a missing-context reply can be given
# when there's nothing to resolve against) -- not used for resolution
# itself, which always goes through the precise patterns above.
_REFERENCE_WORD_RE = re.compile(r"\b(?:that|it)\b", re.IGNORECASE)
_NUMERIC_OPERATION_CUE_RE = re.compile(
    r"\b(?:multiply|divide|add|subtract|plus|minus|times|divided)\b", re.IGNORECASE
)

_TOPIC_REFERENCE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:more\s+about|about)\s+(?:that|it)\b", re.IGNORECASE),
    re.compile(r"\belaborate\s+on\s+(?:that|it)\b", re.IGNORECASE),
    re.compile(r"\bexplain\s+(?:that|it)\s+(?:further|more)\b", re.IGNORECASE),
    re.compile(r"^what\s+about\s+(?:that|it)\??$", re.IGNORECASE),
)


def looks_like_numeric_followup(message: str) -> bool:
    """True iff `message` both refers to "that"/"it" and uses one of the
    arithmetic-operation cue words -- i.e. the user is plausibly trying to
    continue a previous calculation, whether or not one of the precise
    patterns below actually matches it."""
    return bool(_REFERENCE_WORD_RE.search(message) and _NUMERIC_OPERATION_CUE_RE.search(message))


def resolve_numeric_reference(message: str, last_value: float | None) -> str | None:
    """Return a plain arithmetic expression (e.g. ``"(8.0) * (2)"``) with
    `message`'s "that"/"it" substituted for `last_value`, or `None` if
    `message` doesn't match one of the known follow-up patterns, or if
    `last_value` is `None` (nothing to resolve against yet)."""
    if last_value is None:
        return None
    for pattern, op in _NUMERIC_REFERENCE_PATTERNS:
        match = pattern.search(message)
        if match is None:
            continue
        operand = match.group(1)
        return f"({last_value}) {op} ({operand})"
    return None


def looks_like_topic_followup(message: str) -> bool:
    """True iff `message` matches one of the known "tell me more about the
    previous topic" phrasings."""
    return any(pattern.search(message) for pattern in _TOPIC_REFERENCE_PATTERNS)


def resolve_topic_reference(message: str, last_topic_question: str | None) -> str | None:
    """Return `last_topic_question` itself (re-asking the same underlying
    knowledge-base question is this project's deliberately simple stand-in
    for "say more about that topic" -- see module docstring) if `message`
    matches a known topic-follow-up phrasing and a previous topic question
    exists, else `None`."""
    if last_topic_question is None:
        return None
    if not looks_like_topic_followup(message):
        return None
    return last_topic_question
