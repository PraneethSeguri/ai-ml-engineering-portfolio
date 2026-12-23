"""Real, end-to-end demo of the Milestone 39 model/prompt version registry:
builds the default registry, resolves both components three different ways
(active/default, explicit exact version, "latest"), shows the real
behavioral difference between versions on real inputs, demonstrates
promoting a new version to active, and finally rolls back -- writing the
whole walkthrough to `reports/registry_demo_report.json` as real, replayable
output (never hand-written).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
_SRC_DIR = _THIS_DIR.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from component_versions import ANSWER_GENERATOR_COMPONENT, build_default_registry  # noqa: E402
from versioned_components import build_answer_generator, build_decomposer  # noqa: E402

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
_GAP_MESSAGE = "What is RAG and summarize chunking"


def _section_resolution_modes(registry) -> dict:
    return {
        "active_version_id": registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT),
        "resolve_default_version": registry.resolve(ANSWER_GENERATOR_COMPONENT).version,
        "resolve_exact_v1_version": registry.resolve(ANSWER_GENERATOR_COMPONENT, "v1").version,
        "resolve_exact_v2_version": registry.resolve(ANSWER_GENERATOR_COMPONENT, "v2").version,
        "resolve_latest_version": registry.resolve(ANSWER_GENERATOR_COMPONENT, "latest").version,
        "note": (
            "'latest' already equals 'v2' here even though active is still 'v1' -- "
            "v2 exists and is resolvable by id/'latest', but was never promoted."
        ),
    }


def _section_answer_generator_behavior(registry) -> dict:
    v1 = build_answer_generator(registry, "v1")
    v2 = build_answer_generator(registry, "v2")
    v1_result = v1.generate(_QUESTION, _CONTEXT_CHUNKS)
    v2_result = v2.generate(_QUESTION, _CONTEXT_CHUNKS)
    return {
        "question": _QUESTION,
        "v1_config": {"max_sentences": v1.max_sentences, "min_similarity": v1.min_similarity},
        "v2_config": {"max_sentences": v2.max_sentences, "min_similarity": v2.min_similarity},
        "v1_answer": v1_result.answer,
        "v1_sentence_count": len(v1_result.supporting_sentences),
        "v2_answer": v2_result.answer,
        "v2_sentence_count": len(v2_result.supporting_sentences),
    }


def _section_decomposer_behavior(registry) -> dict:
    v1_decompose = build_decomposer(registry, "v1")
    v2_decompose = build_decomposer(registry, "v2")
    return {
        "message": _GAP_MESSAGE,
        "v1_result": v1_decompose(_GAP_MESSAGE),
        "v2_result": v2_decompose(_GAP_MESSAGE),
        "note": (
            "v1 is the shipped Milestone 36 opener list and does not split this "
            "message (documented limitation); v2 adds 'summarize' and splits it."
        ),
    }


def _section_promote_and_rollback(registry) -> dict:
    before = registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT)
    registry.set_active(ANSWER_GENERATOR_COMPONENT, "v2")
    after_promote = registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT)
    default_generator_after_promote = build_answer_generator(registry)
    registry.set_active(ANSWER_GENERATOR_COMPONENT, "v1")  # rollback
    after_rollback = registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT)
    return {
        "active_before": before,
        "active_after_promoting_v2": after_promote,
        "default_build_max_sentences_after_promotion": (
            default_generator_after_promote.max_sentences
        ),
        "active_after_rollback_to_v1": after_rollback,
    }


def main() -> None:
    registry = build_default_registry()

    report = {
        "components": {
            name: {
                "versions": list(registry.list_versions(name)),
                "active": registry.get_active_version_id(name),
            }
            for name in registry.list_components()
        },
        "resolution_modes_demo": _section_resolution_modes(registry),
        "answer_generator_behavior_demo": _section_answer_generator_behavior(registry),
        "decomposer_behavior_demo": _section_decomposer_behavior(registry),
        "promote_and_rollback_demo": _section_promote_and_rollback(registry),
    }

    reports_dir = _THIS_DIR.parent / "reports"
    reports_dir.mkdir(exist_ok=True)
    out_path = reports_dir / "registry_demo_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")

    print(f"Wrote {out_path}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
