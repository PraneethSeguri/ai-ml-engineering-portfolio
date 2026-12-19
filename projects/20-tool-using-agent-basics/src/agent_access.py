"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-25/27: inserts
the `src/` directories of the two projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface:

  - `create_app`, the real, unmodified Milestone 25 Flask application
    factory (`projects/14-rag-api-service/src/app.py`) -- treated as the
    agent's one callable tool.
  - `load_builtin_corpus`, the real, unmodified Milestone 16 document
    loader (`projects/06-document-ingestion-chunking/src/loader.py`) --
    used only to *derive* the known-topic keyword set this project's
    `function_calling.py` routes on (from each document's real `title`),
    so routing can never silently drift from what the knowledge base
    actually indexes.

This project (Milestone 31) is additive like every prior one: it imports
both unchanged -- it does not edit Milestone 25 or Milestone 16 at all --
and puts a tool-using agent in front of the former, exactly as the
roadmap's Milestone 31 description names it: "a single-tool agent (e.g.
calculator or the Milestone 25 RAG API as a tool) with tested
function-calling/parsing."
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M06_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"
_M14_ROOT = _PORTFOLIO_ROOT / "14-rag-api-service"

for _p in (_M14_ROOT / "src", _M06_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app import create_app  # noqa: E402
from loader import load_builtin_corpus  # noqa: E402

__all__ = ["create_app", "load_builtin_corpus"]
