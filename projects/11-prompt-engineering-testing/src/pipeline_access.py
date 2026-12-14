"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in detail in
`projects/07-vector-db-chunks/src/index_pipeline.py` (and reused unchanged
by Milestones 19-21): inserts Milestone 19's and its dependencies' `src/`
directories onto `sys.path` and re-exports `RagPipeline`/`build_default`
under one stable name this project's own modules, scripts, and tests can
import without each duplicating the path logic.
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
    _M09_ROOT / "src",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
    _M08_ROOT / "src",
    _M02_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from eval_queries import EVAL_QUERIES, EvalQuery  # noqa: E402
from pipeline import RagPipeline  # noqa: E402

__all__ = ["EVAL_QUERIES", "EvalQuery", "RagPipeline"]
