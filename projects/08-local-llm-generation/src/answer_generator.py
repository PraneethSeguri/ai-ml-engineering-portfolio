"""A context-grounded extractive answer generator: the backend this project
actually uses to answer RAG questions, in place of a real generative LLM.

**Why extractive, not the n-gram model in `ngram_lm.py`, is the honest
choice here:** `ngram_lm.py` is a genuine local generative language model,
but a word-level n-gram model trained on this project's small corpus
produces text that is locally plausible (each word reasonably follows the
last two or three) but has no long-range coherence or grounding — it cannot
reliably *answer a question using retrieved facts*, because it has no
mechanism to attend to the retrieved context at all; it would free-generate
whatever the training corpus made statistically likely, context or no
context. Presenting that as this project's "RAG answer" would misrepresent
what was actually built. Instead, this module does real, explainable,
retrieval-grounded extractive QA: given a question and the context chunks
Milestone 17's vector store actually returned, it finds and returns the
*actual sentences from that context* (not synthesized free text) best
matching the question, with inline citations to their source document. This
is a legitimate, widely-used production pattern in its own right — plenty
of real "RAG" deployments use extractive or lightly-templated answer
synthesis rather than a generative model, specifically because it cannot
hallucinate content absent from the retrieved context, which a generative
model always risks. The honest trade-off, stated plainly: this generator
cannot paraphrase, synthesize across sentences, or answer anything not
nearly verbatim present in the retrieved text — a real instruction-tuned
LLM slotted in behind the same `LLMClient` interface (see `llm_client.py`)
would do both, at the cost of the hallucination risk this approach avoids.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[a-zA-Z0-9]+")

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "in", "on", "for", "and", "or", "but", "with", "as", "at",
    "by", "from", "that", "this", "it", "its", "what", "which", "who",
    "whom", "how", "why", "when", "where", "do", "does", "did", "can",
    "could", "will", "would", "should", "has", "have", "had", "i", "you",
    "we", "they", "he", "she",
}


@dataclass
class ExtractiveAnswer:
    """The result of one `ExtractiveAnswerGenerator.generate()` call."""

    answer: str
    sources: list[str] = field(default_factory=list)
    supporting_sentences: list[str] = field(default_factory=list)
    grounded: bool = True


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]


def _bow(text: str) -> Counter:
    words = [w.lower() for w in _WORD_RE.findall(text) if w.lower() not in _STOPWORDS]
    return Counter(words)


def _cosine_similarity(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    shared = set(a) & set(b)
    dot = sum(a[w] * b[w] for w in shared)
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


class ExtractiveAnswerGenerator:
    """Scores every sentence in the retrieved context chunks against the
    question with bag-of-words cosine similarity (plain term overlap, no
    embedding model needed — simple, fast, and fully explainable, which
    matters for an extractive method whose whole value proposition is
    "you can see exactly why this sentence was picked"), and composes an
    answer from the top-scoring, deduplicated sentences with source
    citations.
    """

    def __init__(self, max_sentences: int = 3, min_similarity: float = 0.08):
        self.max_sentences = max_sentences
        self.min_similarity = min_similarity

    def generate(self, question: str, context_chunks: list[dict]) -> ExtractiveAnswer:
        """`context_chunks`: list of dicts with `text` and `source` keys
        (the shape produced by `rag_pipeline.retrieve()` from Milestone 17's
        `Collection.query()` results — see that module)."""
        if not context_chunks:
            return ExtractiveAnswer(
                answer="I don't have any retrieved context to answer this question from.",
                grounded=False,
            )

        q_bow = _bow(question)
        candidates: list[tuple[float, str, str]] = []  # (score, sentence, source)
        for chunk in context_chunks:
            for sentence in _split_sentences(chunk["text"]):
                score = _cosine_similarity(q_bow, _bow(sentence))
                if score > 0:
                    candidates.append((score, sentence, chunk["source"]))

        candidates.sort(key=lambda c: c[0], reverse=True)
        selected: list[tuple[float, str, str]] = []
        seen_sentences: set[str] = set()
        for score, sentence, source in candidates:
            if score < self.min_similarity:
                break
            if sentence in seen_sentences:
                continue
            selected.append((score, sentence, source))
            seen_sentences.add(sentence)
            if len(selected) >= self.max_sentences:
                break

        if not selected:
            return ExtractiveAnswer(
                answer=(
                    "The retrieved documents don't appear to contain information "
                    "relevant enough to answer this question confidently."
                ),
                sources=sorted({c["source"] for c in context_chunks}),
                grounded=False,
            )

        sentences = [s for _, s, _ in selected]
        sources = []
        for _, _, source in selected:
            if source not in sources:
                sources.append(source)

        answer = " ".join(sentences) + " [" + ", ".join(sources) + "]"
        return ExtractiveAnswer(
            answer=answer,
            sources=sources,
            supporting_sentences=sentences,
            grounded=True,
        )
