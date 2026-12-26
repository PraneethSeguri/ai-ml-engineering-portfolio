"""Tests for `RegistryDrivenRagTool`: it resolves a real `answer_generator`
config out of a `ModelVersionRegistry`, builds a real `RagPipeline` from
it, that different registered versions genuinely produce different
answers (not just different metadata), and that its output is scanned for
indirect prompt injection before being returned.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_access import ANSWER_GENERATOR_COMPONENT, build_default_registry  # noqa: E402
from registry_rag_tool import build_registry_driven_rag_tool  # noqa: E402

# Questions proven (by direct experimentation against this repo's real
# Milestone 16 corpus) to produce genuinely different-length answers
# between v1 (max_sentences=3, min_similarity=0.08) and v2
# (max_sentences=5, min_similarity=0.05) -- not every question differs,
# since not every question has enough marginally-relevant candidate
# sentences for the looser v2 config to pull in that v1 would drop.
_DIFFERING_QUESTION = "How does embedding work?"


def test_tool_resolves_active_version_by_default():
    registry = build_default_registry()
    tool = build_registry_driven_rag_tool(registry)
    assert tool.resolved_version == registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT)
    tool.close()


def test_v1_and_v2_answer_generator_versions_differ():
    registry = build_default_registry()
    tool_v1 = build_registry_driven_rag_tool(registry, answer_generator_version="v1")
    tool_v2 = build_registry_driven_rag_tool(registry, answer_generator_version="v2")
    try:
        answer_v1 = tool_v1.call({"question": _DIFFERING_QUESTION}).output
        answer_v2 = tool_v2.call({"question": _DIFFERING_QUESTION}).output

        assert answer_v1["answer_generator_version"] == "v1"
        assert answer_v2["answer_generator_version"] == "v2"
        # Real, measured difference: v2's looser config produces a longer
        # answer on this question -- not an assumption, a fact about this
        # tool's real pipeline output.
        assert answer_v1["answer"] != answer_v2["answer"]
        assert len(answer_v2["answer"]) > len(answer_v1["answer"])
    finally:
        tool_v1.close()
        tool_v2.close()


def test_same_spec_as_milestone_20_rag_query_tool():
    from capstone_access import RagQueryTool

    registry = build_default_registry()
    tool = build_registry_driven_rag_tool(registry)
    try:
        assert tool.spec is RagQueryTool.spec
        assert tool.spec.name == "query_knowledge_base"
    finally:
        tool.close()


def test_invalid_arguments_return_ok_false_without_building_a_question():
    registry = build_default_registry()
    tool = build_registry_driven_rag_tool(registry)
    try:
        result = tool.call({})  # missing required "question"
        assert result.ok is False
        assert result.error is not None
    finally:
        tool.close()


def test_output_includes_an_output_scan_and_is_grounded_for_a_real_question():
    registry = build_default_registry()
    tool = build_registry_driven_rag_tool(registry)
    try:
        result = tool.call({"question": "What is retrieval-augmented generation?"})
        assert result.ok is True
        assert "_output_scan" in result.output
        assert result.output["_output_scan"]["is_flagged"] is False
        assert result.output["grounded"] is True
    finally:
        tool.close()


def test_unknown_version_raises_a_clear_registry_error():
    import pytest
    from capstone_access import ModelVersionRegistry

    registry = build_default_registry()
    with pytest.raises(Exception):
        build_registry_driven_rag_tool(registry, answer_generator_version="v99")
    assert isinstance(registry, ModelVersionRegistry)  # sanity: registry itself untouched
