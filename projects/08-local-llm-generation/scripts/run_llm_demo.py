"""Demo/report script for Milestone 18: local LLM integration for answer
generation. Two real, independently-measured demonstrations in one script,
mirroring every prior milestone's "build it, run it for real, write the
real numbers to a report file" pattern:

1. Trains the real local n-gram language model (`ngram_lm.py`) on
   Milestone 16's corpus, holds out a fraction of sentences from training,
   and reports real perplexity on seen vs. held-out text plus a few sample
   generations at different temperatures.
2. Builds Milestone 17's real vector index over the same corpus, runs the
   real extractive RAG answer generator (`answer_generator.py`) against
   Milestone 17's 16 hand-labeled eval queries, and reports a real
   "source-grounding hit rate": does the answer actually cite a source
   document that was hand-labeled as relevant to that question?

Run from the project root:
    python3 scripts/run_llm_demo.py
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M06_ROOT = PORTFOLIO_ROOT / "06-document-ingestion-chunking"
M07_ROOT = PORTFOLIO_ROOT / "07-vector-db-chunks"

for p in (
    PROJECT_ROOT / "src",
    M06_ROOT / "src",
    M06_ROOT / "data",
    M07_ROOT / "src",
    M07_ROOT / "data",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from chroma_store import ChromaLikeClient  # noqa: E402
from corpus import CORPUS  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from index_pipeline import build_chunks, fit_embedder, populate_collection  # noqa: E402
from ngram_lm import NgramLanguageModel  # noqa: E402
from rag_pipeline import answer_question  # noqa: E402

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
HELD_OUT_FRACTION = 0.2
SEED = 42


def run_ngram_demo() -> dict:
    """Train the n-gram LM on an 80% split of corpus sentences, measure
    perplexity on the held-out 20% (text the model never trained on) and on
    a random word-shuffled control (text that should be *more* surprising to
    a model that has learned any real local structure), and generate a few
    sample continuations at different temperatures."""
    rng = random.Random(SEED)  # noqa: S311 - deterministic demo shuffling, not crypto
    all_sentences: list[str] = []
    for doc in CORPUS:
        all_sentences.extend(s.strip() for s in SENTENCE_SPLIT_RE.split(doc["text"]) if s.strip())
    rng.shuffle(all_sentences)

    n_held_out = max(1, int(len(all_sentences) * HELD_OUT_FRACTION))
    held_out = all_sentences[:n_held_out]
    train = all_sentences[n_held_out:]

    model = NgramLanguageModel(order=3)
    model.fit(train)

    train_ppl = sum(model.perplexity(s) for s in train) / len(train)
    held_out_ppl = sum(model.perplexity(s) for s in held_out) / len(held_out)

    shuffled_control = []
    for s in held_out:
        words = s.split()
        rng.shuffle(words)
        shuffled_control.append(" ".join(words))
    control_ppl = sum(model.perplexity(s) for s in shuffled_control) / len(shuffled_control)

    gen_rng = random.Random(SEED)  # noqa: S311 - deterministic demo generation, not crypto
    samples = {
        f"temperature={t}": model.generate(
            prompt="machine learning models", max_tokens=25, temperature=t, rng=gen_rng
        )
        for t in (0.3, 1.0, 1.5)
    }

    return {
        "order": model.order,
        "vocab_size": model.vocab_size,
        "n_train_sentences": len(train),
        "n_held_out_sentences": len(held_out),
        "mean_perplexity_train": round(train_ppl, 2),
        "mean_perplexity_held_out": round(held_out_ppl, 2),
        "mean_perplexity_shuffled_control": round(control_ppl, 2),
        "sample_generations": samples,
    }


def run_rag_generation_demo(n_components: int = 16, n_results: int = 3) -> dict:
    """Build Milestone 17's real vector index, answer every Milestone 17
    eval query with the real extractive generator, and measure whether the
    generated answer's cited source(s) actually trace back to a document
    hand-labeled relevant to that question (a real groundedness check, not
    retrieval relevance re-measured — Milestone 17 already measured
    retrieval quality; this measures whether *generation* stayed faithful to
    what was retrieved and relevant)."""
    chunks = build_chunks()
    embedder = fit_embedder(chunks, n_components=n_components)

    db_path = PROJECT_ROOT / "reports" / "rag_demo_store.sqlite3"
    if db_path.exists():
        db_path.unlink()
    client = ChromaLikeClient(str(db_path))
    collection = populate_collection(client, chunks, embedder)

    generator = ExtractiveAnswerGenerator()
    per_query = []
    n_grounded_and_relevant = 0
    for eq in EVAL_QUERIES:
        answer, context_chunks = answer_question(
            eq.query, collection, embedder, generator, n_results=n_results
        )
        retrieved_doc_ids = {c["doc_id"] for c in context_chunks}
        cited_source_doc_ids = {
            c["doc_id"] for c in context_chunks if c["source"] in answer.sources
        }
        is_relevant_and_grounded = (
            answer.grounded and bool(cited_source_doc_ids & eq.relevant_doc_ids)
        )
        if is_relevant_and_grounded:
            n_grounded_and_relevant += 1
        per_query.append(
            {
                "query": eq.query,
                "relevant_doc_ids": sorted(eq.relevant_doc_ids),
                "retrieved_doc_ids": sorted(retrieved_doc_ids),
                "grounded": answer.grounded,
                "answer": answer.answer,
                "grounded_and_relevant": is_relevant_and_grounded,
            }
        )
    client.close()

    return {
        "n_results_per_query": n_results,
        "num_eval_queries": len(EVAL_QUERIES),
        "grounded_and_relevant_rate": round(n_grounded_and_relevant / len(EVAL_QUERIES), 4),
        "per_query": per_query,
    }


def main() -> None:
    print("=== Part 1: real local n-gram LM (ngram_lm.py) ===")
    ngram_report = run_ngram_demo()
    print(f"Vocab size: {ngram_report['vocab_size']}  "
          f"(train sentences: {ngram_report['n_train_sentences']}, "
          f"held-out: {ngram_report['n_held_out_sentences']})")
    print(f"Mean perplexity  -  train: {ngram_report['mean_perplexity_train']}   "
          f"held-out: {ngram_report['mean_perplexity_held_out']}   "
          f"shuffled control: {ngram_report['mean_perplexity_shuffled_control']}")
    print("Sample generations (prompt: 'machine learning models'):")
    for label, text in ngram_report["sample_generations"].items():
        print(f"  [{label}] machine learning models {text}")

    print("\n=== Part 2: extractive RAG answer generation (answer_generator.py) ===")
    rag_report = run_rag_generation_demo()
    print(f"grounded_and_relevant_rate over {rag_report['num_eval_queries']} "
          f"eval queries: {rag_report['grounded_and_relevant_rate']}")
    for row in rag_report["per_query"][:3]:
        print(f"  Q: {row['query']}")
        print(f"  A: {row['answer'][:140]}{'...' if len(row['answer']) > 140 else ''}")
        print(f"  grounded_and_relevant: {row['grounded_and_relevant']}\n")

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    report = {"ngram_lm": ngram_report, "rag_generation": rag_report}
    report_path = reports_dir / "llm_generation_report.json"
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"Wrote {report_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
