"""Milestone 44 depends directly on Milestone 40's real, unmodified Flask
app (`agent_api_app.create_app`) and its real tools (`CalculatorTool`,
`RagQueryTool`) -- this project drives load against that app, it does not
rebuild one. Same flat-module-name `sys.path`-insert convention every
cross-project import in this repo uses (see `projects/29-agent-api-service/
src/conversational_api_access.py`'s own docstring for the origin of this
pattern).
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M29_ROOT = PORTFOLIO_ROOT / "29-agent-api-service"

sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(M29_ROOT / "src"))
