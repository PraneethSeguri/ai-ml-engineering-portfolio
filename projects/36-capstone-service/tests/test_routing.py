"""Unit tests for `routing.classify_route` -- the Milestone 47 3-way router
decision, exercised directly (no graph involved) so the decision boundary
itself, including the adversarial cases the Milestone 46 design doc flagged
in advance, is pinned independently of the graph's control flow (tested
separately in `test_capstone_graph.py`).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from routing import (  # noqa: E402
    CALCULATE_ROUTE,
    CHITCHAT_ROUTE,
    DIAGNOSIS_ROUTE,
    RESEARCH_ROUTE,
    classify_route,
)

# --- The 3 synthetic intents the Milestone 46 design doc's Milestone 47
# spec calls for, plus the chitchat fallback -------------------------------


def test_arithmetic_expression_routes_to_calculate():
    assert classify_route("12 * 4 + 7") == CALCULATE_ROUTE


def test_arithmetic_sentence_routes_to_calculate():
    assert classify_route("What is 5 + 3?") == CALCULATE_ROUTE  # arithmetic wins even phrased as a question


def test_structured_diagnosis_request_routes_to_diagnosis():
    message = "Classify this patient: radius_mean=14.2, texture_mean=20.1, perimeter_mean=90.5"
    assert classify_route(message) == DIAGNOSIS_ROUTE


def test_diagnosis_request_with_clinical_noun_but_no_payload_still_routes_to_diagnosis():
    assert classify_route("Please diagnose this patient's tumor sample.") == DIAGNOSIS_ROUTE


def test_genuine_research_question_routes_to_research_question():
    assert classify_route("What is a vector database?") == RESEARCH_ROUTE


def test_greeting_routes_to_chitchat():
    assert classify_route("Hello there!") == CHITCHAT_ROUTE


def test_thanks_routes_to_chitchat():
    assert classify_route("Thanks, that's helpful.") == CHITCHAT_ROUTE


def test_empty_message_routes_to_chitchat():
    assert classify_route("") == CHITCHAT_ROUTE
    assert classify_route("   ") == CHITCHAT_ROUTE


# --- The adversarial "routing ambiguity" risk the Milestone 46 design doc
# flagged in advance under "What could go wrong" ---------------------------


def test_informational_question_about_the_clinical_domain_does_not_misroute_to_diagnosis():
    """The design doc's own example: 'a message that could plausibly be
    either a RAG question or a diagnosis request (e.g. "what does a high
    mean radius mean for a tumor?" -- informational, not a classification
    request)'. No action verb (classify/diagnose/predict) is present, and
    it's phrased as a question, so this must land on `research_question`,
    never `diagnosis_request`."""
    message = "What does a high mean radius mean for a tumor?"
    assert classify_route(message) == RESEARCH_ROUTE


def test_informational_question_using_a_diagnosis_verb_does_not_misroute_to_diagnosis():
    """A second, narrower instance of the same ambiguity class: the message
    *does* contain one of the diagnosis action verbs ("diagnose"), but it's
    phrased as a genuine information-seeking question about the domain in
    general, not a request to classify a specific patient/sample -- so it
    must still land on `research_question`."""
    message = "How do doctors diagnose breast cancer in general?"
    assert classify_route(message) == RESEARCH_ROUTE


def test_diagnosis_verb_with_clinical_noun_in_question_form_is_still_research_question():
    """Even with a clinical noun *and* an action verb both present, a
    question mark alone is enough to keep this out of the diagnosis route
    -- priority rule 2 in `routing.py`'s module docstring checks
    `looks_like_a_question` first, before the action-verb/noun check."""
    message = "Can you explain how you'd classify a tumor sample in theory?"
    assert classify_route(message) == RESEARCH_ROUTE


def test_action_verb_alone_with_no_clinical_noun_or_payload_is_not_diagnosis():
    """'predict' with neither a clinical noun nor a structured feature
    payload isn't enough on its own -- avoids a false positive on an
    unrelated use of the word (e.g. a request about forecasting)."""
    assert classify_route("Predict next quarter's revenue trend.") != DIAGNOSIS_ROUTE


def test_arithmetic_beats_a_clinical_noun_present_in_the_same_message():
    """Mirrors Milestone 32's own documented precedent
    (`test_message_with_both_a_math_expression_and_a_topic_keyword_
    prefers_calculator`), extended to a third tool: arithmetic wins even
    when a clinical-domain noun is also present."""
    message = "This patient's radius_mean is 14.2, so what is 14.2 + 1?"
    assert classify_route(message) == CALCULATE_ROUTE
