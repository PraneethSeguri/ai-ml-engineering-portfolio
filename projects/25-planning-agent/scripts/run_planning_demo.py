"""Milestone 36 demo script: run a handful of real multi-step prompts (plus
a couple of single-step control prompts) through `PlanningAgent` and write
the full, real decomposition + per-sub-task + final-reply output to
`reports/planning_demo_report.json` -- the same "real numbers/output, not
invented" discipline every prior milestone's demo/benchmark script follows.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from planning_access import CalculatorTool, MultiToolPlanner, RagQueryTool  # noqa: E402
from planning_agent import build_default_planning_agent  # noqa: E402

DEMO_PROMPTS = [
    # Single-step control prompts -- confirm the pass-through behavior.
    "What is overfitting in machine learning?",
    "Compute 15 * 12",
    # Real multi-step prompts, one per decomposition strategy.
    "1. Compute 7 * 8 2. What is a text embedding? 3. Compute 100 / 5",
    "What is RAG; what is chunking?",
    "What is overfitting? What is data leakage?",
    "Compute 9 * 9 and then tell me what an embedding is",
    "What is train/test splitting and also compute 3 + 4",
    "Compute 6 * 7 and also what is your favorite color?",
]


def main() -> None:
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }
    agent = build_default_planning_agent(tools)

    runs = []
    for prompt in DEMO_PROMPTS:
        start = time.perf_counter()
        result = agent.run(prompt)
        elapsed_ms = (time.perf_counter() - start) * 1000
        runs.append({**result.to_dict(), "elapsed_ms": round(elapsed_ms, 3)})

    multi_step_count = sum(1 for r in runs if r["is_multi_step"])
    total_subtasks = sum(len(r["subtasks"]) for r in runs)
    all_subtasks_ok = all(sr["ok"] for r in runs for sr in r["subtask_results"])

    report = {
        "milestone": 36,
        "description": (
            "Planning agent: task-decomposition agent that breaks a "
            "multi-step request into sub-tasks, run on real multi-step "
            "prompts via PlanningAgent (wraps Milestone 34's unchanged "
            "error-recovery graph per sub-task)."
        ),
        "num_prompts": len(DEMO_PROMPTS),
        "num_multi_step_prompts": multi_step_count,
        "num_single_step_prompts": len(DEMO_PROMPTS) - multi_step_count,
        "total_subtasks_executed": total_subtasks,
        "all_subtasks_ok": all_subtasks_ok,
        "runs": runs,
    }

    reports_dir = Path(__file__).resolve().parents[1] / "reports"
    reports_dir.mkdir(exist_ok=True)
    out_path = reports_dir / "planning_demo_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")

    print(f"Ran {len(DEMO_PROMPTS)} prompts ({multi_step_count} multi-step, "
          f"{len(DEMO_PROMPTS) - multi_step_count} single-step), "
          f"{total_subtasks} total sub-tasks executed, all_subtasks_ok="
          f"{all_subtasks_ok}.")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
