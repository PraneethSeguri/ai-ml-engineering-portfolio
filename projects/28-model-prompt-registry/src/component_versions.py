"""The real, concrete versions this milestone registers -- two components,
two versions each, both grounded in artifacts this repo actually ships
(nothing invented purely to make the registry look busy):

`answer_generator` (Milestone 8's RAG answer backend):
  - `v1`: `max_sentences=3, min_similarity=0.08` -- the exact constructor
    defaults `ExtractiveAnswerGenerator.__init__` has shipped with since
    Milestone 8, and what every RAG answer from Milestones 8-38 has actually
    used. Registered as active, matching reality: this *is* what's live.
  - `v2`: `max_sentences=5, min_similarity=0.05` -- a real, looser/higher-
    recall tuning: more candidate sentences allowed through (lower
    similarity floor) and more of them kept in the final answer. A real
    trade-off, not a toy diff: v2 answers more completely on borderline
    questions at the cost of pulling in more marginally-relevant sentences.
    Registered but *not* activated, demonstrating the registry's core
    promise -- a new version can exist, be resolved explicitly by id or via
    `"latest"`, and be evaluated, without silently becoming what active
    callers get.

`decomposer_openers_prompt` (Milestone 36's task-decomposer strategy-6 word
list -- the closest thing this rule-based decomposer has to an LLM prompt):
  - `v1`: `SHIPPED_REQUEST_OPENERS`, read live from Milestone 36's own
    `task_decomposer` module (see `registry_access.py`) -- exactly what
    ships today. Registered as active.
  - `v2`: `v1` plus five more opener words (`summarize`, `explain`, `list`,
    `describe`, `compare`) that directly close the exact, named gap
    Milestone 36's own module docstring calls out as a known limitation:
    *"'What is RAG and summarize chunking' also isn't split, because
    'summarize' isn't in the opener list."* `tests/test_versioned_components.py`
    proves `v2` splits that exact sentence while `v1` still doesn't --
    not a hypothetical improvement, a verified fix to a documented gap.
"""
from __future__ import annotations

from registry import ModelVersionRegistry
from registry_access import SHIPPED_REQUEST_OPENERS
from versioned_components import ANSWER_GENERATOR_COMPONENT, DECOMPOSER_OPENERS_COMPONENT

ANSWER_GENERATOR_V1_CONFIG = {"max_sentences": 3, "min_similarity": 0.08}
ANSWER_GENERATOR_V2_CONFIG = {"max_sentences": 5, "min_similarity": 0.05}

DECOMPOSER_OPENERS_V2 = SHIPPED_REQUEST_OPENERS + (
    "summarize",
    "explain",
    "list",
    "describe",
    "compare",
)


def build_default_registry() -> ModelVersionRegistry:
    """Build and return a `ModelVersionRegistry` pre-populated with the real
    versions documented in this module's docstring. Each call returns a
    brand-new registry (no module-level shared singleton), the same
    "build fresh, don't share mutable global state" discipline Milestone 19's
    `RagPipeline.build_default()` and every agent-builder since establish.
    """
    registry = ModelVersionRegistry()

    registry.register(
        ANSWER_GENERATOR_COMPONENT,
        "v1",
        ANSWER_GENERATOR_V1_CONFIG,
        description="Shipped Milestone 8 defaults: 3 sentences, 0.08 similarity floor.",
    )
    registry.register(
        ANSWER_GENERATOR_COMPONENT,
        "v2",
        ANSWER_GENERATOR_V2_CONFIG,
        description="Higher-recall tuning: 5 sentences, 0.05 similarity floor.",
    )

    registry.register(
        DECOMPOSER_OPENERS_COMPONENT,
        "v1",
        SHIPPED_REQUEST_OPENERS,
        description="Shipped Milestone 36 opener word list.",
    )
    registry.register(
        DECOMPOSER_OPENERS_COMPONENT,
        "v2",
        DECOMPOSER_OPENERS_V2,
        description=(
            "Adds summarize/explain/list/describe/compare, closing Milestone 36's "
            "documented 'and summarize' recall gap."
        ),
    )

    return registry
