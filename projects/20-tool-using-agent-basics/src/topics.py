"""Derives the "known topic keyword" set `function_calling.py` routes on
directly from the real indexed corpus (Milestone 16's `load_builtin_corpus`)
-- never a hand-typed, maintained-by-hand keyword list that could silently
drift out of sync with what the knowledge base actually covers.

A real production agent would derive this from its retriever's actual
vocabulary (Milestone 8's `SentenceEmbedder.vocabulary()`, the same real
mechanism Milestone 29's guardrails already use); this module takes a
simpler, equally-real-but-narrower cut -- the content words of each
document's own `title` -- which is enough for this milestone's actual job
(deciding "does this message plausibly belong to my one tool's domain,"
not reproducing Milestone 29's full guardrail).
"""
from __future__ import annotations

import re

from agent_access import load_builtin_corpus

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
        "is", "it", "of", "on", "or", "the", "to", "what", "why", "all",
        "plain", "language", "do", "does", "this",
    }
)

_WORD_RE = re.compile(r"[a-zA-Z0-9']+")


def derive_topic_keywords() -> frozenset[str]:
    """Return the lowercased, stopword-filtered content words of every
    real indexed document's title, e.g. {"overfitting", "embeddings",
    "retrieval", "augmented", "generation", "rag", "chunk", ...}.
    """
    keywords: set[str] = set()
    for document in load_builtin_corpus():
        for word in _WORD_RE.findall(document.title.lower()):
            if word not in _STOPWORDS and len(word) > 2:
                keywords.add(word)
    return frozenset(keywords)
