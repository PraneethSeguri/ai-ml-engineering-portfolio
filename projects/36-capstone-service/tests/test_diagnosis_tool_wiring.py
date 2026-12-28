"""Milestone 50 -- dedicated integration tests for wiring Project 01's
real, trained classifier into this project's own
`route="diagnosis_request"` branch, mirroring Milestone 48's
`test_research_question_rag_wiring.py` structure for the RAG tool: a
real request produces a real prediction through *this project's own* top-
level graph (not just Project 01's own `service/test_service.py`), two
different ground-truth samples produce genuinely different predictions
(proving a live model, not a fixed string), the tool is built once and
reused per session, and a bad/incomplete tool input falls back to a safe
reply instead of crashing the turn.

`test_capstone_graph.py`'s `test_diagnosis_request_takes_the_diagnosis_
branch` and `test_diagnosis_request_with_missing_features_reports_which_
are_missing` already cover the two basic happy/error paths as part of the
full route matrix; this file goes deeper on the diagnosis-specific
behavior.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_access import DiagnosisTool, ToolResult, extract_feature_payload  # noqa: E402
from capstone_graph import (  # noqa: E402
    CapstoneGraphDeps,
    build_capstone_graph,
    run_capstone_turn,
)
from routing import DIAGNOSIS_ROUTE  # noqa: E402

# Two real, ground-truth rows from the Breast Cancer Wisconsin dataset
# (same provenance as Project 01's own `test_service.py`'s `sample_rows`
# fixture) -- one benign, one malignant -- so this file's tests assert
# against a real model's real predictions, not hand-picked numbers chosen
# to make a test pass.
_BENIGN_FEATURES = {
    "mean radius": 13.54,
    "mean texture": 14.36,
    "mean perimeter": 87.46,
    "mean area": 566.3,
    "mean smoothness": 0.09779,
    "mean compactness": 0.08129,
    "mean concavity": 0.06664,
    "mean concave points": 0.04781,
    "mean symmetry": 0.1885,
    "mean fractal dimension": 0.05766,
    "radius error": 0.2699,
    "texture error": 0.7886,
    "perimeter error": 2.058,
    "area error": 23.56,
    "smoothness error": 0.008462,
    "compactness error": 0.0146,
    "concavity error": 0.02387,
    "concave points error": 0.01315,
    "symmetry error": 0.0198,
    "fractal dimension error": 0.0023,
    "worst radius": 15.11,
    "worst texture": 19.26,
    "worst perimeter": 99.7,
    "worst area": 711.2,
    "worst smoothness": 0.144,
    "worst compactness": 0.1773,
    "worst concavity": 0.239,
    "worst concave points": 0.1288,
    "worst symmetry": 0.2977,
    "worst fractal dimension": 0.07259,
}
_MALIGNANT_FEATURES = {
    "mean radius": 17.99,
    "mean texture": 10.38,
    "mean perimeter": 122.8,
    "mean area": 1001.0,
    "mean smoothness": 0.1184,
    "mean compactness": 0.2776,
    "mean concavity": 0.3001,
    "mean concave points": 0.1471,
    "mean symmetry": 0.2419,
    "mean fractal dimension": 0.07871,
    "radius error": 1.095,
    "texture error": 0.9053,
    "perimeter error": 8.589,
    "area error": 153.4,
    "smoothness error": 0.006399,
    "compactness error": 0.04904,
    "concavity error": 0.05373,
    "concave points error": 0.01587,
    "symmetry error": 0.03003,
    "fractal dimension error": 0.006193,
    "worst radius": 25.38,
    "worst texture": 17.33,
    "worst perimeter": 184.6,
    "worst area": 2019.0,
    "worst smoothness": 0.1622,
    "worst compactness": 0.6656,
    "worst concavity": 0.7119,
    "worst concave points": 0.2654,
    "worst symmetry": 0.4601,
    "worst fractal dimension": 0.1189,
}


def _message_from_features(intro: str, features: dict[str, float]) -> str:
    pairs = ", ".join(f"{name.replace(' ', '_')}={value}" for name, value in features.items())
    return f"{intro}: {pairs}"


def test_extract_feature_payload_reads_every_known_snake_case_pair():
    message = _message_from_features("Classify this patient", _BENIGN_FEATURES)
    payload = extract_feature_payload(message)
    assert payload == _BENIGN_FEATURES


def test_extract_feature_payload_ignores_unknown_keys_and_keeps_last_value_for_repeats():
    message = "mean_radius=10.0 not_a_real_feature=5 mean_radius=14.2"
    payload = extract_feature_payload(message)
    assert payload == {"mean radius": 14.2}


def test_diagnosis_tool_call_rejects_a_non_dict_features_argument():
    tool = DiagnosisTool()
    result = tool.call({"features": "not a dict"})
    assert result.ok is False
    assert "must be a dict" in result.error


def test_diagnosis_tool_call_predicts_benign_for_a_real_benign_ground_truth_row():
    tool = DiagnosisTool()
    result = tool.call({"features": _BENIGN_FEATURES})
    assert result.ok is True
    assert result.output["predicted_label"] == "benign"
    assert 0.0 <= result.output["probability_benign"] <= 1.0


def test_diagnosis_tool_call_predicts_malignant_for_a_real_malignant_ground_truth_row():
    tool = DiagnosisTool()
    result = tool.call({"features": _MALIGNANT_FEATURES})
    assert result.ok is True
    assert result.output["predicted_label"] == "malignant"


def test_real_diagnosis_request_produces_a_real_prediction_through_this_graph(compiled_graph):
    """Mirrors Milestone 48's "through *this project's own* top-level
    graph" spec check: a real, complete feature payload, run through
    security_gate -> route -> act -> audit_output, produces a real
    prediction -- not a stub, and not asserted only against Project 01's
    own `service/test_service.py`."""
    message = _message_from_features("Classify this patient", _MALIGNANT_FEATURES)
    state = run_capstone_turn(compiled_graph, message)

    assert state["route"] == DIAGNOSIS_ROUTE
    assert "[stub]" not in state["final_reply"]
    assert "Predicted diagnosis: malignant" in state["final_reply"]
    assert state["output_scan"]["is_flagged"] is False


def test_two_different_ground_truth_samples_produce_genuinely_different_predictions(compiled_graph):
    """Proves a live, real model is actually being called per-request, not
    a cached/fixed reply -- the same discipline Milestone 48's own
    `test_different_research_questions_produce_genuinely_different_
    answers` uses for the RAG tool."""
    benign_state = run_capstone_turn(
        compiled_graph, _message_from_features("Classify this patient", _BENIGN_FEATURES)
    )
    malignant_state = run_capstone_turn(
        compiled_graph, _message_from_features("Classify this patient", _MALIGNANT_FEATURES)
    )
    assert benign_state["final_reply"] != malignant_state["final_reply"]
    assert "benign" in benign_state["final_reply"]
    assert "malignant" in malignant_state["final_reply"]


def test_diagnosis_tool_is_built_once_and_reused_across_turns(deps, compiled_graph):
    """`CapstoneGraphDeps.diagnosis_tool` is a per-session dependency --
    two different diagnosis_request turns against the same compiled graph
    must hit the exact same tool instance, not a fresh Flask app/model
    load per turn."""
    tool_before = deps.diagnosis_tool
    run_capstone_turn(
        compiled_graph, _message_from_features("Classify this patient", _BENIGN_FEATURES)
    )
    run_capstone_turn(
        compiled_graph, _message_from_features("Classify this patient", _MALIGNANT_FEATURES)
    )
    assert deps.diagnosis_tool is tool_before


class _FailingDiagnosisTool:
    """A fake `DiagnosisTool` stand-in that always reports a real tool
    failure (`ok=False`), so `_act_diagnosis_request`'s fallback-reply
    path (never crash the turn on a bad/unavailable tool) is exercised
    directly -- the same pattern Milestone 48's own `_FailingRagTool`
    uses for the research_question branch."""

    def call(self, arguments):
        return ToolResult(
            tool_name="diagnose_patient_sample",
            arguments=arguments,
            ok=False,
            error="simulated classifier-service failure for Milestone 50's fallback-path test",
        )


def test_diagnosis_tool_failure_falls_back_to_a_safe_reply_instead_of_crashing():
    from capstone_access import Tracer

    tracer = Tracer()
    deps = CapstoneGraphDeps(tracer=tracer, diagnosis_tool=_FailingDiagnosisTool())
    graph = build_capstone_graph(deps)

    message = _message_from_features("Classify this patient", _BENIGN_FEATURES)
    state = run_capstone_turn(graph, message)

    assert state["route"] == DIAGNOSIS_ROUTE
    assert state["blocked"] is False
    assert "couldn't produce a diagnosis" in state["final_reply"]
    assert "simulated classifier-service failure" in state["final_reply"]
    # The turn still completes and still gets audited -- a tool failure is
    # not a crash.
    assert "output_scan" in state
