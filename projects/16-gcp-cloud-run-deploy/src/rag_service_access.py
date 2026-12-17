"""Cross-project import wiring to Milestone 25's RAG API service
(`projects/14-rag-api-service`), the same flat-module ``sys.path``-insert
convention Milestone 17's ``index_pipeline.py`` and Milestone 26's
``queue_access.py`` already established and documented in this repo --
*not* ``import src.app``, which breaks for exactly the reason Milestone
26's own README/docstring spells out: every project in this repo names
its package ``src``, so Python's ``sys.modules`` cache (keyed by dotted
name, not filesystem path) would silently resolve ``src.app`` against
*this* project's own ``src`` package instead of Milestone 25's.

Fix: add Milestone 25's ``src`` directory itself to ``sys.path`` and
import its modules by flat top-level name (``app``), never prefixed with
``src.``.
"""

from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M25_ROOT = _PORTFOLIO_ROOT / "14-rag-api-service"
_M25_SRC = _M25_ROOT / "src"

if not _M25_SRC.is_dir():  # pragma: no cover - defensive, repo-layout guard
    raise RuntimeError(
        f"Expected Milestone 25's RAG API service at {_M25_SRC}, but it does "
        "not exist. This project deploys that service onto the Cloud Run "
        "emulator built here; it cannot run standalone."
    )

if str(_M25_SRC) not in sys.path:
    sys.path.insert(0, str(_M25_SRC))

from app import create_app  # noqa: E402

__all__ = ["create_app"]
