import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from data.sentences import ALL_CATEGORIES, ALL_TEXTS  # noqa: E402
from src.embeddings import (  # noqa: E402
    EmbedderNotFittedError,
    SentenceEmbedder,
    cosine_similarity,
    most_similar,
)


@pytest.fixture(scope="module")
def fitted_embedder() -> SentenceEmbedder:
    return SentenceEmbedder(n_components=8, random_state=42).fit(ALL_TEXTS)


@pytest.fixture(scope="module")
def corpus_embeddings(fitted_embedder: SentenceEmbedder) -> np.ndarray:
    return fitted_embedder.encode(ALL_TEXTS)


def test_encode_returns_correct_shape(corpus_embeddings: np.ndarray) -> None:
    assert corpus_embeddings.shape == (len(ALL_TEXTS), 8)


def test_encode_is_deterministic(fitted_embedder: SentenceEmbedder) -> None:
    first = fitted_embedder.encode(["The dog ran in the park."])
    second = fitted_embedder.encode(["The dog ran in the park."])
    np.testing.assert_allclose(first, second)


def test_identical_sentence_has_similarity_one(fitted_embedder: SentenceEmbedder) -> None:
    vec = fitted_embedder.encode(["Astronomers detected a new exoplanet."])[0]
    assert cosine_similarity(vec, vec) == pytest.approx(1.0, abs=1e-6)


def test_known_similar_pair_beats_known_dissimilar_pair(
    fitted_embedder: SentenceEmbedder,
) -> None:
    # Two sentences about the same topic (space) vs. one space + one cooking sentence.
    space_a, space_b, cooking = fitted_embedder.encode(
        [
            "The telescope spotted a new comet entering the solar system.",
            "A space probe sent back images of Jupiter's largest moon.",
            "She kneaded the dough and let it rise overnight.",
        ]
    )
    similar_pair_sim = cosine_similarity(space_a, space_b)
    dissimilar_pair_sim = cosine_similarity(space_a, cooking)
    assert similar_pair_sim > dissimilar_pair_sim


def test_within_category_similarity_exceeds_cross_category_on_average(
    corpus_embeddings: np.ndarray,
) -> None:
    within: list[float] = []
    cross: list[float] = []
    n = len(ALL_TEXTS)
    for i in range(n):
        for j in range(i + 1, n):
            sim = cosine_similarity(corpus_embeddings[i], corpus_embeddings[j])
            if ALL_CATEGORIES[i] == ALL_CATEGORIES[j]:
                within.append(sim)
            else:
                cross.append(sim)
    mean_within = float(np.mean(within))
    mean_cross = float(np.mean(cross))
    # Real numbers recorded in PROGRESS.md / README; assert the qualitative
    # property the embedding is supposed to have, not an exact value.
    assert mean_within > mean_cross


def test_nearest_neighbor_retrieval_beats_random_chance(
    corpus_embeddings: np.ndarray,
) -> None:
    n = len(ALL_TEXTS)
    correct = 0
    for i in range(n):
        (best_idx, _sim), = most_similar(
            corpus_embeddings[i], corpus_embeddings, top_k=1, exclude_index=i
        )
        if ALL_CATEGORIES[best_idx] == ALL_CATEGORIES[i]:
            correct += 1
    accuracy = correct / n
    num_categories = len(set(ALL_CATEGORIES))
    random_baseline = 1.0 / num_categories
    assert accuracy > random_baseline


def test_encoder_rejects_encode_before_fit() -> None:
    fresh = SentenceEmbedder(n_components=4)
    with pytest.raises(EmbedderNotFittedError):
        fresh.encode(["anything"])


def test_empty_corpus_is_rejected() -> None:
    with pytest.raises(ValueError):
        SentenceEmbedder(n_components=4).fit([])


def test_n_components_too_large_for_corpus_is_rejected() -> None:
    with pytest.raises(ValueError):
        SentenceEmbedder(n_components=1000).fit(["one sentence", "two sentences"])


def test_cosine_similarity_is_within_bounds(corpus_embeddings: np.ndarray) -> None:
    n = len(ALL_TEXTS)
    for i in range(0, n, 5):
        for j in range(0, n, 7):
            sim = cosine_similarity(corpus_embeddings[i], corpus_embeddings[j])
            assert -1.0 - 1e-9 <= sim <= 1.0 + 1e-9


def test_out_of_vocabulary_words_do_not_crash_encode(
    fitted_embedder: SentenceEmbedder,
) -> None:
    # Words never seen during fit() should be silently ignored by the TF-IDF
    # vectorizer (zero weight), not raise, and still return a real vector.
    vec = fitted_embedder.encode(["Zxqlorp wibbled the florbnax enthusiastically."])
    assert vec.shape == (1, 8)
    assert np.isfinite(vec).all()


def test_encode_empty_list_returns_empty_array(fitted_embedder: SentenceEmbedder) -> None:
    result = fitted_embedder.encode([])
    assert result.shape == (0, 8)


def test_vocabulary_contains_known_corpus_terms_not_unseen_ones(
    fitted_embedder: SentenceEmbedder,
) -> None:
    # Milestone 29's corpus-vocabulary guardrail (projects/18-rag-guardrails)
    # needs this to tell "query uses words the index never saw" apart from
    # "query's words are known but land far away in embedding space."
    vocab = fitted_embedder.vocabulary()
    assert isinstance(vocab, set)
    assert len(vocab) > 0
    # Every term is lowercased by the underlying TfidfVectorizer.
    assert all(term == term.lower() for term in vocab)
    # A nonsense token never present in the fitting corpus must be absent.
    assert "zxqlorpwibblenonexistentterm" not in vocab


def test_vocabulary_rejects_call_before_fit() -> None:
    fresh = SentenceEmbedder(n_components=4)
    with pytest.raises(EmbedderNotFittedError):
        fresh.vocabulary()


def test_vocabulary_is_a_copy_not_live_vectorizer_state(
    fitted_embedder: SentenceEmbedder,
) -> None:
    vocab = fitted_embedder.vocabulary()
    vocab.add("mutated_by_caller_should_not_persist")
    assert "mutated_by_caller_should_not_persist" not in fitted_embedder.vocabulary()
