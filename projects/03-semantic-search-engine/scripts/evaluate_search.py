"""
Real, re-runnable evaluation of the Milestone 9 semantic search engine against
the 60 ground-truth (query, expected_doc_id) pairs in data/documents.py.

Reports precision@k for k in {1, 3, 5} at the n_components value actually used
in production (16), plus a small sweep over n_components (same empirical
discipline as Milestone 8's n_components sweep) so the choice is a measured
finding, not a guess.

Run with:
    python3 scripts/evaluate_search.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data"))

from documents import DOCUMENTS, evaluation_pairs  # noqa: E402
from search_engine import SemanticSearchEngine  # noqa: E402


def precision_at_k(engine: SemanticSearchEngine, pairs: list[tuple[str, str]], k: int) -> float:
    hits = 0
    for query, expected_doc_id in pairs:
        results = engine.search(query, top_k=k)
        if expected_doc_id in {r.doc_id for r in results}:
            hits += 1
    return hits / len(pairs)


def main() -> None:
    pairs = evaluation_pairs()
    n_docs = len(DOCUMENTS)
    print(f"Corpus size: {n_docs} documents, {len(pairs)} evaluation queries\n")

    print("=== n_components sweep (precision@1) ===")
    for n_components in [4, 8, 12, 16, 20, 24, 32]:
        engine = SemanticSearchEngine(n_components=n_components, random_state=42)
        engine.index_documents(
            doc_ids=[d.doc_id for d in DOCUMENTS],
            texts=[d.text for d in DOCUMENTS],
            metadata=[{"category": d.category} for d in DOCUMENTS],
        )
        p1 = precision_at_k(engine, pairs, k=1)
        print(f"  n_components={n_components:>2}: precision@1 = {p1:.3f}")

    print("\n=== Final configuration (n_components=16) ===")
    engine = SemanticSearchEngine(n_components=16, random_state=42)
    engine.index_documents(
        doc_ids=[d.doc_id for d in DOCUMENTS],
        texts=[d.text for d in DOCUMENTS],
        metadata=[{"category": d.category} for d in DOCUMENTS],
    )
    for k in [1, 3, 5]:
        p = precision_at_k(engine, pairs, k=k)
        baseline = k / n_docs
        print(f"  precision@{k} = {p:.3f}  (random baseline = {baseline:.3f})")

    print("\n=== Example queries ===")
    examples = [
        "What makes a good family dog?",
        "How do black holes form in space?",
        "Should I pay off debt or invest my extra money?",
        "Why do athletes train with intervals?",
        "What is the point of a vector database?",
    ]
    for q in examples:
        results = engine.search(q, top_k=3)
        print(f'\n  Query: "{q}"')
        for r in results:
            print(f"    [{r.score:.3f}] ({r.metadata['category']}) {engine.text_for(r.doc_id)}")


if __name__ == "__main__":
    main()
