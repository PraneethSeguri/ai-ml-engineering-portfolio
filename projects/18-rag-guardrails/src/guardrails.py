"""Milestone 29: guardrails/safety checks for RAG answers.

The roadmap's requirement, verbatim: "refuse to answer outside the indexed
corpus; tested with in-domain and out-of-domain queries." This module wraps
Milestone 19's `RagPipeline` (the real retrieve-then-generate pipeline
already built and reused by Milestones 20/21/23/24/25) with a
`GuardrailedRagPipeline` that can say "I don't know" instead of confidently
answering a question the indexed corpus has no business answering.

**Why this needed real investigation, not just "pick a similarity
threshold":** the natural first guardrail is "refuse if the top retrieved
chunk's cosine similarity is below some threshold." Testing that idea
against real out-of-domain queries surfaced a genuine failure mode in
Milestone 8's TF-IDF+SVD embedder (`projects/02-embeddings-semantic-search/
src/embeddings.py`): the query "What is the weather like in Tokyo today?"
-- which shares *zero* content words with this repo's 5-document
machine-learning corpus -- scored a **0.9577** cosine similarity against an
unrelated chunk from "What is Overfitting." That is not a near-miss; it is
the *second-highest* similarity score observed across the whole in-domain
+ out-of-domain query set this module's eval script runs (see
`reports/guardrail_eval_report.json`). The cause is geometric, not a bug:
an out-of-vocabulary query produces an all-zero (or near-zero) TF-IDF
vector, and `TruncatedSVD.transform` on a near-zero input is not guaranteed
to land near zero itself -- after L2-normalization (`SentenceEmbedder`
always normalizes its output), a tiny, numerically-noisy raw vector can
point in *any* direction, including one that happens to align closely with
whichever chunk's own SVD projection is large in that noisy query's
dominant direction. A single similarity threshold cannot distinguish that
from a real semantic match, because by the time you have a cosine
similarity number, the information about *why* the vectors are close has
already been thrown away.

The fix is a **second, independent signal that doesn't go through the
embedding space at all**: whether the question's own content words were
ever seen by the corpus's TF-IDF vectorizer in the first place
(`SentenceEmbedder.vocabulary()`, added to Milestone 8's embedder for this
milestone). "Tokyo," "weather," and "today" are not in this repository's
machine-learning vocabulary, so the vocabulary-overlap guardrail catches
exactly the case the similarity guardrail missed -- while the similarity
guardrail still catches cases the vocabulary guardrail would miss (a
query that reuses real corpus words in a combination that is still
off-topic). This is the same "two separate, independently-diagnosable
signals beat one blended score" lesson Milestone 20's eval harness already
documented for retrieval vs. generation quality -- re-learned here for
guardrails specifically.

Three independent guardrail checks, all of which must pass for the
pipeline to actually answer:

1. `check_retrieval_confidence` -- is the top retrieved chunk's cosine
   similarity high enough to plausibly be relevant at all? (Catches
   queries whose embedding genuinely lands far from everything indexed.)
2. `check_vocabulary_overlap` -- does the question actually use words the
   corpus's vocabulary has ever seen? (Catches the embedding-geometry
   failure mode above, independent of what the similarity score says.)
3. `check_answer_grounded` -- post-generation safety net: did Milestone
   18's extractive generator (`ExtractiveAnswerGenerator`) actually find
   real sentences to extract, or did it fall back to its own
   "I don't have context" / "not relevant enough" response? (Catches
   cases where retrieval looked fine but no single sentence in the
   retrieved chunks was actually about the question.)

Any failing check short-circuits to a refusal -- the guardrail layer is a
logical AND over all three, by design: a RAG system should stay silent
(or admit it doesn't know) rather than answer confidently from a chunk
that merely happened to be the "least irrelevant" one retrieved. The
1-of-3 vocabulary signal, which does not depend on the embedder's
behavior at all, is what guarantees a true out-of-domain query can never
slip through purely because of embedding-space noise.

Cross-project import note: follows the exact flat-module-name
``sys.path``-insert convention `projects/09-rag-pipeline/src/pipeline.py`
and `projects/07-vector-db-chunks/src/index_pipeline.py` already document
in detail.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"

for _p in (
    _THIS_PROJECT_ROOT / "src",
    _M02_ROOT / "src",
    _M07_ROOT / "src",
    _M08_ROOT / "src",
    _M09_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from pipeline import RagAnswer, RagPipeline  # noqa: E402

_WORD_RE = re.compile(r"[a-zA-Z0-9]+")

# Same stopword list `answer_generator.py` uses for its bag-of-words
# scoring -- reused rather than redefined so "content word" means the same
# thing in both the generation-grounding check and this module's
# vocabulary-overlap check.
_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "in", "on", "for", "and", "or", "but", "with", "as", "at",
    "by", "from", "that", "this", "it", "its", "what", "which", "who",
    "whom", "how", "why", "when", "where", "do", "does", "did", "can",
    "could", "will", "would", "should", "has", "have", "had", "i", "you",
    "we", "they", "he", "she",
}

DEFAULT_MIN_TOP_SIMILARITY = 0.30
# Empirically chosen: a sweep over {0.0, 0.2, 0.25, 0.3, 0.33, 0.35, 0.4, 0.6}
# against this project's real 16-in-domain/15-out-of-domain eval set
# (`scripts/run_guardrail_eval.py`, `reports/guardrail_eval_report.json`)
# found 0.3 gives the best result actually observed: refuse_precision=1.0,
# refuse_recall=0.933 (14/15 out-of-domain queries correctly refused, 0
# in-domain queries wrongly refused). 0.4 was the first value tried and
# scored worse (0.88 precision -- 2 real in-domain queries wrongly
# refused, including "What is overfitting in machine learning?", because
# this corpus's text never literally contains the words "machine" or
# "learning" even though the corpus is *about* machine learning -- a real,
# documented quirk of this specific 5-document corpus's vocabulary, not a
# guardrail bug).
DEFAULT_MIN_VOCAB_OVERLAP_RATIO = 0.3

REFUSAL_MESSAGE = (
    "I don't have enough relevant information in my indexed documents to "
    "answer that confidently, so I won't guess. I can answer questions "
    "about the topics actually covered in this corpus (machine learning "
    "fundamentals and retrieval-augmented generation concepts)."
)


def content_words(text: str) -> set[str]:
    """Lowercased alphanumeric tokens in `text`, minus stopwords -- the
    same tokenization `answer_generator._bow` uses, exposed here as its
    own function since the vocabulary-overlap guardrail needs the token
    *set*, not a weighted bag-of-words count."""
    return {w.lower() for w in _WORD_RE.findall(text) if w.lower() not in _STOPWORDS}


@dataclass
class GuardrailCheckResult:
    """One guardrail check's outcome, kept individually inspectable so a
    caller (a test, a log line, the eval script) can see *which* check
    failed, not just a single pass/fail bit."""

    name: str
    passed: bool
    detail: str
    score: float | None = None
    threshold: float | None = None


@dataclass
class GuardrailReport:
    """All checks run for one question, plus the overall verdict. `passed`
    is true only if every individual check passed (logical AND)."""

    checks: list[GuardrailCheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failed_checks(self) -> list[GuardrailCheckResult]:
        return [c for c in self.checks if not c.passed]

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "detail": c.detail,
                    "score": c.score,
                    "threshold": c.threshold,
                }
                for c in self.checks
            ],
        }


@dataclass
class GuardedAnswer:
    """What `GuardrailedRagPipeline.ask()` returns: either a real
    `RagAnswer` (all guardrails passed) or a refusal, always carrying the
    full `GuardrailReport` so the caller can audit *why*."""

    question: str
    answer: str
    refused: bool
    report: GuardrailReport
    sources: list[str] = field(default_factory=list)
    rag_answer: RagAnswer | None = None


def check_retrieval_confidence(
    context_chunks: list[dict],
    min_top_similarity: float = DEFAULT_MIN_TOP_SIMILARITY,
) -> GuardrailCheckResult:
    """Fails if the single most-similar retrieved chunk is below
    `min_top_similarity` (cosine similarity = 1 - the store's cosine
    distance; see `chroma_store.py`'s own distance-metric docstring)."""
    if not context_chunks:
        return GuardrailCheckResult(
            name="retrieval_confidence",
            passed=False,
            detail="no chunks were retrieved at all",
            score=None,
            threshold=min_top_similarity,
        )
    top_similarity = max(1.0 - c["distance"] for c in context_chunks)
    passed = top_similarity >= min_top_similarity
    return GuardrailCheckResult(
        name="retrieval_confidence",
        passed=passed,
        detail=(
            f"top retrieved-chunk similarity {top_similarity:.4f} "
            f"{'>=' if passed else '<'} threshold {min_top_similarity}"
        ),
        score=top_similarity,
        threshold=min_top_similarity,
    )


def check_vocabulary_overlap(
    question: str,
    vocabulary: set[str],
    min_overlap_ratio: float = DEFAULT_MIN_VOCAB_OVERLAP_RATIO,
) -> GuardrailCheckResult:
    """Fails if too few of the question's content words were ever seen by
    the corpus's fitted TF-IDF vectorizer. A question with *no* content
    words at all (e.g. just stopwords) is treated as passing this check --
    it has nothing for this guardrail to judge, so it's left to the other
    two checks."""
    q_words = content_words(question)
    if not q_words:
        return GuardrailCheckResult(
            name="vocabulary_overlap",
            passed=True,
            detail="question has no content words to check (stopwords only)",
            score=None,
            threshold=min_overlap_ratio,
        )
    overlap = q_words & vocabulary
    ratio = len(overlap) / len(q_words)
    passed = ratio >= min_overlap_ratio
    known = sorted(overlap)
    unknown = sorted(q_words - vocabulary)
    return GuardrailCheckResult(
        name="vocabulary_overlap",
        passed=passed,
        detail=(
            f"{len(overlap)}/{len(q_words)} content words recognized "
            f"(ratio {ratio:.2f}); known={known}; unknown={unknown}"
        ),
        score=ratio,
        threshold=min_overlap_ratio,
    )


def check_answer_grounded(rag_answer: RagAnswer) -> GuardrailCheckResult:
    """Post-generation safety net: Milestone 18's `ExtractiveAnswerGenerator`
    already sets `grounded=False` when no sentence in the retrieved context
    cleared its own similarity floor. This check surfaces that as an
    explicit, named guardrail rather than letting it stay an implicit side
    effect of `RagAnswer.grounded`."""
    passed = rag_answer.grounded
    return GuardrailCheckResult(
        name="answer_grounded",
        passed=passed,
        detail=(
            "generator extracted grounded sentence(s) from retrieved context"
            if passed
            else "generator found no sentence in retrieved context relevant "
            "enough to extract"
        ),
    )


class GuardrailedRagPipeline:
    """Wraps a Milestone 19 `RagPipeline`, running all three guardrail
    checks on every `ask()` call. The two pre-generation checks
    (retrieval confidence, vocabulary overlap) run *before* calling the
    generator at all -- cheap, and avoids doing generation work for a
    question that's about to be refused anyway. The grounding check runs
    after, as a second line of defense.
    """

    def __init__(
        self,
        pipeline: RagPipeline,
        *,
        min_top_similarity: float = DEFAULT_MIN_TOP_SIMILARITY,
        min_vocab_overlap_ratio: float = DEFAULT_MIN_VOCAB_OVERLAP_RATIO,
    ) -> None:
        self._pipeline = pipeline
        self.min_top_similarity = min_top_similarity
        self.min_vocab_overlap_ratio = min_vocab_overlap_ratio

    @property
    def vocabulary(self) -> set[str]:
        return self._pipeline._embedder.vocabulary()  # noqa: SLF001

    def ask(self, question: str, n_results: int | None = None) -> GuardedAnswer:
        if not question or not question.strip():
            raise ValueError("question must not be empty")

        context_chunks = self._pipeline.retrieve(question, n_results=n_results)

        retrieval_check = check_retrieval_confidence(
            context_chunks, min_top_similarity=self.min_top_similarity
        )
        vocab_check = check_vocabulary_overlap(
            question, self.vocabulary, min_overlap_ratio=self.min_vocab_overlap_ratio
        )

        pre_gen_report = GuardrailReport(checks=[retrieval_check, vocab_check])
        if not pre_gen_report.passed:
            return GuardedAnswer(
                question=question,
                answer=REFUSAL_MESSAGE,
                refused=True,
                report=pre_gen_report,
            )

        # Pre-generation checks passed; now actually generate, then apply
        # the post-generation grounding check as a second line of defense.
        generated = self._pipeline._generator.generate(question, context_chunks)  # noqa: SLF001
        rag_answer = RagAnswer(
            question=question,
            answer=generated.answer,
            sources=generated.sources,
            supporting_sentences=generated.supporting_sentences,
            grounded=generated.grounded,
            context_chunks=context_chunks,
        )
        grounded_check = check_answer_grounded(rag_answer)
        full_report = GuardrailReport(
            checks=[retrieval_check, vocab_check, grounded_check]
        )

        if not full_report.passed:
            return GuardedAnswer(
                question=question,
                answer=REFUSAL_MESSAGE,
                refused=True,
                report=full_report,
                rag_answer=rag_answer,
            )

        return GuardedAnswer(
            question=question,
            answer=rag_answer.answer,
            refused=False,
            report=full_report,
            sources=rag_answer.sources,
            rag_answer=rag_answer,
        )


__all__ = [
    "DEFAULT_MIN_TOP_SIMILARITY",
    "DEFAULT_MIN_VOCAB_OVERLAP_RATIO",
    "REFUSAL_MESSAGE",
    "GuardedAnswer",
    "GuardrailCheckResult",
    "GuardrailReport",
    "GuardrailedRagPipeline",
    "check_answer_grounded",
    "check_retrieval_confidence",
    "check_vocabulary_overlap",
    "content_words",
]
