"""Sanity checks on the hand-labeled evaluation set itself (`data/eval_queries.py`)
-- catches an eval-set authoring mistake (a typo'd doc_id that would silently
never match anything, an empty relevant-set, a duplicate query) rather than
letting it quietly deflate the retrieval metrics without anyone noticing why.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data"))
M16_DATA = Path(__file__).resolve().parents[2] / "06-document-ingestion-chunking" / "data"
sys.path.insert(0, str(M16_DATA))

from corpus import CORPUS  # noqa: E402
from eval_queries import EVAL_QUERIES, all_corpus_doc_ids  # noqa: E402

REAL_CORPUS_DOC_IDS = {d["doc_id"] for d in CORPUS}


def test_at_least_one_query_per_real_corpus_document():
    # Every real document in Milestone 16's corpus should have at least one
    # eval query whose relevant set names it -- otherwise retrieval quality
    # for that document is never actually measured.
    referenced = all_corpus_doc_ids()
    assert REAL_CORPUS_DOC_IDS <= referenced


def test_every_referenced_doc_id_is_a_real_corpus_document():
    # The inverse check: no eval query accidentally references a doc_id that
    # doesn't exist in the real corpus (a typo that would silently never
    # match anything and deflate every metric for that query).
    referenced = all_corpus_doc_ids()
    assert referenced <= REAL_CORPUS_DOC_IDS


def test_every_query_has_at_least_one_relevant_doc_id():
    for eq in EVAL_QUERIES:
        assert len(eq.relevant_doc_ids) >= 1, f"query has no relevant docs: {eq.query!r}"


def test_every_query_is_non_empty_text():
    for eq in EVAL_QUERIES:
        assert eq.query.strip() != ""


def test_queries_are_unique():
    queries = [eq.query for eq in EVAL_QUERIES]
    assert len(queries) == len(set(queries))


def test_at_least_one_cross_cutting_multi_document_query_exists():
    # A realistic RAG eval set should include at least one query where more
    # than one document is a legitimate answer -- otherwise recall@k is
    # never actually exercised (it would trivially always equal 1.0 or 0.0).
    assert any(len(eq.relevant_doc_ids) > 1 for eq in EVAL_QUERIES)


def test_reasonable_number_of_eval_queries():
    # Not a strict requirement, just a sanity floor: too few queries would
    # make the aggregate hit-rate/precision/recall numbers too noisy to mean
    # much (e.g. 3 queries means each one is worth 33 percentage points).
    assert len(EVAL_QUERIES) >= 10
