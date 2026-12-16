"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-24: inserts
the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the pieces this project's own modules, scripts,
and tests need under one stable import surface, so no other module in this
project has to know the real on-disk layout of Milestones 02/07/08/09/10.

This project (Milestone 25) is additive like every prior one: it imports
Milestone 19's `RagPipeline` and Milestone 21's `LangChainRagApp` unchanged
-- it does not edit either -- and puts one hardened API in front of both.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"
_M10_ROOT = _PORTFOLIO_ROOT / "10-langchain-rag"

for _p in (
    _M01_ROOT,  # so `from service.middleware import ...` / `from service.logging_config import ...` resolve
    _M02_ROOT / "src",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
    _M08_ROOT / "src",
    _M09_ROOT / "src",
    _M10_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chain import LangChainRagApp  # noqa: E402
from chain import build_default as build_default_lcel  # noqa: E402
from pipeline import RagAnswer, RagPipeline  # noqa: E402
from service.logging_config import configure_logging, monotonic_ms, new_request_id  # noqa: E402
from service.middleware import RateLimiter, RateLimitExceededError  # noqa: E402

__all__ = [
    "LangChainRagApp",
    "RagAnswer",
    "RagPipeline",
    "RateLimitExceededError",
    "RateLimiter",
    "build_default_lcel",
    "configure_logging",
    "monotonic_ms",
    "new_request_id",
]
