"""Tests for `CachingEmbedder` -- proves real embedding calls are skipped
on a repeat, and that different fitted embedders never share a cache
namespace."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np  # noqa: E402
from cached_embedder import CachingEmbedder, _fingerprint_embedder  # noqa: E402
from pipeline_access import EmbedderNotFittedError, SentenceEmbedder  # noqa: E402
from sqlite_cache import SqliteCache  # noqa: E402

_CORPUS = [
    "Overfitting happens when a model memorizes noise in the training data.",
    "A validation set is used to tune hyperparameters, not for final evaluation.",
    "The test set should only be touched once, at the very end.",
    "Cross-validation gives a more robust estimate of model performance.",
    "Regularization techniques like L1 and L2 help reduce overfitting.",
    "Random forests are an ensemble of decision trees trained on bootstrapped data.",
]


def _fitted_embedder(n_components: int = 4, random_state: int = 42) -> SentenceEmbedder:
    return SentenceEmbedder(n_components=n_components, random_state=random_state).fit(_CORPUS)


def test_fingerprint_requires_a_fitted_embedder():
    embedder = SentenceEmbedder(n_components=4)
    try:
        _fingerprint_embedder(embedder)
        assert False, "expected EmbedderNotFittedError"
    except EmbedderNotFittedError:
        pass


def test_encode_on_empty_list_returns_empty_array_without_touching_cache():
    embedder = _fitted_embedder()
    cache = SqliteCache()
    caching = CachingEmbedder(embedder, cache)
    result = caching.encode([])
    assert result.shape == (0, embedder.n_components)
    assert caching.real_encode_calls == 0
    assert cache.count() == 0


def test_first_encode_is_a_real_miss_and_matches_the_underlying_embedder():
    embedder = _fitted_embedder()
    cache = SqliteCache()
    caching = CachingEmbedder(embedder, cache)

    sentence = _CORPUS[0]
    cached_vector = caching.encode([sentence])
    real_vector = embedder.encode([sentence])

    assert caching.real_encode_calls == 1
    assert caching.real_sentences_encoded == 1
    assert np.allclose(cached_vector, real_vector, atol=1e-9)


def test_second_identical_encode_is_a_real_hit_and_skips_the_real_embedder():
    embedder = _fitted_embedder()
    cache = SqliteCache()
    caching = CachingEmbedder(embedder, cache)
    sentence = _CORPUS[0]

    first = caching.encode([sentence])
    second = caching.encode([sentence])

    assert np.allclose(first, second, atol=1e-12)
    # The real proof: the underlying embedder was only ever actually
    # invoked once, for the first call -- not twice.
    assert caching.real_encode_calls == 1
    assert caching.real_sentences_encoded == 1
    assert cache.stats().hits == 1
    assert cache.stats().misses == 1


def test_partially_cached_batch_only_sends_uncached_sentences_to_the_real_embedder():
    embedder = _fitted_embedder()
    cache = SqliteCache()
    caching = CachingEmbedder(embedder, cache)

    caching.encode([_CORPUS[0]])  # warm the cache for sentence 0 only
    assert caching.real_sentences_encoded == 1

    batch = [_CORPUS[0], _CORPUS[1], _CORPUS[2]]
    result = caching.encode(batch)

    # Only the 2 new sentences should have gone through the real embedder
    # this second call, not all 3.
    assert caching.real_encode_calls == 2  # one call for the warm-up, one for the 2 misses
    assert caching.real_sentences_encoded == 1 + 2

    expected = embedder.encode(batch)
    assert np.allclose(result, expected, atol=1e-9)


def test_result_order_matches_input_order_even_with_mixed_hits_and_misses():
    embedder = _fitted_embedder()
    cache = SqliteCache()
    caching = CachingEmbedder(embedder, cache)

    caching.encode([_CORPUS[2]])  # warm only the middle sentence

    batch = [_CORPUS[0], _CORPUS[1], _CORPUS[2]]
    result = caching.encode(batch)
    expected = embedder.encode(batch)

    assert np.allclose(result, expected, atol=1e-9)


def test_different_embedders_do_not_share_cache():
    cache = SqliteCache()
    # Different n_components changes the embedding's own dimensionality,
    # so these two embedders are unambiguously different projections, not
    # just a different random seed on a tiny matrix (which, as a real
    # finding worth documenting, TruncatedSVD can converge to the same
    # singular vectors for regardless of random_state on a corpus this
    # small -- see the project README's "known limitation" note).
    embedder_a = _fitted_embedder(n_components=3, random_state=42)
    embedder_b = _fitted_embedder(n_components=4, random_state=42)

    caching_a = CachingEmbedder(embedder_a, cache)
    caching_b = CachingEmbedder(embedder_b, cache)

    assert caching_a._fingerprint != caching_b._fingerprint  # noqa: SLF001

    sentence = _CORPUS[0]
    vector_a = caching_a.encode([sentence])
    vector_b = caching_b.encode([sentence])

    # Both are real misses (different fingerprints -> different cache
    # keys, proven directly above), and the two embedders also produce
    # differently-shaped vectors, confirming this isn't an accidental
    # same-key collision that happened to return compatible numbers.
    assert caching_a.real_encode_calls == 1
    assert caching_b.real_encode_calls == 1
    assert vector_a.shape[1] == 3
    assert vector_b.shape[1] == 4


def test_cache_persists_across_a_fresh_caching_embedder_instance(tmp_path):
    db_path = str(tmp_path / "embed_cache.sqlite3")
    embedder = _fitted_embedder()
    sentence = _CORPUS[0]

    cache1 = SqliteCache(db_path)
    caching1 = CachingEmbedder(embedder, cache1)
    first_vector = caching1.encode([sentence])
    cache1.close()

    cache2 = SqliteCache(db_path)
    caching2 = CachingEmbedder(embedder, cache2)
    second_vector = caching2.encode([sentence])
    cache2.close()

    assert np.allclose(first_vector, second_vector, atol=1e-12)
    # Brand-new CachingEmbedder object, but the cache file already had the
    # row -- so this is a real hit, with zero real encode calls.
    assert caching2.real_encode_calls == 0


def test_cache_stats_reports_real_hit_and_miss_counts():
    embedder = _fitted_embedder()
    cache = SqliteCache()
    caching = CachingEmbedder(embedder, cache)

    caching.encode([_CORPUS[0], _CORPUS[1]])  # 2 misses
    caching.encode([_CORPUS[0]])  # 1 hit

    stats = caching.cache_stats()
    assert stats["misses"] == 2
    assert stats["hits"] == 1
