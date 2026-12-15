"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in detail in
`projects/07-vector-db-chunks/src/index_pipeline.py` and reused unchanged by
Milestones 19-22: inserts Milestone 19's and its dependencies' `src/`
directories onto `sys.path` and re-exports the pieces this project's own
modules, scripts, and tests need (`RagPipeline`, the M19 Flask
`QueryRequest` schema, M18's extractive scoring primitives, and M17's
16-query hand-labeled eval set) under one stable import surface.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (
    _THIS_PROJECT_ROOT / "data",
    _M09_ROOT / "src",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
    _M08_ROOT / "src",
    _M02_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from answer_generator import _bow, _cosine_similarity, _split_sentences  # noqa: E402
from eval_queries import EVAL_QUERIES, EvalQuery  # noqa: E402
from multi_doc_eval_queries import MULTI_DOC_EVAL_QUERIES, MultiDocEvalQuery  # noqa: E402
from pipeline import RagPipeline  # noqa: E402
from schemas import MAX_N_RESULTS, MIN_N_RESULTS, QueryRequest  # noqa: E402

__all__ = [
    "EVAL_QUERIES",
    "EvalQuery",
    "MAX_N_RESULTS",
    "MULTI_DOC_EVAL_QUERIES",
    "MIN_N_RESULTS",
    "MultiDocEvalQuery",
    "QueryRequest",
    "RagPipeline",
    "_bow",
    "_cosine_similarity",
    "_split_sentences",
]
