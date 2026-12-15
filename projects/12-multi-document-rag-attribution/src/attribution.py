"""Milestone 23: multi-document RAG with real per-source attribution.

**The gap this project closes, stated precisely.** Milestone 18's
`ExtractiveAnswerGenerator.generate()` (`projects/08-local-llm-generation/
src/answer_generator.py`) already scores every sentence in the retrieved
context chunks against the question and keeps `(score, sentence, source)`
triples internally (see its `candidates`/`selected` lists) -- but its
returned `ExtractiveAnswer` only exposes two *flattened* lists,
`sentences` and `sources`, with no way to tell which sentence came from
which source once they're flattened. Milestone 19's `RagAnswer` and its
Flask `/query` response inherit that same flattening. So even though the
retrieved context chunks already span multiple of Milestone 16's 5 source
documents whenever a question is genuinely cross-cutting (Milestone 17's
own eval set has one such query on record), the *API response itself*
never says so -- a caller can't tell "this answer drew on 2 documents, and
here's exactly which sentence came from which one" from the JSON alone.
That per-sentence, per-document attribution, surfaced as real structured
API output rather than a flattened list, is this milestone's actual
deliverable.

**Design choice: reuse M18's scoring primitives, don't reimplement them.**
`_bow`, `_cosine_similarity`, and `_split_sentences` are imported directly
from `answer_generator.py` (via `pipeline_access.py`) rather than copied,
so this project's sentence ranking is provably identical to Milestone 18's
-- any future change to that scoring logic is inherited here automatically
instead of silently drifting out of sync with a hand-copied duplicate.
What's new here is entirely the *grouping and attribution* layer on top:
keeping `doc_id` (not just the human-readable `source`/title string) through
scoring and selection, then grouping the selected sentences by the document
that produced each one.

**Why `doc_id`, not `source`/title, is the grouping key.** Milestone 19's
`RagPipeline.retrieve()` already documents (see that module's docstring)
that it cites each chunk's `title` metadata field as `source` because every
built-in document shares one literal `source` value (`"internal-notes"`) --
Milestone 18's own citation-bug fix. Titles are unique per document in this
5-document corpus today, so grouping by title would happen to work, but
grouping by `doc_id` is the actually-correct, collision-proof key (two
different documents could in principle share a title; they can never share
a `doc_id`), so that's what this module groups by, carrying the title along
purely for display.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean

from pipeline_access import _bow, _cosine_similarity, _split_sentences

DEFAULT_MAX_SENTENCES = 4
DEFAULT_MIN_SIMILARITY = 0.08


@dataclass
class SourceAttribution:
    """Every sentence the final answer actually used that came from one
    particular source document, plus that document's own relevance stats
    (so a caller can tell *how* relevant each contributing source was, not
    just that it contributed)."""

    doc_id: str
    title: str
    sentences: list[str] = field(default_factory=list)
    top_relevance: float = 0.0
    mean_relevance: float = 0.0

    @property
    def sentence_count(self) -> int:
        return len(self.sentences)

    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "sentences": list(self.sentences),
            "sentence_count": self.sentence_count,
            "top_relevance": round(self.top_relevance, 4),
            "mean_relevance": round(self.mean_relevance, 4),
        }


@dataclass
class AttributedAnswer:
    """The full result of one attributed, multi-document-aware answer:
    everything `MultiDocRagPipeline.ask()` and the Flask `/query` response
    below need to show not just *an* answer, but exactly which document(s)
    it was grounded in and which sentence came from which one."""

    question: str
    answer: str
    attributions: list[SourceAttribution] = field(default_factory=list)
    grounded: bool = True
    backend: str = "extractive_tfidf_attributed"

    @property
    def document_count(self) -> int:
        return len(self.attributions)

    @property
    def is_multi_document(self) -> bool:
        return self.document_count > 1

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "grounded": self.grounded,
            "backend": self.backend,
            "document_count": self.document_count,
            "is_multi_document": self.is_multi_document,
            "sources": [a.to_dict() for a in self.attributions],
        }


def generate_attributed_answer(
    question: str,
    context_chunks: list[dict],
    *,
    max_sentences: int = DEFAULT_MAX_SENTENCES,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
) -> AttributedAnswer:
    """`context_chunks`: the exact dict shape `RagPipeline.retrieve()`
    returns (`text`, `source`, `doc_id`, `distance`) -- see
    `projects/09-rag-pipeline/src/pipeline.py`.

    Scoring and selection (steps 1-2 below) are identical to Milestone 18's
    `ExtractiveAnswerGenerator.generate()`; the grouping into
    per-document `SourceAttribution`s (step 3) is what this project adds.
    """
    if not context_chunks:
        return AttributedAnswer(
            question=question,
            answer="I don't have any retrieved context to answer this question from.",
            attributions=[],
            grounded=False,
        )

    # Step 1: score every sentence in every retrieved chunk against the
    # question, keeping (score, sentence, doc_id, title) -- the same
    # scoring Milestone 18 does, but without discarding doc_id.
    q_bow = _bow(question)
    candidates: list[tuple[float, str, str, str]] = []
    for chunk in context_chunks:
        doc_id = chunk.get("doc_id") or chunk["source"]
        title = chunk["source"]
        for sentence in _split_sentences(chunk["text"]):
            score = _cosine_similarity(q_bow, _bow(sentence))
            if score > 0:
                candidates.append((score, sentence, doc_id, title))

    # Step 2: same highest-score-first, deduplicate-by-sentence-text,
    # threshold-and-cap selection Milestone 18 uses.
    candidates.sort(key=lambda c: c[0], reverse=True)
    selected: list[tuple[float, str, str, str]] = []
    seen_sentences: set[str] = set()
    for score, sentence, doc_id, title in candidates:
        if score < min_similarity:
            break
        if sentence in seen_sentences:
            continue
        selected.append((score, sentence, doc_id, title))
        seen_sentences.add(sentence)
        if len(selected) >= max_sentences:
            break

    if not selected:
        return AttributedAnswer(
            question=question,
            answer=(
                "The retrieved documents don't appear to contain information "
                "relevant enough to answer this question confidently."
            ),
            attributions=[],
            grounded=False,
        )

    # Step 3 (new in this project): group the selected sentences by the
    # document that produced each one, preserving each group's own
    # relevance stats, ordered by each group's own top relevance
    # (descending) -- a caller rendering this in a UI sees the most
    # relevant contributing source first, not an arbitrary retrieval order.
    groups: dict[str, dict] = {}
    group_order: list[str] = []
    for score, sentence, doc_id, title in selected:
        if doc_id not in groups:
            groups[doc_id] = {"title": title, "sentences": [], "scores": []}
            group_order.append(doc_id)
        groups[doc_id]["sentences"].append(sentence)
        groups[doc_id]["scores"].append(score)

    attributions = [
        SourceAttribution(
            doc_id=doc_id,
            title=groups[doc_id]["title"],
            sentences=groups[doc_id]["sentences"],
            top_relevance=max(groups[doc_id]["scores"]),
            mean_relevance=mean(groups[doc_id]["scores"]),
        )
        for doc_id in group_order
    ]
    attributions.sort(key=lambda a: a.top_relevance, reverse=True)

    ordered_sentences = [s for _, s, _, _ in selected]
    ordered_titles = []
    for a in attributions:
        if a.title not in ordered_titles:
            ordered_titles.append(a.title)
    answer_text = " ".join(ordered_sentences) + " [" + ", ".join(ordered_titles) + "]"

    return AttributedAnswer(
        question=question,
        answer=answer_text,
        attributions=attributions,
        grounded=True,
    )


__all__ = [
    "DEFAULT_MAX_SENTENCES",
    "DEFAULT_MIN_SIMILARITY",
    "AttributedAnswer",
    "SourceAttribution",
    "generate_attributed_answer",
]
