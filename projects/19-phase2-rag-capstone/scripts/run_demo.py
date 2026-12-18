"""A short, human-readable walk-through of the whole capstone, run
end-to-end against the real pipeline (no mocking): ask an in-domain
question, ask an out-of-domain question (refused), ingest a new document
asynchronously through the real Milestone 26 queue, process it, and ask
about it. Prints real output at every step -- this is what
`python3 scripts/run_demo.py` shows a reader without them having to read
code.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_pipeline import CapstoneRagPipeline  # noqa: E402


def _print_answer(label: str, result: dict) -> None:
    print(f"\n--- {label} ---")
    print(f"Q: {result['question']}")
    print(f"Refused: {result['refused']}")
    print(f"A: {result['answer']}")
    if result["sources"]:
        print(f"Sources: {result['sources']}")


def main() -> None:
    print("Building the capstone pipeline (cold start: chunk -> embed -> index)...")
    pipeline = CapstoneRagPipeline.build_default()
    try:
        _print_answer("In-domain question", pipeline.ask("What is overfitting?"))
        _print_answer(
            "Out-of-domain question (guardrails should refuse)",
            pipeline.ask("What is the weather like in Tokyo today?"),
        )
        _print_answer(
            "Repeating the first question (should be a cache hit)",
            pipeline.ask("What is overfitting?"),
        )
        print(f"\nStats after 3 asks: {pipeline.stats.to_dict()}")

        print("\n--- Async ingestion demo ---")
        message_id = pipeline.ingest_document(
            {
                "doc_id": "demo-doc-1",
                "title": "Dropout Regularization",
                "source": "demo",
                "text": (
                    "Dropout is a regularization technique for neural "
                    "network models. During training, dropout randomly "
                    "zeroes out a fraction of a model's activations each "
                    "step, which reduces overfitting by preventing the "
                    "model from relying too heavily on any single "
                    "feature of the training data."
                ),
            }
        )
        print(f"Enqueued document, message_id={message_id}")
        result = pipeline.process_ingestion_queue()
        print(f"Processed ingestion queue: {result}")
        _print_answer(
            "Question about the newly ingested document",
            pipeline.ask("What does dropout do during training?"),
        )

        print(f"\nFinal stats: {pipeline.stats.to_dict()}")
        print(f"Final cache stats: {pipeline.cache_stats()}")
    finally:
        pipeline.close()


if __name__ == "__main__":
    main()
