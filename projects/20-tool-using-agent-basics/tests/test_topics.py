"""Tests for `derive_topic_keywords()` -- it must stay derived from the
real indexed corpus's titles, not a hand-typed list that could drift."""
from __future__ import annotations

from topics import derive_topic_keywords


def test_known_topics_include_expected_corpus_keywords() -> None:
    keywords = derive_topic_keywords()
    # These come straight from the real Milestone 16 built-in corpus's
    # document titles (see projects/06-document-ingestion-chunking/data/
    # corpus.py): "What is Overfitting", "Embeddings in Plain Language",
    # "Retrieval-Augmented Generation (RAG)", "Why Chunk Documents at All",
    # "Train/Validation/Test Splits".
    for expected in ("overfitting", "embeddings", "retrieval", "augmented", "generation", "rag"):
        assert expected in keywords


def test_stopwords_are_excluded() -> None:
    keywords = derive_topic_keywords()
    for stopword in ("what", "is", "at", "all", "in"):
        assert stopword not in keywords


def test_returns_a_frozenset_of_lowercase_strings() -> None:
    keywords = derive_topic_keywords()
    assert isinstance(keywords, frozenset)
    assert all(k == k.lower() for k in keywords)


def test_result_is_stable_across_calls() -> None:
    assert derive_topic_keywords() == derive_topic_keywords()
