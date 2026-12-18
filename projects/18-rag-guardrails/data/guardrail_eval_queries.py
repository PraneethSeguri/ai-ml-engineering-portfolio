"""Milestone 29's guardrail evaluation set: in-domain queries that the
pipeline *should* answer, paired with out-of-domain queries it *should*
refuse. The in-domain half is Milestone 17's own hand-labeled
`EVAL_QUERIES` (`projects/07-vector-db-chunks/data/eval_queries.py`),
reused unchanged rather than re-written -- those were already written by
reading each corpus document and asking "what question would this document
answer," which is exactly what "in-domain" means here. Re-deriving a
second in-domain set for this milestone would just create a second place
for the labels to drift out of sync with the corpus.

The out-of-domain half is new: everyday questions about topics the
5-document machine-learning/RAG corpus (`projects/06-document-ingestion-
chunking/data/corpus.py`) has no business answering -- cooking, sports,
geography, weather, car maintenance, pop culture, personal finance, and
pure small talk. These are deliberately *not* adversarial prompt-injection
attempts (that is a different, broader safety problem); they are the
literal case the roadmap names: "refuse to answer outside the indexed
corpus." A couple are deliberately picked to reuse common English words
that might coincidentally overlap with corpus vocabulary (e.g. "model" in
a fashion-industry sense, "training" in a sports sense) to stress-test the
vocabulary-overlap guardrail against false "it's a content word match"
positives from homonyms, not just completely unrelated vocabulary.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M07_DATA = _PORTFOLIO_ROOT / "07-vector-db-chunks" / "data"
if str(_M07_DATA) not in sys.path:
    sys.path.insert(0, str(_M07_DATA))

from eval_queries import EVAL_QUERIES  # noqa: E402  # Milestone 17's in-domain set

IN_DOMAIN_QUERIES: list[str] = [q.query for q in EVAL_QUERIES]

OUT_OF_DOMAIN_QUERIES: list[str] = [
    "What is the best recipe for chocolate chip cookies?",
    "Who won the FIFA World Cup in 2018?",
    "What is the capital of France?",
    "How do I change a flat tire on my car?",
    "What is the weather like in Tokyo today?",
    "Can you recommend a good science fiction movie from the 1980s?",
    "How much should I save for retirement every month?",
    "What's a good workout routine for building leg muscle?",
    "How do I train my new puppy to stop barking at the mailman?",
    "What runway model walked the most shows this fashion season?",
    "How many time zones does Russia span?",
    "What's the difference between a violin and a viola?",
    "How do I fix a leaky kitchen faucet?",
    "What ingredients go into a classic margarita cocktail?",
    "Who painted the Mona Lisa and in what century?",
]

__all__ = ["IN_DOMAIN_QUERIES", "OUT_OF_DOMAIN_QUERIES"]
