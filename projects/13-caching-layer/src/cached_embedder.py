"""Milestone 24: caching layer for repeated *embeddings*.

Wraps Milestone 8's `SentenceEmbedder` (imported, not copied -- same
discipline as every prior milestone's reuse of earlier modules) with a
per-sentence cache backed by `SqliteCache`. The real, useful property this
buys a RAG pipeline: if the same sentence/chunk is embedded more than once
(a repeated query, or the same chunk re-indexed after a restart), the
expensive part -- `TfidfVectorizer.transform` + `TruncatedSVD.transform` --
only actually runs once; every later call for that exact sentence is a
dictionary-shaped SQLite lookup instead.

**Why cache per-sentence, not per-call:** `SentenceEmbedder.encode()` takes
a *list* of sentences and returns one array. A naive cache keyed on the
whole input list would only ever hit on an exact repeat of the entire
list, which is a much weaker and less realistic property than "this
specific sentence was embedded before" -- real traffic repeats individual
questions/chunks, not identical batches. So `CachingEmbedder.encode()`
splits its input into already-cached and not-yet-cached sentences, calls
the real underlying embedder *only* on the not-yet-cached subset (in one
batched call, preserving the real embedder's batching behavior), then
reassembles the full result in the caller's original order.

**Why the cache key includes an embedder fingerprint:** a `SentenceEmbedder`
fitted on different corpora, or with a different `n_components`, produces
numerically different vectors for the same sentence text -- Milestone 8's
whole point is that the embedding depends on the fitted TF-IDF vocabulary
and SVD projection, not just the raw string. Caching by sentence text
alone would silently return a *different* embedder's stale vector after a
re-fit. `_fingerprint_embedder()` hashes the embedder's real fitted
vocabulary (`_vectorizer.vocabulary_`) plus `n_components`/`random_state`,
so two embedders fitted on different corpora (or the same corpus at a
different `n_components`) get provably disjoint cache namespaces, verified
directly in `tests/test_cached_embedder.py::test_different_embedders_do_not_share_cache`.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np
from pipeline_access import EmbedderNotFittedError, SentenceEmbedder
from sqlite_cache import SqliteCache


def _fingerprint_embedder(embedder: SentenceEmbedder) -> str:
    if not embedder._is_fitted:  # noqa: SLF001 - this module is embeddings-internal
        raise EmbedderNotFittedError(
            "CachingEmbedder requires an already-fitted SentenceEmbedder"
        )
    vocab_items = sorted(embedder._vectorizer.vocabulary_.items())  # noqa: SLF001
    payload = json.dumps(
        {
            "vocab": vocab_items,
            "n_components": embedder.n_components,
            "random_state": embedder.random_state,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _sentence_key(fingerprint: str, sentence: str) -> str:
    sentence_hash = hashlib.sha256(sentence.encode("utf-8")).hexdigest()[:24]
    return f"embed:{fingerprint}:{sentence_hash}"


class CachingEmbedder:
    """Caches `SentenceEmbedder.encode()` at the per-sentence level.

    `real_encode_calls` and `real_sentences_encoded` are the two counters
    this milestone's tests assert against directly: the first proves the
    *underlying* embedder is never invoked on a fully-cached batch at all;
    the second proves that on a partially-cached batch, it's invoked with
    exactly the uncached sentences -- not a redundant full re-encode of the
    whole batch "to be safe."
    """

    def __init__(self, embedder: SentenceEmbedder, cache: SqliteCache) -> None:
        self._embedder = embedder
        self._cache = cache
        self._fingerprint = _fingerprint_embedder(embedder)
        self.real_encode_calls = 0
        self.real_sentences_encoded = 0

    def encode(self, sentences: list[str]) -> np.ndarray:
        if len(sentences) == 0:
            return np.zeros((0, self._embedder.n_components), dtype=np.float64)

        keys = [_sentence_key(self._fingerprint, s) for s in sentences]
        cached_vectors: dict[int, list[float]] = {}
        miss_indices: list[int] = []
        miss_sentences: list[str] = []

        for i, key in enumerate(keys):
            found, value = self._cache.get(key)
            if found:
                cached_vectors[i] = value
            else:
                miss_indices.append(i)
                miss_sentences.append(sentences[i])

        if miss_sentences:
            self.real_encode_calls += 1
            self.real_sentences_encoded += len(miss_sentences)
            fresh = self._embedder.encode(miss_sentences)
            for local_i, global_i in enumerate(miss_indices):
                vector = fresh[local_i].tolist()
                cached_vectors[global_i] = vector
                self._cache.set(keys[global_i], vector)

        ordered = [cached_vectors[i] for i in range(len(sentences))]
        return np.asarray(ordered, dtype=np.float64)

    @property
    def n_components(self) -> int:
        return self._embedder.n_components

    def cache_stats(self) -> dict:
        return self._cache.stats().to_dict()


__all__ = ["CachingEmbedder"]
