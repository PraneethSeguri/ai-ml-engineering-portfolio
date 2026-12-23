"""Turns a `RegisteredVersion`'s stored *config* into a real, usable object
or function. The registry itself (`registry.py`) deliberately stores plain,
inert data (a dict of constructor kwargs, or a tuple of words) rather than
live, stateful objects -- building a fresh instance on every `resolve()`
avoids two versions of a component accidentally sharing (and silently
mutating) the same underlying object, and keeps what's stored in the
registry trivially inspectable/serializable (see `component_versions.py`'s
`describe_registry()`).
"""
from __future__ import annotations

import re
from collections.abc import Callable

from registry import ModelVersionRegistry
from registry_access import ExtractiveAnswerGenerator, task_decomposer

ANSWER_GENERATOR_COMPONENT = "answer_generator"
DECOMPOSER_OPENERS_COMPONENT = "decomposer_openers_prompt"


def build_answer_generator(
    registry: ModelVersionRegistry, version: str | None = None
) -> ExtractiveAnswerGenerator:
    """Resolve `ANSWER_GENERATOR_COMPONENT` to a config dict
    (`{"max_sentences": int, "min_similarity": float}`) and build a fresh
    Milestone 8 `ExtractiveAnswerGenerator` from it -- the real backend
    Milestone 19's RAG pipeline (and every agent since) answers questions
    with.
    """
    config = registry.get(ANSWER_GENERATOR_COMPONENT, version)
    return ExtractiveAnswerGenerator(**config)


def _build_and_opener_regex(openers: tuple[str, ...]) -> re.Pattern[str]:
    """Rebuilds exactly Milestone 36's own `_AND_OPENER_SPLIT_RE` pattern
    shape, parameterized by `openers` instead of the hardcoded
    `_REQUEST_OPENERS` tuple -- this is the one piece of the decomposer this
    milestone needs to make swappable, since the word list is the
    configurable "prompt" being versioned."""
    joined = "|".join(re.escape(w) for w in openers)
    return re.compile(r"\s+and\s+(?=(?:" + joined + r")\b)", re.IGNORECASE)


def build_decomposer(
    registry: ModelVersionRegistry, version: str | None = None
) -> Callable[[str], list[str]]:
    """Resolve `DECOMPOSER_OPENERS_COMPONENT` to a tuple of opener words and
    return a `decompose(message) -> list[str]` function that reuses
    Milestone 36's own strategies 1-5 (`task_decomposer`'s private
    `_split_numbered_list`/`_split_on` plus its four compiled, non-versioned
    regexes) completely unchanged, and only rebuilds strategy 6's regex from
    the resolved opener word list. Strategies 1-5 never depend on the
    openers list at all, so registering a new openers version changes
    behavior *only* for messages that strategies 1-5 don't already split --
    exactly Milestone 36's own "pick the first strategy that fires, don't
    chain them" design, preserved unchanged.
    """
    openers = registry.get(DECOMPOSER_OPENERS_COMPONENT, version)
    and_opener_re = _build_and_opener_regex(openers)

    strategies: tuple[Callable[[str], list[str] | None], ...] = (
        task_decomposer._split_numbered_list,
        lambda m: task_decomposer._split_on(task_decomposer._SEMICOLON_SPLIT_RE, m),
        lambda m: task_decomposer._split_on(task_decomposer._QUESTION_SENTENCE_SPLIT_RE, m),
        lambda m: task_decomposer._split_on(task_decomposer._THEN_SPLIT_RE, m),
        lambda m: task_decomposer._split_on(task_decomposer._ALSO_SPLIT_RE, m),
        lambda m: task_decomposer._split_on(and_opener_re, m),
    )

    def decompose(message: str) -> list[str]:
        stripped = message.strip()
        if not stripped:
            return [stripped]
        for strategy in strategies:
            segments = strategy(stripped)
            if segments is not None and len(segments) >= 2:
                return segments
        return [stripped]

    return decompose
