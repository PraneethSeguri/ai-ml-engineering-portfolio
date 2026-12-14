"""Real end-to-end integration tests: run the actual `RagPipeline`
(Milestone 19) against all 4 prompt variants over all 16 of Milestone 17's
real hand-labeled eval questions, through the real render -> extract ->
validate chain -- the actual "test suite that checks LLM output
structure/constraints across prompt variants" Milestone 22 is for.
Nothing here is mocked: real retrieval, real extractive generation, real
rendering, real JSON extraction, real schema validation.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from contract_tester import run_contract_tests  # noqa: E402
from pipeline_access import EVAL_QUERIES, RagPipeline  # noqa: E402
from prompts import PROMPT_VARIANTS, VARIANTS_BY_NAME  # noqa: E402

QUESTIONS = [eq.query for eq in EVAL_QUERIES]

# Explicit, schema-aware prompt variants a real downstream service could
# actually trust to return machine-parseable structured output.
STRICT_VARIANT_NAMES = ["strict_json_only", "json_code_block", "json_with_preamble"]


@pytest.fixture(scope="module")
def pipeline():
    p = RagPipeline.build_default()
    yield p
    p.close()


@pytest.fixture(scope="module")
def results(pipeline):
    return run_contract_tests(pipeline, QUESTIONS, PROMPT_VARIANTS)


def test_real_eval_set_has_the_expected_16_questions() -> None:
    # A sanity check that this project is really exercising Milestone 17's
    # full real hand-labeled set, not a truncated or stale copy.
    assert len(QUESTIONS) == 16
    assert len(set(QUESTIONS)) == 16


def test_every_variant_was_run_against_every_question(results) -> None:
    for variant in PROMPT_VARIANTS:
        assert results[variant.name].total == len(QUESTIONS)


@pytest.mark.parametrize("variant_name", STRICT_VARIANT_NAMES)
def test_explicit_json_variants_meet_a_real_100_percent_quality_bar(
    results, variant_name
) -> None:
    """The real quality-bar assertion this milestone's own roadmap entry
    is about: a prompt that is explicit about the exact JSON schema should
    reliably produce machine-parseable, schema-valid output, across every
    one of the 16 real questions -- not just on average."""
    result = results[variant_name]
    assert result.parse_rate == 1.0, (
        f"{variant_name}: expected 100% parse rate, got {result.parse_rate:.2%}; "
        f"failures: {result.to_report_dict()['failures']}"
    )
    assert result.schema_valid_rate == 1.0, (
        f"{variant_name}: expected 100% schema-valid rate, got "
        f"{result.schema_valid_rate:.2%}; failures: {result.to_report_dict()['failures']}"
    )


def test_strict_json_only_variant_only_ever_needs_the_direct_strategy(results) -> None:
    # The strongest, most explicit instruction should never need the
    # fallback extraction strategies at all -- a real, checkable signal
    # that the "respond with ONLY JSON, nothing else" wording is doing
    # exactly what it claims to.
    report = results["strict_json_only"].to_report_dict()
    assert report["strategies_used"] == ["direct"]


def test_json_code_block_variant_always_uses_the_fenced_strategy(results) -> None:
    report = results["json_code_block"].to_report_dict()
    assert report["strategies_used"] == ["fenced"]


def test_json_with_preamble_variant_always_needs_the_brace_span_fallback(results) -> None:
    # This is the real, useful finding a robust parser earns its keep for:
    # a schema-explicit-but-format-loose instruction never satisfies the
    # cheap "direct" strategy, so without strategy 3 this variant's real
    # 100% schema-valid rate above would instead be a real 0%.
    report = results["json_with_preamble"].to_report_dict()
    assert report["strategies_used"] == ["brace_span"]


def test_vague_natural_language_variant_measurably_fails_the_contract(results) -> None:
    """The real negative-control finding this milestone's test suite is
    specifically meant to surface: a prompt that never mentions the JSON
    schema at all should measurably, substantially under-perform the
    explicit variants above -- not merely "not perfect", but clearly worse,
    across all 16 real questions."""
    result = results["loose_natural_language"]
    assert result.parse_rate == 0.0, (
        "expected the vague variant to produce zero machine-parseable "
        f"outputs; got parse_rate={result.parse_rate:.2%}"
    )
    strict_min_rate = min(results[name].parse_rate for name in STRICT_VARIANT_NAMES)
    assert result.parse_rate < strict_min_rate


def test_every_failure_entry_carries_enough_detail_to_diagnose_without_rerunning(
    results,
) -> None:
    vague_report = results["loose_natural_language"].to_report_dict()
    assert vague_report["failures"], "expected the vague variant to have real failures logged"
    for failure in vague_report["failures"]:
        assert failure["question"]
        assert failure["parse_ok"] is False
        assert failure["parse_error"]


def test_variants_by_name_covers_every_result_key(results) -> None:
    assert set(results) == set(VARIANTS_BY_NAME)


def test_contract_tester_calls_pipeline_ask_once_per_question_not_per_variant(
    pipeline, monkeypatch
) -> None:
    """Regression test for a real correctness requirement stated in
    `contract_tester.py`'s own docstring: each question's real pipeline
    answer must be computed once and reused across all variants, not
    re-asked per variant (which would be wasteful, and would make
    variant-to-variant comparisons on the same question unsound if a
    future generator were ever non-deterministic)."""
    call_count = {"n": 0}
    real_ask = pipeline.ask

    def counting_ask(question, *args, **kwargs):
        call_count["n"] += 1
        return real_ask(question, *args, **kwargs)

    monkeypatch.setattr(pipeline, "ask", counting_ask)
    two_questions = QUESTIONS[:2]
    run_contract_tests(pipeline, two_questions, PROMPT_VARIANTS)
    assert call_count["n"] == len(two_questions)
