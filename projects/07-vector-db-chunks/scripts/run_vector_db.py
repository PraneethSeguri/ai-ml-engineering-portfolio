"""Demo/report script for Milestone 17: builds the real vector index over
Milestone 16's chunked corpus, runs the real evaluation harness against the
hand-labeled query/answer pairs, prints a summary, and writes
`reports/vector_db_report.json` with real figures (not estimates) — the same
pattern Milestone 16's `run_ingestion.py` and every prior milestone's demo
script established.

Run from the project root:
    python3 scripts/run_vector_db.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "data"))

from chroma_store import ChromaLikeClient  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from evaluation import aggregate, evaluate_query  # noqa: E402
from index_pipeline import build_chunks, fit_embedder, populate_collection  # noqa: E402

N_RESULTS = 3


def run(n_components: int = 16, db_path: str | None = None) -> dict:
    chunks = build_chunks()
    embedder = fit_embedder(chunks, n_components=n_components)

    if db_path is None:
        db_path = str(PROJECT_ROOT / "reports" / "chroma_like_store.sqlite3")
    db_file = Path(db_path)
    if db_file.exists():
        db_file.unlink()

    client = ChromaLikeClient(db_path)
    collection = populate_collection(client, chunks, embedder)

    per_query_results = []
    for eq in EVAL_QUERIES:
        query_vector = embedder.encode([eq.query])[0]
        hits = collection.query(query_vector, n_results=N_RESULTS)[0]
        retrieved_doc_ids = [h.metadata["doc_id"] for h in hits]
        retrieved_chunk_ids = [h.id for h in hits]
        per_query_results.append(
            evaluate_query(eq.query, eq.relevant_doc_ids, retrieved_doc_ids, retrieved_chunk_ids)
        )
    agg = aggregate(per_query_results)
    n_chunks_indexed = collection.count()
    client.close()

    return {
        "n_components": n_components,
        "n_chunks_indexed": n_chunks_indexed,
        "n_results_per_query": N_RESULTS,
        "num_eval_queries": agg.num_queries,
        "hit_rate_at_1": round(agg.hit_rate_at_1, 4),
        "mean_precision_at_k": round(agg.mean_precision_at_k, 4),
        "mean_recall_at_k": round(agg.mean_recall_at_k, 4),
        "mean_reciprocal_rank": round(agg.mean_reciprocal_rank, 4),
        "per_query": [
            {
                "query": r.query,
                "relevant_doc_ids": sorted(r.relevant_doc_ids),
                "retrieved_doc_ids": r.retrieved_doc_ids,
                "retrieved_chunk_ids": r.retrieved_chunk_ids,
                "hit_at_1": r.hit_at_1,
                "precision_at_k": round(r.precision_at_k, 4),
                "recall_at_k": round(r.recall_at_k, 4),
                "reciprocal_rank": round(r.reciprocal_rank, 4),
            }
            for r in agg.per_query
        ],
    }


def main() -> None:
    report = run()

    print(f"Indexed {report['n_chunks_indexed']} sentence-aware chunks "
          f"(n_components={report['n_components']}) from the 5-document corpus.\n")
    print(f"{'query':<78} {'hit@1':<6} {'P@3':<6} {'R@3':<6}")
    print("-" * 100)
    for row in report["per_query"]:
        q = row["query"] if len(row["query"]) <= 76 else row["query"][:73] + "..."
        print(
            f"{q:<78} {'yes' if row['hit_at_1'] else 'no':<6} "
            f"{row['precision_at_k']:<6} {row['recall_at_k']:<6}"
        )
    print("-" * 100)
    print(
        f"hit_rate@1 = {report['hit_rate_at_1']}   "
        f"mean P@3 = {report['mean_precision_at_k']}   "
        f"mean R@3 = {report['mean_recall_at_k']}   "
        f"MRR = {report['mean_reciprocal_rank']}"
    )

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    report_path = reports_dir / "vector_db_report.json"
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nWrote {report_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
