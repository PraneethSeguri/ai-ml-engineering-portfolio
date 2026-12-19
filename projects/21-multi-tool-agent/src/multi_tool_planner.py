"""Milestone 32: `MultiToolPlanner` -- the real tool-*selection* logic a
multi-tool agent needs that a single-tool agent (Milestone 31) never did.

Milestone 31's `FunctionCallPlanner` only ever had one binary decision:
"does this message need my one tool, or not?" With two tools whose domains
genuinely don't overlap (`query_knowledge_base` for ML knowledge questions,
`calculate` for arithmetic), this module adds the real decision a
multi-tool agent exists to make: *which* tool, if either, actually fits this
message. That decision -- not just "can I technically call a tool" -- is
what `tests/test_multi_tool_planner.py` exercises directly, including cases
designed to tell the two domains apart (a math question that happens to
mention no ML keyword, an ML question that happens to contain a bare digit
with no operator, and a message with no router match for either tool).

Same documented toolchain constraint as Milestone 31 (re-verified, not
assumed stale -- see `README.md`): no hosted LLM client is installed or
reachable, so this is a real, deterministic extraction/routing layer, not a
model. It is still a genuine extension of Milestone 31's design, not a
rewrite: `_looks_like_a_question`/`_mentions_known_topic`/the `n_results`
extraction patterns are reused by delegating to Milestone 31's own
`function_calling` module (imported, not copied), and this module adds only
the new piece Milestone 31 never needed -- deciding *between* multiple
tools, with the math-detection logic that makes a second, genuinely
different tool possible.

**Routing priority (deliberately designed and tested, not incidental):**
A message is checked for a valid arithmetic expression *first*. An
arithmetic expression (digits + a real operator, parsed successfully by
Python's own `ast.parse`) is an unambiguous, low-false-positive signal --
ordinary English prose essentially never parses as one by accident, so
finding one is trusted outright even without a question mark (e.g. "Compute
5 + 3" has no "?"). Only if no arithmetic expression is found does this
planner fall back to Milestone 31's question-looks-like-an-ML-question
check. This ordering is a real, tested design decision -- see
`test_message_with_both_a_math_expression_and_a_topic_keyword_prefers_calculator`.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any

# `function_calling` (Milestone 31's module) lives in that project's own
# `src/` directory, not this one -- `tool_access.py` normally puts it on
# `sys.path` as an import side effect, but importing `tool_access` and
# `function_calling` in the same import block (in either order) is exactly
# what trips `ruff`'s import-sorter into wanting to merge/reorder them,
# which would silently break the side-effect ordering this needs. Doing the
# one-line `sys.path` insert directly here (the same convention
# `tests/conftest.py` already uses) sidesteps that without a `noqa`.
_M20_SRC = Path(__file__).resolve().parents[2] / "20-tool-using-agent-basics" / "src"
if str(_M20_SRC) not in sys.path:
    sys.path.insert(0, str(_M20_SRC))

from function_calling import (  # noqa: E402
    _extract_n_results,
    _looks_like_a_question,
    _mentions_known_topic,
    _strip_n_results_phrase,
)
from tool_access import DirectReply, FunctionCall, ToolSpec  # noqa: E402

# The character class a candidate arithmetic expression is extracted from.
# Deliberately narrow (digits, a decimal point, the arithmetic operator
# symbols, parentheses, whitespace) so an ordinary English sentence's letters
# always break a candidate match at a word boundary -- this is pure
# *extraction* (find a span of the message worth trying to parse), not the
# actual safety boundary, which is `calculator_tool.py`'s AST-walk; a string
# this regex lets through can still be syntactically invalid or unsafe, and
# that's fine, because `_find_arithmetic_expression` below re-validates with
# a real `ast.parse` before ever trusting a candidate.
_ARITHMETIC_CHAR_CLASS_RE = re.compile(r"[0-9.+\-*/%()\s]+")
_HAS_DIGIT_RE = re.compile(r"\d")
_HAS_OPERATOR_RE = re.compile(r"[+\-*/%]")


def _find_arithmetic_expression(message: str) -> str | None:
    """Return the longest contiguous span of `message` that both looks like
    arithmetic (has a digit and an operator) and genuinely parses as a valid
    Python expression, or `None` if no such span exists.

    A known, documented limitation (same honesty discipline as Milestone
    31's stray-punctuation note): a word splitting two numbers apart, as in
    "10% of 50" or "what is 3 plus 4", breaks the match into two shorter
    candidates (`"10%"` and `"50"`) that each individually fail the
    digit-and-operator check, so this extractor only catches symbolic
    arithmetic ("10% of 50" -> no match; "10 + 50" or "(10+50)" -> match),
    not arithmetic spelled out in English words. See `README.md`.
    """
    candidates = [c.strip() for c in _ARITHMETIC_CHAR_CLASS_RE.findall(message)]
    # Longest candidate first, so a fuller expression like "(3 + 4) * 2" is
    # preferred over a shorter sub-span like "4) * 2" that happens to also
    # parse if both were somehow present as separate candidates.
    candidates.sort(key=len, reverse=True)
    for candidate in candidates:
        if not candidate:
            continue
        if not _HAS_DIGIT_RE.search(candidate):
            continue
        if not _HAS_OPERATOR_RE.search(candidate):
            continue  # a bare number ("Using 2 sources") is not "a calculation"
        try:
            ast.parse(candidate, mode="eval")
        except SyntaxError:
            continue
        return candidate
    return None


class MultiToolPlanner:
    """Plans whether/how to call one of `tool_specs` for a given user
    message. `tool_specs` is keyed by tool name so this planner stays
    genuinely tool-agnostic beyond the two routing rules it knows about
    (arithmetic -> `calculate`, ML-topic question -> `query_knowledge_base`)
    -- adding a third tool with its own routing rule (Milestone 33's
    LangGraph project is expected to add more explicit state) would extend
    `route()`'s own if/elif chain, not this class's shape.
    """

    CALCULATE_TOOL_NAME = "calculate"
    RAG_TOOL_NAME = "query_knowledge_base"

    def __init__(
        self, tool_specs: dict[str, ToolSpec], known_topic_keywords: frozenset[str]
    ) -> None:
        missing = {self.CALCULATE_TOOL_NAME, self.RAG_TOOL_NAME} - set(tool_specs)
        if missing:
            raise ValueError(f"MultiToolPlanner requires tool spec(s) for: {sorted(missing)}")
        self._tool_specs = tool_specs
        self._known_topic_keywords = known_topic_keywords

    def plan(self, message: str) -> FunctionCall | DirectReply:
        if not message or not message.strip():
            return DirectReply(text="I didn't receive a message -- could you say that again?")

        arithmetic_expression = _find_arithmetic_expression(message)
        if arithmetic_expression is not None:
            return FunctionCall(
                name=self.CALCULATE_TOOL_NAME,
                arguments={"expression": arithmetic_expression},
            )

        if _looks_like_a_question(message) and _mentions_known_topic(
            message, self._known_topic_keywords
        ):
            question = _strip_n_results_phrase(message)
            arguments: dict[str, Any] = {"question": question}
            n_results = _extract_n_results(message)
            if n_results is not None:
                arguments["n_results"] = n_results
            return FunctionCall(name=self.RAG_TOOL_NAME, arguments=arguments)

        if _looks_like_a_question(message):
            return DirectReply(
                text=(
                    "That doesn't look like something either of my tools can "
                    "help with -- I can look up machine-learning knowledge-base "
                    "questions or evaluate arithmetic expressions."
                )
            )

        return DirectReply(
            text=(
                "Hi! I can answer questions about the indexed machine-learning "
                "knowledge base, or evaluate arithmetic expressions -- ask me "
                "anything in either of those areas."
            )
        )
