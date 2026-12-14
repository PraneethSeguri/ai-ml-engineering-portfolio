"""Milestone 22: `run_contract_tests()` -- runs every prompt variant against
a real set of questions through a real `RagPipeline` (Milestone 19), and
measures, per variant, how often the resulting "LLM output" text (1)
yields *any* parseable JSON at all, and (2) satisfies the full structured-
answer schema (`schema.py`). This is the real test-suite-across-prompt-
variants deliverable `ROADMAP.md` asks for, as one reusable module both
`scripts/run_prompt_variant_tests.py` and `tests/test_contract_integration.py`
call against the same real pipeline and real eval questions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from output_parser import extract_json
from prompts import PromptVariant
from schema import validate_structured_answer
from structured_llm import render_structured_output


@dataclass
class QueryOutcome:
    """The full, real trace for one (variant, question) pair -- kept in
    full (not just pass/fail) so a failure can be diagnosed from the report
    alone."""

    question: str
    raw_output: str
    parse_ok: bool
    parse_strategy: str | None
    parse_error: str | None
    schema_valid: bool
    schema_errors: list[str]


@dataclass
class VariantResult:
    """Aggregate results for one prompt variant across every question it
    was run against."""

    variant_name: str
    outcomes: list[QueryOutcome] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.outcomes)

    @property
    def parse_rate(self) -> float:
        if not self.outcomes:
            return 0.0
        return sum(1 for o in self.outcomes if o.parse_ok) / len(self.outcomes)

    @property
    def schema_valid_rate(self) -> float:
        if not self.outcomes:
            return 0.0
        return sum(1 for o in self.outcomes if o.schema_valid) / len(self.outcomes)

    def to_report_dict(self) -> dict[str, Any]:
        return {
            "variant_name": self.variant_name,
            "total": self.total,
            "parse_rate": self.parse_rate,
            "schema_valid_rate": self.schema_valid_rate,
            "strategies_used": sorted(
                {o.parse_strategy for o in self.outcomes if o.parse_strategy is not None}
            ),
            "failures": [
                {
                    "question": o.question,
                    "parse_ok": o.parse_ok,
                    "parse_error": o.parse_error,
                    "schema_errors": o.schema_errors,
                }
                for o in self.outcomes
                if not o.parse_ok or not o.schema_valid
            ],
        }


def run_contract_tests(
    pipeline: Any,
    questions: list[str],
    variants: list[PromptVariant],
) -> dict[str, VariantResult]:
    """For each variant, for each question: run the real pipeline once
    (`pipeline.ask(question)`), render that real answer under the variant's
    formatting instruction, try to extract JSON from the rendered text, and
    validate it against the schema. One real `pipeline.ask()` call per
    question is reused across all variants for that question (an
    `ask()`-per-(variant, question) call would be wasteful and, worse,
    would let a non-deterministic future generator make results
    incomparable across variants for the same question) -- see
    `_run_single_question_once` below.
    """
    results = {v.name: VariantResult(variant_name=v.name) for v in variants}

    for question in questions:
        answer = pipeline.ask(question)
        for variant in variants:
            raw_output = render_structured_output(
                variant,
                question=question,
                answer=answer.answer,
                sources=answer.sources,
                grounded=answer.grounded,
            )
            extraction = extract_json(raw_output)
            if extraction.ok:
                validation = validate_structured_answer(extraction.value)
                schema_valid = validation.valid
                schema_errors = validation.errors
            else:
                schema_valid = False
                schema_errors = []

            results[variant.name].outcomes.append(
                QueryOutcome(
                    question=question,
                    raw_output=raw_output,
                    parse_ok=extraction.ok,
                    parse_strategy=extraction.strategy,
                    parse_error=extraction.error,
                    schema_valid=schema_valid,
                    schema_errors=schema_errors,
                )
            )

    return results


__all__ = ["QueryOutcome", "VariantResult", "run_contract_tests"]
