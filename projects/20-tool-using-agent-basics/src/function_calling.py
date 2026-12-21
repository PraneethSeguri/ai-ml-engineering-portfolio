"""Milestone 31: the "does this need a tool, and with what arguments?" step.

**Toolchain finding, checked directly, same discipline as every prior
substitution in this repo (Milestones 3/8/18/21/22/26/27):**

    $ python3 -c "import openai"      -> ModuleNotFoundError
    $ python3 -c "import anthropic"   -> ModuleNotFoundError
    $ curl https://api.openai.com     -> agent-proxy: connect_rejected
    $ curl https://api.anthropic.com  -> agent-proxy: connect_rejected

No hosted LLM client is installed and this account's network allowlist
actively rejects a real connection attempt to either hosted API (verified,
not assumed). A real tool-calling agent delegates exactly this step --
"read the user's message, the tool specs, and decide whether/how to call a
tool" -- to a hosted LLM's own structured function-calling output. With no
LLM reachable, this module is a real, deterministic, from-scratch stand-in
for that one step, built the same honest way Milestone 22's
`structured_llm.py` stood in for "an LLM following a prompt": not a toy,
but explicitly scoped and limited, with its real decision boundary (what it
gets right and what it gets wrong) measured and reported in this project's
README rather than oversold as general-purpose NLU.

**What it actually does (keyword/regex-based intent + slot extraction,
not a trained classifier):**
  1. Decide *whether* a tool call is needed at all: a message is routed to
     a tool only if it looks like a genuine knowledge question (contains a
     question mark, or opens with a wh-word/"explain"/"tell me about", AND
     mentions at least one of this corpus's known topic keywords sourced
     directly from Milestone 16's real indexed document titles -- not a
     hand-maintained duplicate list, so a corpus change can't silently
     desync this routing logic from what's actually indexed). Small talk
     ("hello", "thanks", "what's your name?") is answered directly, with
     no tool call -- a single-tool agent that calls its one tool for
     *every* message isn't actually deciding anything.
  2. If a tool call is needed, extract its arguments as a real structured
     `{"name": ..., "arguments": {...}}` object -- the same shape a real
     OpenAI/Anthropic tool-call response takes -- by reading the tool's own
     `ToolSpec.parameters` (not a second, hand-duplicated argument list):
     the question is the user's message with any explicit "n_results"
     phrasing stripped out, and `n_results` is extracted from a small set
     of real natural-language patterns ("top 5 sources", "using 2 results",
     a bare "5 sources"). An extraction failure (an out-of-schema or
     unparseable value) is still passed through as a raw argument rather
     than silently dropped, so the tool's own `ToolSpec.validate_arguments`
     (not this module) is the single place argument validity is enforced
     -- this module's job is extraction, not validation, matching how a
     real LLM's function-calling output is itself just unvalidated JSON
     until the calling code validates it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from tools import ToolSpec

_WH_OPENERS = ("what", "who", "why", "when", "where", "which", "how")
_QUESTION_PHRASES = ("explain", "tell me about", "define", "describe")

# A small number of result-count phrasings a real user might actually type.
# Order matters: more specific patterns are tried first.
_N_RESULTS_PATTERNS = (
    re.compile(r"\btop\s+(?P<n>\d+)\s+sources?\b", re.IGNORECASE),
    re.compile(r"\busing\s+(?P<n>\d+)\s+(?:sources?|results?)\b", re.IGNORECASE),
    re.compile(r"\b(?P<n>\d+)\s+sources?\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class FunctionCall:
    """A real, structured tool-call decision -- the function-calling output
    this module exists to produce, in the same `{name, arguments}` shape a
    real hosted LLM's tool-calling response takes."""

    name: str
    arguments: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "arguments": self.arguments}


@dataclass(frozen=True)
class DirectReply:
    """The agent should answer directly -- no tool call needed."""

    text: str


def _extract_n_results(message: str) -> int | None:
    for pattern in _N_RESULTS_PATTERNS:
        match = pattern.search(message)
        if match:
            return int(match.group("n"))
    return None


def _strip_n_results_phrase(message: str) -> str:
    cleaned = message
    for pattern in _N_RESULTS_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    # Collapse whitespace left behind by the removal.
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def _looks_like_a_question(message: str) -> bool:
    stripped = message.strip()
    if not stripped:
        return False
    if "?" in stripped:
        return True
    lowered = stripped.lower()
    if lowered.startswith(_WH_OPENERS):
        return True
    return any(lowered.startswith(phrase) for phrase in _QUESTION_PHRASES)


def _singular_variant(keyword: str) -> str | None:
    """A simple, deliberately narrow singular form of a plural keyword
    (`"embeddings"` -> `"embedding"`), or `None` if `keyword` doesn't look
    like a plain plural. This is not a real stemmer -- it only strips one
    trailing "s" off a keyword at least 4 characters long, which is exactly
    enough to catch the real, documented gap this fixes (a corpus document
    titled e.g. "Embeddings" derives the keyword `"embeddings"`, but a real
    user question singular-izes it: "What is a text *embedding*?"), without
    reaching for a dependency or risking stripping a meaningful trailing "s"
    off a short keyword (e.g. "rag", len 3, is excluded by the length
    check).
    """
    if len(keyword) > 3 and keyword.endswith("s"):
        return keyword[:-1]
    return None


def _mentions_known_topic(message: str, known_topic_keywords: frozenset[str]) -> bool:
    """True if `message` contains one of `known_topic_keywords`, matching
    either the keyword exactly as derived from the corpus or its singular
    form (see `_singular_variant`) -- a real, documented gap this closes:
    without it, a corpus-derived plural keyword like `"embeddings"` never
    matched a genuinely in-domain singular question like "What is a text
    embedding?", silently sending it to `DirectReply` instead of the real
    RAG tool. Found by Milestone 35's dedicated end-to-end routing tests
    run against the full, real in-domain query set -- no earlier milestone
    happened to test routing with a singular-form embedding question.
    """
    lowered = message.lower()
    for keyword in known_topic_keywords:
        if keyword in lowered:
            return True
        singular = _singular_variant(keyword)
        if singular is not None and singular in lowered:
            return True
    return False


class FunctionCallPlanner:
    """Plans whether/how to call `tool_spec` for a given user message.

    `known_topic_keywords` is derived from the real indexed corpus (see
    `scripts/derive_topic_keywords.py` / the demo script), not hand-typed,
    so routing can't silently drift from what the knowledge base actually
    covers.
    """

    def __init__(self, tool_spec: ToolSpec, known_topic_keywords: frozenset[str]) -> None:
        self._tool_spec = tool_spec
        self._known_topic_keywords = known_topic_keywords

    def plan(self, message: str) -> FunctionCall | DirectReply:
        if not message or not message.strip():
            return DirectReply(text="I didn't receive a question -- could you say that again?")

        if _looks_like_a_question(message) and _mentions_known_topic(
            message, self._known_topic_keywords
        ):
            question = _strip_n_results_phrase(message)
            arguments: dict[str, Any] = {"question": question}
            n_results = _extract_n_results(message)
            if n_results is not None:
                arguments["n_results"] = n_results
            return FunctionCall(name=self._tool_spec.name, arguments=arguments)

        if _looks_like_a_question(message):
            # A real question, but not about anything this corpus indexes --
            # answering directly (and honestly) is the right call, not a
            # tool call that would just surface the guardrail-style "out of
            # domain" problem Milestone 29 already solved *inside* the RAG
            # pipeline itself. A single-tool agent should not call a tool it
            # already has good reason to expect won't help.
            return DirectReply(
                text=(
                    "That doesn't look like something my knowledge base "
                    "(machine learning / RAG topics) covers, so I can't look "
                    "that up for you."
                )
            )

        return DirectReply(
            text=(
                "Hi! I can answer questions about the indexed machine-learning "
                "knowledge base (RAG, embeddings, overfitting, vector "
                "databases, and related topics) -- ask me anything about those."
            )
        )
