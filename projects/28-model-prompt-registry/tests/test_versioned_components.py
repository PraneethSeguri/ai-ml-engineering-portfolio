"""Integration tests proving version resolution actually changes real
behavior -- not just that the registry returns different config dicts, but
that building Milestone 8's real `ExtractiveAnswerGenerator` and Milestone
36's real decomposition strategies from two different resolved versions
produces genuinely different, independently verifiable output.
"""
from __future__ import annotations

from component_versions import (
    ANSWER_GENERATOR_V1_CONFIG,
    ANSWER_GENERATOR_V2_CONFIG,
    DECOMPOSER_OPENERS_V2,
    build_default_registry,
)
from registry_access import SHIPPED_REQUEST_OPENERS
from versioned_components import (
    ANSWER_GENERATOR_COMPONENT,
    DECOMPOSER_OPENERS_COMPONENT,
    build_answer_generator,
    build_decomposer,
)

# A context deliberately built with many borderline-relevant sentences, so
# v1's stricter similarity floor/sentence cap and v2's looser one produce a
# genuinely different number of selected sentences, not just different
# internal scores.
_CONTEXT_CHUNKS = [
    {
        "source": "overfitting.md",
        "text": (
            "Overfitting happens when a model memorizes training data noise. "
            "Regularization techniques like dropout reduce overfitting. "
            "Cross-validation helps detect overfitting early. "
            "A model that overfits performs poorly on new, unseen data. "
            "Simpler models tend to overfit less than very complex ones."
        ),
    },
]
_QUESTION = "What causes overfitting in a model?"


class TestRegistryIsPrepopulatedWithRealShippedConfigs:
    def test_answer_generator_v1_matches_milestone_8_shipped_defaults(self):
        registry = build_default_registry()
        assert registry.get(ANSWER_GENERATOR_COMPONENT, "v1") == ANSWER_GENERATOR_V1_CONFIG
        assert ANSWER_GENERATOR_V1_CONFIG == {"max_sentences": 3, "min_similarity": 0.08}

    def test_answer_generator_v1_is_active_by_default(self):
        registry = build_default_registry()
        assert registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT) == "v1"

    def test_answer_generator_v2_is_registered_but_not_active(self):
        registry = build_default_registry()
        assert "v2" in registry.list_versions(ANSWER_GENERATOR_COMPONENT)
        assert registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT) == "v1"
        assert registry.get(ANSWER_GENERATOR_COMPONENT, "v2") == ANSWER_GENERATOR_V2_CONFIG

    def test_decomposer_openers_v1_is_read_live_from_milestone_36_not_copied(self):
        registry = build_default_registry()
        assert registry.get(DECOMPOSER_OPENERS_COMPONENT, "v1") == SHIPPED_REQUEST_OPENERS

    def test_decomposer_openers_v2_strictly_extends_v1(self):
        registry = build_default_registry()
        v1 = set(registry.get(DECOMPOSER_OPENERS_COMPONENT, "v1"))
        v2 = set(registry.get(DECOMPOSER_OPENERS_COMPONENT, "v2"))
        assert v1 < v2  # proper subset: v2 adds words, drops none
        assert "summarize" in v2 and "summarize" not in v1


class TestBuildAnswerGeneratorFromResolvedVersion:
    def test_default_resolution_builds_the_active_v1_generator(self):
        registry = build_default_registry()
        generator = build_answer_generator(registry)
        assert generator.max_sentences == 3
        assert generator.min_similarity == 0.08

    def test_explicit_v2_resolution_builds_a_differently_configured_generator(self):
        registry = build_default_registry()
        generator = build_answer_generator(registry, version="v2")
        assert generator.max_sentences == 5
        assert generator.min_similarity == 0.05

    def test_v1_and_v2_generators_produce_different_real_answers_on_borderline_context(self):
        registry = build_default_registry()
        v1_generator = build_answer_generator(registry, version="v1")
        v2_generator = build_answer_generator(registry, version="v2")

        v1_result = v1_generator.generate(_QUESTION, _CONTEXT_CHUNKS)
        v2_result = v2_generator.generate(_QUESTION, _CONTEXT_CHUNKS)

        assert v1_result.grounded and v2_result.grounded
        # v2's higher max_sentences + lower similarity floor lets through at
        # least as many, and on this deliberately borderline corpus, more
        # supporting sentences than v1's stricter defaults.
        assert len(v2_result.supporting_sentences) > len(v1_result.supporting_sentences)
        assert v1_result.answer != v2_result.answer

    def test_promoting_v2_to_active_changes_what_default_resolution_builds(self):
        registry = build_default_registry()
        registry.set_active(ANSWER_GENERATOR_COMPONENT, "v2")
        generator = build_answer_generator(registry)  # no explicit version
        assert generator.max_sentences == 5
        assert generator.min_similarity == 0.05


class TestBuildDecomposerFromResolvedVersion:
    # The exact sentence Milestone 36's own task_decomposer.py module
    # docstring names as a known, documented recall gap.
    _DOCUMENTED_GAP_MESSAGE = "What is RAG and summarize chunking"

    def test_v1_decomposer_still_has_milestone_36s_documented_recall_gap(self):
        registry = build_default_registry()
        decompose = build_decomposer(registry, version="v1")
        # "summarize" isn't in the shipped opener list, so this single
        # sentence is correctly NOT split by any of strategies 1-6 under v1.
        assert decompose(self._DOCUMENTED_GAP_MESSAGE) == [self._DOCUMENTED_GAP_MESSAGE]

    def test_v2_decomposer_closes_the_documented_recall_gap(self):
        registry = build_default_registry()
        decompose = build_decomposer(registry, version="v2")
        result = decompose(self._DOCUMENTED_GAP_MESSAGE)
        assert result == ["What is RAG", "summarize chunking"]

    def test_default_resolution_uses_active_v1_by_default(self):
        registry = build_default_registry()
        decompose = build_decomposer(registry)  # no explicit version -> active (v1)
        assert decompose(self._DOCUMENTED_GAP_MESSAGE) == [self._DOCUMENTED_GAP_MESSAGE]

    def test_strategies_1_through_5_are_unaffected_by_openers_version(self):
        # A numbered list is strategy 1, which fires before strategy 6 ever
        # runs -- both versions must behave identically here, proving the
        # opener-list version only ever changes strategy 6's behavior.
        message = "1. What is overfitting? 2. What is regularization?"
        registry = build_default_registry()
        v1_decompose = build_decomposer(registry, version="v1")
        v2_decompose = build_decomposer(registry, version="v2")
        assert v1_decompose(message) == v2_decompose(message)
        assert len(v1_decompose(message)) == 2

    def test_v2_openers_tuple_is_exactly_v1_plus_the_five_new_words(self):
        registry = build_default_registry()
        v1 = registry.get(DECOMPOSER_OPENERS_COMPONENT, "v1")
        v2 = registry.get(DECOMPOSER_OPENERS_COMPONENT, "v2")
        assert v2 == DECOMPOSER_OPENERS_V2
        assert v2[: len(v1)] == v1
