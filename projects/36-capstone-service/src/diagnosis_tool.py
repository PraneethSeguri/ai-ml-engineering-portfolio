"""Milestone 50 -- `DiagnosisTool`, the capstone's third real tool and
Phase 1's first appearance inside Phase 4: wires Project 01's real, trained
classifier (the Milestone 2 pipeline's best model, served behind the
Milestone 3 Flask API and hardened by Milestones 12/14) into
`capstone_graph.py`'s `diagnosis_request` branch, which has been a
deliberate `"[stub]"` since Milestone 47 specifically so this milestone
could wire in something real.

**Reuse, not reimplementation.** Exactly like `tools.py`'s `RagQueryTool`
(Milestone 31) wraps a sibling project's Flask app via `test_client()`
instead of importing its model/pipeline internals directly, this tool
wraps Project 01's `service.app.create_app()` the same way: one real,
in-process WSGI call per diagnosis request, so Project 01's own input
validation (Pydantic, `service/schemas.py`), rate limiting, request-size
limits, and structured JSON logging (Milestones 3/12/14) all genuinely run
on every call this tool makes -- not bypassed by reaching past the API
into `src.pipeline`/`src.features` directly. Project 01's own root
directory is added to `sys.path` below (not its `src/`), the exact same
one-line convention Milestones 14/19/29/34's own `*_access.py` modules
already use so `from service.middleware import ...`/`from service.logging_
config import ...` resolve -- this is the first time a downstream project
reuses Project 01's `service.app` itself, but the `sys.path` wiring that
makes it possible is not new.

**The genuinely new problem this milestone solves: structured input.**
Every other tool in this repo (`CalculatorTool`, `RagQueryTool`) takes one
short free-text string. A diagnosis request needs all 30 of the Breast
Cancer Wisconsin dataset's raw measurements (see `service.schemas.
RAW_FEATURE_NAMES`) -- `routing.py`'s own module docstring flagged this in
advance as "a genuinely new input-shape problem" when it added the
`_STRUCTURED_FEATURE_RE` routing signal ahead of this milestone.
`extract_feature_payload()` below is the real parser `routing.py` deferred:
it reads `key=value` pairs from free text (snake_case keys matching
`service.schemas.PredictionRequest`'s own field names, e.g.
`mean_radius=14.2`, the same snake_case `service.schemas._safe_attr_name()`
already derives from each raw column name) and turns them into the
`{raw_column_name: value}` payload `service.app`'s `/predict` endpoint
expects. This is a deliberate, documented scope boundary, not an
oversight: a real classification request needs the full feature vector
(there is no reasonable way to run a 30-feature logistic regression /
random forest model from a partial payload), so a message that supplies
only some of the 30 is a genuine, expected validation failure --
`DiagnosisTool.call()` reports exactly which named features are missing
rather than guessing or crashing, mirroring `_act_research_question`'s own
"never let a bad tool input crash the turn" discipline for the RAG branch
(see `test_research_question_rag_wiring.py`'s `_FailingRagTool`).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"
_M20_ROOT = _PORTFOLIO_ROOT / "20-tool-using-agent-basics"

for _p in (
    _M01_ROOT,  # so `from service.app import create_app` resolves
    _M20_ROOT / "src",  # ToolResult (Milestone 31's tool-result contract)
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from service.app import create_app  # noqa: E402
from service.schemas import RAW_FEATURE_NAMES  # noqa: E402
from tools import ToolResult  # noqa: E402

# RAW_FEATURE_NAMES' real, spaced column names ("mean radius") keyed by the
# snake_case name `service.schemas._safe_attr_name()` derives from each --
# i.e. exactly the field names `service.schemas.PredictionRequest` accepts
# via `populate_by_name`. Built once at import time, not per call.
_SNAKE_TO_RAW_NAME: dict[str, str] = {name.replace(" ", "_"): name for name in RAW_FEATURE_NAMES}

# A deliberately narrow extraction grammar (snake_case identifier, `=`,
# an optionally-signed decimal number) -- the same "narrow extraction,
# then validate against the real contract" discipline
# `multi_tool_planner.py`'s `_find_arithmetic_expression` and `routing.py`'s
# own `_STRUCTURED_FEATURE_RE` already use. This regex only decides which
# spans of the message are *candidate* `key=value` pairs; whether a given
# key is actually one of the 30 known features (and whether all 30 are
# present) is `DiagnosisTool.call()`'s job, not this function's.
_FEATURE_KV_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z_]*)\s*=\s*(-?\d+(?:\.\d+)?)\b")


def extract_feature_payload(message: str) -> dict[str, float]:
    """Extract every `snake_case_name=value` pair from `message` whose key
    matches one of Project 01's 30 raw feature names, returning a
    `{raw_column_name: value}` dict (e.g. `{"mean radius": 14.2}`) ready to
    hand to `DiagnosisTool.call()`. A key that doesn't match any known
    feature name is silently skipped here (not an error) -- an unknown
    key is indistinguishable from an ordinary word in the sentence that
    happens to be followed by "=" and a number (vanishingly rare in
    practice, but not this function's job to flag); `DiagnosisTool.call()`
    reports precisely which of the 30 *required* features are still
    missing after this extraction, which is the error message a caller
    actually needs to act on.

    Last occurrence wins for a repeated key, the same "later value
    overrides" convention Python's own `dict` literal/update semantics
    already use, so e.g. a message that restates a corrected value later
    in the same sentence behaves the way a human would expect.
    """
    payload: dict[str, float] = {}
    for key, value in _FEATURE_KV_RE.findall(message):
        raw_name = _SNAKE_TO_RAW_NAME.get(key.lower())
        if raw_name is not None:
            payload[raw_name] = float(value)
    return payload


class DiagnosisTool:
    """The capstone's third real tool (Milestone 50): one real,
    in-process Flask `test_client()` wrapping Project 01's `service.app`,
    built once and reused for every call -- same "build once, call many
    times" discipline `RagQueryTool.__init__` already follows for its own
    sibling-project Flask app.

    Unlike `CalculatorTool`/`RagQueryTool`, this tool is deliberately
    *not* registered with `MultiToolPlanner` (whose `__init__` hard-
    requires exactly `{CALCULATE_TOOL_NAME, RAG_TOOL_NAME}` -- see that
    class's own docstring): a diagnosis request is never part of
    Milestone 49's multi-step agent/planning path, so `capstone_graph.py`'s
    `act_node` calls this tool directly for the `diagnosis_request` route,
    the same direct-call shape `_act_research_question` already uses for
    `rag_tool` on the `research_question` route.
    """

    name = "diagnose_patient_sample"

    def __init__(self) -> None:
        self._app = create_app()
        self._client = self._app.test_client()

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        features = arguments.get("features")
        if not isinstance(features, dict):
            return ToolResult(
                tool_name=self.name,
                arguments=arguments,
                ok=False,
                error=(
                    "'features' argument must be a dict of "
                    "{raw_column_name: value} (see RAW_FEATURE_NAMES)"
                ),
            )

        missing = [name for name in RAW_FEATURE_NAMES if name not in features]
        if missing:
            return ToolResult(
                tool_name=self.name,
                arguments=arguments,
                ok=False,
                error=(
                    "missing required feature(s) for a diagnosis request: "
                    f"{missing}. A diagnosis request needs all 30 of Project "
                    "01's raw measurements as key=value pairs (e.g. "
                    "'mean_radius=14.2, mean_texture=20.1, ...')."
                ),
            )

        extra = sorted(set(features) - set(RAW_FEATURE_NAMES))
        payload = {name: features[name] for name in RAW_FEATURE_NAMES}

        response = self._client.post(
            "/predict", data=json.dumps(payload), content_type="application/json"
        )
        body = response.get_json(silent=True) or {}

        if response.status_code != 200:
            return ToolResult(
                tool_name=self.name,
                arguments=payload,
                ok=False,
                error=(
                    f"diagnosis API returned HTTP {response.status_code}: "
                    f"{body.get('error', body)}"
                ),
            )

        output = dict(body)
        if extra:
            # Not an error (the API itself would reject unknown fields,
            # but this tool only ever forwards the 30 known ones above) --
            # surfaced only so a caller/test can see a stray key was
            # ignored rather than silently used.
            output["ignored_unknown_features"] = extra

        return ToolResult(tool_name=self.name, arguments=payload, ok=True, output=output)

    def health_check(self) -> bool:
        return self._client.get("/health").status_code == 200
