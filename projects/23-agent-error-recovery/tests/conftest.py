from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _PROJECT_ROOT.parent

# This project's own `src/`, plus Milestone 22's and Milestone 21's `src/`
# directories -- `tests/test_recovery_graph.py` imports Milestone 22's
# `agent_graph` directly (for a side-by-side parity check against this
# milestone's `recovery_graph`) and Milestone 21's `calculator_tool`
# directly, not only via this project's own `recovery_access.py` wiring.
for _p in (
    _PROJECT_ROOT / "src",
    _PORTFOLIO_ROOT / "22-langgraph-agent" / "src",
    _PORTFOLIO_ROOT / "21-multi-tool-agent" / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
