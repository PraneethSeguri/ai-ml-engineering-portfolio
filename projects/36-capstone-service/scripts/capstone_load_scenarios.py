"""Milestone 55 -- real request shapes for the capstone load test, one per
route the capstone graph can take (``routing.py``'s 4-way decision:
calculate / diagnosis_request / research_question / chitchat).

Every message below is reused, not invented for this benchmark --
``CALCULATE_MESSAGE`` and ``CHITCHAT_MESSAGE`` are the exact strings
``tests/test_capstone_graph.py`` already asserts route to ``calculate``/
``chitchat``; ``RESEARCH_MESSAGES`` are the exact two questions
``tests/test_research_question_rag_wiring.py`` already proves produce
real, cited, differing answers through this project's own graph; the two
``_FEATURES`` dicts are the same real Breast Cancer Wisconsin ground-truth
rows ``tests/test_diagnosis_tool_wiring.py`` uses (one benign, one
malignant) -- so the diagnosis-routed load this benchmark drives is a real
prediction over real feature vectors, not a placeholder.

Unlike Milestone 40's agent API (session-based: ``POST /sessions`` then
``POST /sessions/<id>/messages``), the capstone's own ``POST /chat``
(Milestone 53) is stateless -- one message in, one reply out, no session
to create first -- so every workload here is a single ``timed_request``
call, not a multi-step session flow.
"""
from __future__ import annotations

import requests
from load_generator import timed_request
from metrics import RequestOutcome

CALCULATE_MESSAGE = "12 * 4 + 7"
CHITCHAT_MESSAGE = "Hello there!"
RESEARCH_MESSAGES: list[str] = [
    "What is retrieval-augmented generation?",
    "How does embedding work?",
]

# Real ground-truth Breast Cancer Wisconsin rows, verbatim from
# `tests/test_diagnosis_tool_wiring.py` (`_BENIGN_FEATURES`).
_BENIGN_FEATURES: dict[str, float] = {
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


def _feature_message(features: dict[str, float]) -> str:
    """Same `snake_case key=value` format `extract_feature_payload()`
    parses -- identical construction to
    `test_diagnosis_tool_wiring.py`'s own `pairs = ", ".join(...)` line."""
    pairs = ", ".join(f"{name.replace(' ', '_')}={value}" for name, value in features.items())
    return f"Classify this patient: {pairs}"


DIAGNOSIS_MESSAGE = _feature_message(_BENIGN_FEATURES)


def health_check_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    """The cheapest possible real request -- no graph traversal at all.
    Baseline to separate pure HTTP/Flask/rate-limiter overhead from real
    per-route compute time, same role as Milestone 44's own
    `health_check_workload`."""
    return [timed_request(session, "health", "GET", f"{base_url}/health")]


def calculate_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    return [
        timed_request(
            session, "calculate", "POST", f"{base_url}/chat", json={"message": CALCULATE_MESSAGE}
        )
    ]


def chitchat_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    return [
        timed_request(
            session, "chitchat", "POST", f"{base_url}/chat", json={"message": CHITCHAT_MESSAGE}
        )
    ]


def diagnosis_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    """Routes through the real trained classifier (Project 01's model via
    `DiagnosisTool`) -- the other candidate, alongside the RAG pipeline,
    for "most expensive real per-request compute" in this graph."""
    return [
        timed_request(
            session, "diagnosis", "POST", f"{base_url}/chat", json={"message": DIAGNOSIS_MESSAGE}
        )
    ]


def research_question_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    """Routes through the real Milestone 45 RAG pipeline -- alternates
    between the two real, differing research questions across calls from
    the same worker so a sustained run doesn't just repeat one cached-at-
    the-model-layer question (the pipeline itself has no response cache,
    but alternating is still the more realistic "different users ask
    different things" shape)."""
    outcomes: list[RequestOutcome] = []
    for message in RESEARCH_MESSAGES:
        outcomes.append(
            timed_request(
                session, "research_question", "POST", f"{base_url}/chat", json={"message": message}
            )
        )
    return outcomes


__all__ = [
    "CALCULATE_MESSAGE",
    "CHITCHAT_MESSAGE",
    "DIAGNOSIS_MESSAGE",
    "RESEARCH_MESSAGES",
    "health_check_workload",
    "calculate_workload",
    "chitchat_workload",
    "diagnosis_workload",
    "research_question_workload",
]
