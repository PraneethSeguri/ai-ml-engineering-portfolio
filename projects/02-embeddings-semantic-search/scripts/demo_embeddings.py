"""
Standalone, real demonstration script for Milestone 8's sentence embeddings.

Run from the project root:
    python3 scripts/demo_embeddings.py

Prints real cosine similarities for hand-picked sentence pairs (similar vs.
dissimilar), a within-category vs. cross-category average-similarity summary
computed over the whole corpus, and the nearest-neighbor same-category retrieval
accuracy — the same statistics asserted on in tests/test_embeddings.py, but shown
here as live, human-readable numbers rather than pass/fail assertions.
"""

import sys
from itertools import combinations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np  # noqa: E402

from data.sentences import ALL_CATEGORIES, ALL_TEXTS  # noqa: E402
from src.embeddings import SentenceEmbedder, cosine_similarity, most_similar  # noqa: E402


def main() -> None:
    embedder = SentenceEmbedder(n_components=8, random_state=42).fit(ALL_TEXTS)
    corpus_embeddings = embedder.encode(ALL_TEXTS)

    print("=== Hand-picked pair similarities ===")
    pairs = [
        (
            "The telescope spotted a new comet entering the solar system.",
            "A space probe sent back images of Jupiter's largest moon.",
            "similar (both space)",
        ),
        (
            "The telescope spotted a new comet entering the solar system.",
            "She kneaded the dough and let it rise overnight.",
            "dissimilar (space vs. cooking)",
        ),
        (
            "The striker scored a goal in the final minute of the match.",
            "His serve was clocked at over a hundred miles per hour.",
            "similar (both sports)",
        ),
        (
            "Engineers deployed a patch to fix the server outage.",
            "My cat sleeps on the windowsill every afternoon.",
            "dissimilar (technology vs. animals)",
        ),
    ]
    for sent_a, sent_b, label in pairs:
        vec_a, vec_b = embedder.encode([sent_a, sent_b])
        sim = cosine_similarity(vec_a, vec_b)
        print(f"  [{label}] cos_sim={sim:.4f}")
        print(f"    A: {sent_a}")
        print(f"    B: {sent_b}")

    print("\n=== Corpus-wide within-category vs. cross-category similarity ===")
    within: list[float] = []
    cross: list[float] = []
    for i, j in combinations(range(len(ALL_TEXTS)), 2):
        sim = cosine_similarity(corpus_embeddings[i], corpus_embeddings[j])
        (within if ALL_CATEGORIES[i] == ALL_CATEGORIES[j] else cross).append(sim)
    print(f"  mean within-category similarity: {np.mean(within):.4f} (n={len(within)} pairs)")
    print(f"  mean cross-category similarity:  {np.mean(cross):.4f} (n={len(cross)} pairs)")

    print("\n=== Nearest-neighbor same-category retrieval accuracy ===")
    correct = 0
    for i in range(len(ALL_TEXTS)):
        (best_idx, sim), = most_similar(
            corpus_embeddings[i], corpus_embeddings, top_k=1, exclude_index=i
        )
        is_correct = ALL_CATEGORIES[best_idx] == ALL_CATEGORIES[i]
        correct += int(is_correct)
    accuracy = correct / len(ALL_TEXTS)
    num_categories = len(set(ALL_CATEGORIES))
    print(
        f"  accuracy: {accuracy:.4f} ({correct}/{len(ALL_TEXTS)}) "
        f"vs. random-chance baseline {1 / num_categories:.4f} "
        f"({num_categories} categories)"
    )


if __name__ == "__main__":
    main()
