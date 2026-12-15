"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in detail in
`projects/07-vector-db-chunks/src/index_pipeline.py` and reused unchanged
by Milestones 19-23: inserts the `src/`/`data/` directories of the
projects this one depends on onto `sys.path` and re-exports the pieces
this project's own modules, scripts, and tests need under one stable
import surface, so no other module in this project has to know the real
on-disk layout of Milestones 02/07/08/09.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"

for _p in (
    _M02_ROOT / "src",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
    _M08_ROOT / "src",
    _M09_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from embeddings import EmbedderNotFittedError, SentenceEmbedder  # noqa: E402
from eval_queries import EVAL_QUERIES, EvalQuery  # noqa: E402
from pipeline import RagAnswer, RagPipeline  # noqa: E402

__all__ = [
    "EVAL_QUERIES",
    "EmbedderNotFittedError",
    "EvalQuery",
    "ExtractiveAnswerGenerator",
    "RagAnswer",
    "RagPipeline",
    "SentenceEmbedder",
]
