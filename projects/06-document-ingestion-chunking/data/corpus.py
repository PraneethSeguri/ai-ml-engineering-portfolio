"""A small, free, local text corpus used to test and demo the ingestion/chunking
pipeline (Milestone 16) and, in a later milestone, the vector index built on top
of it.

These are short, original summaries written for this project (not scraped from
anywhere), covering a handful of real AI/ML/engineering topics so later RAG
milestones have multiple documents and multiple topics to retrieve across. Each
entry is deliberately a different length so the chunker is exercised against
documents both shorter and longer than a single chunk.
"""
from __future__ import annotations

from typing import TypedDict


class RawDocument(TypedDict):
    doc_id: str
    title: str
    source: str
    text: str


CORPUS: list[RawDocument] = [
    {
        "doc_id": "doc-001",
        "title": "What is Overfitting",
        "source": "internal-notes",
        "text": (
            "Overfitting happens when a model learns the noise and idiosyncrasies "
            "of its training data instead of the underlying pattern that generalizes "
            "to new data. A classic sign of overfitting is a model that scores very "
            "highly on training data but much worse on held-out validation or test "
            "data. Decision trees grown without a depth limit, for example, can "
            "memorize training examples almost perfectly, which is exactly why "
            "Milestone 2's random forest in this repository caps tree depth and uses "
            "many trees averaged together rather than one deep tree.\n\n"
            "Common ways to reduce overfitting include: gathering more training data, "
            "simplifying the model (fewer parameters, shallower trees, stronger "
            "regularization such as L1/L2 penalties), using cross-validation to pick "
            "hyperparameters instead of the test set, and techniques like dropout for "
            "neural networks. The opposite failure mode, underfitting, happens when a "
            "model is too simple to capture the real pattern at all, and shows up as "
            "poor performance on both training and validation data."
        ),
    },
    {
        "doc_id": "doc-002",
        "title": "Train/Validation/Test Splits",
        "source": "internal-notes",
        "text": (
            "Splitting a dataset into training, validation, and test sets is how a "
            "model's ability to generalize is measured honestly. The training set is "
            "what the model's parameters are fit on. The validation set is used to "
            "make decisions during development, such as which hyperparameters to use "
            "or when to stop training. The test set is touched exactly once, at the "
            "very end, to report a final, unbiased estimate of performance.\n\n"
            "A common mistake is 'leakage' between these splits, for example fitting "
            "a feature scaler on the combined train+test data, which lets information "
            "from the test set leak into training and makes the final test score look "
            "better than it really is. Project 01 in this repository has an explicit "
            "regression test, test_scaler_does_not_leak_test_statistics, that checks "
            "for exactly this bug by asserting the scaler's learned mean and variance "
            "only depend on the training rows."
        ),
    },
    {
        "doc_id": "doc-003",
        "title": "Embeddings in Plain Language",
        "source": "internal-notes",
        "text": (
            "An embedding is a list of numbers (a vector) that represents a piece of "
            "text, image, or other data in a way that captures its meaning, so that "
            "similar things end up with similar vectors. 'The cat sat on the mat' and "
            "'A kitten rested on the rug' would ideally get embeddings that are close "
            "together, even though they share almost no exact words, because a good "
            "embedding model captures semantic meaning rather than surface wording.\n\n"
            "Modern embedding models are usually neural networks (often transformer "
            "based) trained so that semantically similar inputs land near each other "
            "in the vector space, typically measured with cosine similarity. When a "
            "real embedding model isn't available (for example, no network access to "
            "install sentence-transformers), a classical fallback is TF-IDF followed "
            "by dimensionality reduction such as truncated SVD, which this repository "
            "actually had to fall back to for Milestone 8, with its retrieval accuracy "
            "measured against a labeled evaluation set rather than assumed."
        ),
    },
    {
        "doc_id": "doc-004",
        "title": "Retrieval-Augmented Generation (RAG)",
        "source": "internal-notes",
        "text": (
            "Retrieval-Augmented Generation, or RAG, is a pattern for building systems "
            "that answer questions using a large language model plus an external "
            "knowledge source, instead of relying only on what the model memorized "
            "during training. The basic pipeline has three stages: first, documents "
            "are split into chunks and embedded into vectors and stored in a vector "
            "index (this is exactly what Milestone 16, this project, and Milestone 17 "
            "build). Second, at query time, the user's question is embedded with the "
            "same embedding model and the most similar chunks are retrieved from the "
            "index. Third, those retrieved chunks are inserted into a prompt given to "
            "a language model, which generates an answer grounded in that retrieved "
            "text rather than purely from its own parameters.\n\n"
            "RAG is popular in real engineering teams because it lets a system answer "
            "questions about private, changing, or very recent data without "
            "retraining the underlying language model, and because the retrieved "
            "chunks can be shown to the user as citations, which makes the answer's "
            "provenance checkable instead of a black box. The quality of a RAG system "
            "depends heavily on the quality of its chunking and retrieval step: if the "
            "wrong chunks are retrieved, even a perfect language model will generate a "
            "confidently wrong answer, which is why a RAG evaluation harness that "
            "measures retrieval precision and recall separately from generation "
            "quality (planned for Milestone 20 in this repository's roadmap) matters "
            "so much in practice."
        ),
    },
    {
        "doc_id": "doc-005",
        "title": "Why Chunk Documents at All",
        "source": "internal-notes",
        "text": (
            "Chunking is the step of splitting a long document into smaller pieces "
            "before embedding and indexing it. Two practical constraints force this: "
            "embedding models and language models both have a maximum input length "
            "(a context window), so a very long document simply cannot be embedded or "
            "fed to a model in one piece; and even when it could fit, a smaller, "
            "focused chunk produces a more precise embedding and a more precise "
            "retrieval match than one embedding representing an entire multi-topic "
            "document.\n\n"
            "Chunk size is a real trade-off. Very small chunks (a single sentence) "
            "retrieve with high precision but can lose context that spans sentences, "
            "for example a pronoun whose referent is in the previous sentence. Very "
            "large chunks preserve more context but dilute the embedding, mixing "
            "multiple ideas into one vector, which hurts retrieval precision when only "
            "part of the chunk is actually relevant to a query. Overlap between "
            "consecutive chunks is a common mitigation: by letting chunks share a "
            "small amount of text at their boundary, a sentence that would otherwise "
            "be split across two chunks and lose context is more likely to appear "
            "intact in at least one chunk."
        ),
    },
]
