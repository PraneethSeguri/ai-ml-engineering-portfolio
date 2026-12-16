"""Cross-project import wiring, the same flat-module ``sys.path``-insert
convention every RAG-phase project in this repo already documents and uses
(Milestones 17-24's own ``*_access.py``/``index_pipeline.py`` modules) --
specifically *not* ``import src.whatever``, which is what caused Milestone
15's capstone a real ``ModuleNotFoundError``: this project's own package
is also named ``src`` (every project in this repo names its package
``src``), and Python's module cache is keyed by dotted name, not
filesystem path. If this module did ``from src.chunker import
chunk_by_sentences``, the already-imported ``src`` entry in
``sys.modules`` (this project's own ``src`` package, loaded first because
the test files import ``from src.ingestion_queue_workflow import ...``)
would shadow Milestone 16's ``src``, and ``src.chunker`` would 404 inside
*this* project's own ``src`` package instead -- exactly the failure mode
reproduced and then fixed while building this milestone (see the project
README's "A real bug found" section).

The fix, matching Milestone 17's ``index_pipeline.py``: add Milestone 16's
``src``/``data`` *directories themselves* to ``sys.path`` (not the project
root) and import their modules by flat top-level name (``chunker``,
``loader``, ``corpus``), never prefixed with ``src.``/``data.``.
"""

from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M16_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"

for _p in (_M16_ROOT / "src", _M16_ROOT / "data"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chunker import chunk_by_sentences  # noqa: E402
from corpus import CORPUS  # noqa: E402
from loader import Document, DocumentValidationError, load_builtin_corpus  # noqa: E402

__all__ = [
    "CORPUS",
    "chunk_by_sentences",
    "Document",
    "DocumentValidationError",
    "load_builtin_corpus",
]
