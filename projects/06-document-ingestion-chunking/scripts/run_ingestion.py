"""Demo/report script for Milestone 16: runs the full ingestion + chunking
pipeline over this project's built-in corpus with both strategies, prints a
summary, and writes `reports/chunking_report.json` with the real numbers
(not estimates) so later milestones (17: vector DB, 19: full RAG pipeline)
can cite real figures about what they're building on.

Run from the project root:
    python3 scripts/run_ingestion.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "data"))

from chunker import chunk_by_sentences, chunk_fixed_size  # noqa: E402
from loader import load_builtin_corpus  # noqa: E402


def summarize(chunks, strategy_name: str) -> dict:
    sizes = [c.char_count for c in chunks]
    return {
        "strategy": strategy_name,
        "num_chunks": len(chunks),
        "avg_chunk_chars": round(sum(sizes) / len(sizes), 1) if sizes else 0,
        "min_chunk_chars": min(sizes) if sizes else 0,
        "max_chunk_chars": max(sizes) if sizes else 0,
    }


def main() -> None:
    docs = load_builtin_corpus()
    print(f"Loaded {len(docs)} documents from the built-in corpus.\n")

    report: dict = {"documents": [], "overall": {}}

    all_fixed = []
    all_sentence = []

    for doc in docs:
        fixed_chunks = chunk_fixed_size(doc, chunk_size=400, overlap=80)
        sentence_chunks = chunk_by_sentences(doc, max_chars=400, overlap_sentences=1)
        all_fixed.extend(fixed_chunks)
        all_sentence.extend(sentence_chunks)

        print(f"[{doc.doc_id}] {doc.title!r} ({len(doc.text)} chars)")
        print(f"  fixed_size:     {len(fixed_chunks)} chunks")
        print(f"  sentence_aware: {len(sentence_chunks)} chunks")

        report["documents"].append(
            {
                "doc_id": doc.doc_id,
                "title": doc.title,
                "char_count": len(doc.text),
                "fixed_size_chunks": len(fixed_chunks),
                "sentence_aware_chunks": len(sentence_chunks),
            }
        )

    report["overall"] = {
        "num_documents": len(docs),
        "fixed_size": summarize(all_fixed, "fixed_size"),
        "sentence_aware": summarize(all_sentence, "sentence_aware"),
    }

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    report_path = reports_dir / "chunking_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"\nOverall: {report['overall']}")
    print(f"\nWrote report to {report_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
