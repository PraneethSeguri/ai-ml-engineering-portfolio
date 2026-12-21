"""Milestone 36: task decomposition -- the real, new piece this milestone
asks for. Every agent since Milestone 31 answers exactly one request per
call: the planner looks at the whole message, picks at most one tool (or a
`DirectReply`), and that's the turn. Nothing before this milestone ever
asked "does this *one* message actually contain more than one request?"

`decompose_into_subtasks()` is a deterministic, rule-based splitter (same
documented toolchain constraint as every planner since Milestone 31: no
hosted LLM is installed or reachable in this environment, so "decide where
one request ends and the next begins" is a real pattern-matching problem
solved with regexes and tested boundary cases, not a model call). It does
**not** try to understand the sentence; it looks for a small, closed set of
explicit signals a real multi-step request tends to use, in priority order
from "practically never a false positive" down to "best-effort, documented
limitation":

1. **An explicit numbered list** ("1. ... 2. ... 3. ..."). The strongest,
   least ambiguous signal -- nobody numbers a list by accident.
2. **Semicolons.** A semicolon almost always separates two independent
   clauses in ordinary English punctuation.
3. **Multiple sentences, each ending in "?".** "What is X? What is Y?" is
   unambiguously two questions.
4. **An explicit sequencing word** ("then", "and then") -- "do A, then do
   B" is an explicit instruction to treat these as separate, ordered steps.
5. **"also"** -- a common explicit marker for "one more, separate thing."
6. **"and" immediately followed by a new question/request opener**
   (what/how/why/compute/calculate/...) -- the weakest, most
   heuristic signal, and the one most likely to have false positives/
   negatives (see the module-level limitations list below). It only fires
   when the word right after "and" looks like the start of a *new*
   request, specifically so "salt and pepper" or "rock and roll" are left
   alone (neither "pepper" nor "roll" is a request-opener).

Only the **first** strategy (in the priority order above) that actually
splits the message into two or more non-trivial segments is used -- this
is deliberately a "pick one, don't chain them" design. Chaining every
strategy in sequence would let a weak, low-confidence strategy re-split
pieces an earlier, stronger strategy already produced, with no way to tell
after the fact which split was trustworthy. If no strategy fires, the
message is returned unchanged as a single one-item list, which keeps this
decomposer a strict superset of every prior milestone's single-turn
behavior (see `planning_agent.py`'s single-subtask pass-through).

**Known, documented limitations** (same honesty discipline as every prior
milestone's README):
- Strategy 6 ("and" + request-opener) will still miss a genuine second
  request that doesn't start with one of the listed opener words (e.g.
  "What is RAG and vector databases in general?" is one grammatical
  question, correctly *not* split -- but "What is RAG and summarize
  chunking" also isn't split, because "summarize" isn't in the opener
  list; this is a real, acknowledged recall gap, not silently assumed
  solved).
- Strategies 4/5 ("then"/"also") split on the bare word (as long as both
  sides are non-trivial and there's trailing text after it) with no
  deeper grammar check, so a message that happens to use "then" or "also"
  in a single-request sense (e.g. "Please also check the weather") can
  still be mis-split. This is a real, documented false-positive risk this
  decomposer accepts rather than hides -- see
  `tests/test_task_decomposer.py::TestThenAndAlsoSplit::
  test_known_limitation_also_can_false_positive_mid_sentence`, which pins
  the current (imperfect) behavior rather than silently passing over it.
  A sentence-*final* "then" (no trailing whitespace after it, e.g. "What
  should I do then?") is safe by construction, since both patterns require
  trailing whitespace after the word.
"""
from __future__ import annotations

import re

# Strategy 1: a numbered-list marker. Requires the character right after
# the marker's trailing whitespace to be a *letter*, specifically so a
# decimal number inside an arithmetic expression ("2.5 * 4") is never
# mistaken for list marker "2." followed by item text "5 * 4" -- a decimal
# point is always followed by a digit, never a letter, so this one
# constraint rules out that entire false-positive class for free.
_NUMBERED_MARKER_RE = re.compile(r"(?:^|(?<=\s))(\d{1,2})[.)]\s+(?=[A-Za-z])")

_SEMICOLON_SPLIT_RE = re.compile(r"\s*;\s*")
_QUESTION_SENTENCE_SPLIT_RE = re.compile(r"(?<=\?)\s+(?=\S)")
_THEN_SPLIT_RE = re.compile(r"\s+(?:and\s+)?then\s+", re.IGNORECASE)
_ALSO_SPLIT_RE = re.compile(r"\s+(?:and\s+)?also\s+", re.IGNORECASE)

# The closed set of words that, immediately after "and", mark the start of
# what looks like a new, separate request rather than a continuation of the
# same noun phrase ("salt and pepper", "rock and roll", "quick and easy").
_REQUEST_OPENERS = (
    "what",
    "how",
    "why",
    "when",
    "where",
    "which",
    "who",
    "whose",
    "is",
    "are",
    "can",
    "could",
    "does",
    "do",
    "would",
    "should",
    "compute",
    "calculate",
    "evaluate",
    "solve",
    "find",
    "tell me",
    "please",
)
_AND_OPENER_SPLIT_RE = re.compile(
    r"\s+and\s+(?=(?:" + "|".join(re.escape(w) for w in _REQUEST_OPENERS) + r")\b)",
    re.IGNORECASE,
)

_MIN_SEGMENT_LENGTH = 3


def _clean_segments(raw_segments: list[str]) -> list[str]:
    segments = [s.strip(" .,;") for s in raw_segments]
    return [s for s in segments if len(s) >= _MIN_SEGMENT_LENGTH and any(c.isalnum() for c in s)]


def _split_numbered_list(message: str) -> list[str] | None:
    matches = list(_NUMBERED_MARKER_RE.finditer(message))
    if len(matches) < 2:
        return None
    numbers = [int(m.group(1)) for m in matches]
    if numbers != list(range(1, len(numbers) + 1)):
        return None  # not a real sequential list (e.g. "1. ... 3. ...")
    segments = []
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(message)
        segments.append(message[start:end])
    return _clean_segments(segments)


def _split_on(pattern: re.Pattern[str], message: str) -> list[str] | None:
    pieces = pattern.split(message)
    if len(pieces) < 2:
        return None
    return _clean_segments(pieces)


_STRATEGIES = (
    _split_numbered_list,
    lambda m: _split_on(_SEMICOLON_SPLIT_RE, m),
    lambda m: _split_on(_QUESTION_SENTENCE_SPLIT_RE, m),
    lambda m: _split_on(_THEN_SPLIT_RE, m),
    lambda m: _split_on(_ALSO_SPLIT_RE, m),
    lambda m: _split_on(_AND_OPENER_SPLIT_RE, m),
)


def decompose_into_subtasks(message: str) -> list[str]:
    """Split `message` into an ordered list of independently-answerable
    sub-task strings, trying each strategy in `_STRATEGIES` in priority
    order and using the first one that yields 2+ non-trivial segments.
    Returns `[message.strip()]` unchanged (a single-item list) if no
    strategy fires or `message` is empty/whitespace, so a caller never has
    to special-case "no decomposition happened" separately from "there was
    only ever one task."
    """
    stripped = message.strip()
    if not stripped:
        return [stripped]
    for strategy in _STRATEGIES:
        segments = strategy(stripped)
        if segments is not None and len(segments) >= 2:
            return segments
    return [stripped]


def is_multi_step(message: str) -> bool:
    """Convenience predicate: would `decompose_into_subtasks` split this
    message into more than one sub-task?"""
    return len(decompose_into_subtasks(message)) > 1
