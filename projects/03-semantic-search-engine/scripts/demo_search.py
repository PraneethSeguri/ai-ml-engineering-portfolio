"""
Interactive-style demo of the Milestone 9 semantic search engine.

Run from the project root:
    python3 scripts/demo_search.py "your query here"

With no argument, runs a small set of built-in example queries.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data"))

from documents import DOCUMENTS  # noqa: E402
from search_engine import SemanticSearchEngine  # noqa: E402


def build_engine() -> SemanticSearchEngine:
    engine = SemanticSearchEngine(n_components=16, random_state=42)
    engine.index_documents(
        doc_ids=[d.doc_id for d in DOCUMENTS],
        texts=[d.text for d in DOCUMENTS],
        metadata=[{"category": d.category} for d in DOCUMENTS],
    )
    return engine


def run_query(engine: SemanticSearchEngine, query: str, top_k: int = 5) -> None:
    print(f'\nQuery: "{query}"')
    for rank, result in enumerate(engine.search(query, top_k=top_k), start=1):
        print(f"  {rank}. [{result.score:.3f}] ({result.metadata['category']}) {engine.text_for(result.doc_id)}")


def main() -> None:
    engine = build_engine()
    print(f"Indexed {len(DOCUMENTS)} documents across "
          f"{len(set(d.category for d in DOCUMENTS))} categories.")

    if len(sys.argv) > 1:
        run_query(engine, " ".join(sys.argv[1:]))
        return

    for query in [
        "How do I train a new puppy?",
        "What's a good way to reduce risk in my investments?",
        "How do scientists find planets outside our solar system?",
        "Why do runners struggle late in a marathon?",
        "What does a CI pipeline check before merging code?",
    ]:
        run_query(engine, query)


if __name__ == "__main__":
    main()
