from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _PROJECT_ROOT.parent

# This project's own `src/`, plus Milestone 21's `src/` -- `test_traced_tool.py`
# and `test_observable_agent.py` import Milestone 21's `calculator_tool`
# directly (to build `FlakyTool`-style test doubles around the real
# `CalculatorTool`), not only via this project's own `observability_access.py`
# wiring, the same direct-import pattern Milestone 34's own
# `tests/conftest.py` uses for the identical reason.
for _p in (
    _PROJECT_ROOT / "src",
    _PORTFOLIO_ROOT / "21-multi-tool-agent" / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
