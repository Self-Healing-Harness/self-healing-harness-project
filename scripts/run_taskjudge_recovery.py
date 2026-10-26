#!/usr/bin/env python3
"""Per-task recovery for the four Task/Judge cases, using case-specific methods.

- Elevate (Apartments.com) and Belo Horizonte (AccuWeather): evidence-gated rerun
  with the action budget raised to 30 steps.
- Beryllium (PhET): the task is rewritten to be non-contradictory, then rerun with
  the standard evidence-gated Task/Judge method.
- Miami (Expedia): assigned to a human-in-the-loop handoff; not rerun automatically.

Artifacts are written into results/recovery_current_20/<task_id> so the dashboard
(`_recovery_91`) and findings pick them up alongside the other recovery runs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.baselines.browser_use import run_browser_use_task
from src.harness.config import RESULTS_DIR, ensure_dirs
from src.harness.judge import evaluate
from src.harness.tasks import load_tasks
from src.healing.cause_recovery import RECOVERY_METHODS

PROJECT_ROOT = Path(__file__).parent.parent
OUTPUT_GROUP = "recovery_current_20"
TASK_FILE = PROJECT_ROOT / "data" / "evaluation_set.json"
TASK_JUDGE_INSTRUCTION = str(RECOVERY_METHODS["Task/Judge"]["instruction"])

NOW = lambda: datetime.now(timezone.utc).isoformat()

# Case-specific recovery configuration.
CASES = {
    "d7c955b47af68e01766fa86d0bee08a7": {  # Elevate / Apartments.com
        "variant": "task_judge_budget_30",
        "max_steps": 30,
        "instruction": TASK_JUDGE_INSTRUCTION
        + " You have a maximum of 30 steps; prioritize reaching the specific requested item and reserve "
        "the final steps to verify it before finishing.",
    },
    "853afd530c72f4b00ffc32ae854efaf8": {  # Belo Horizonte / AccuWeather
        "variant": "task_judge_budget_30",
        "max_steps": 30,
        "instruction": TASK_JUDGE_INSTRUCTION
        + " You have a maximum of 30 steps; prioritize reaching the specific requested item and reserve "
        "the final steps to verify it before finishing.",
    },
    "1ab384fb3a791edfb410213cc6b82151": {  # Beryllium / PhET -> rewritten task
        "variant": "task_judge_task_rewritten",
        "max_steps": None,
        "instruction": TASK_JUDGE_INSTRUCTION,
        "rewritten_task": (
            "Show me the result of a proton emission decay for a Carbon nucleus with 6 protons "
            "and 4 neutrons in the simulation."
        ),
        "rewrite_reason": (
            "Original task named 'Beryllium' with 6 protons; Beryllium has 4 protons, so 6 protons + "
            "4 neutrons is Carbon-10. The element was corrected to Carbon to match the stated nucleon "
            "counts, removing the contradiction."
        ),
    },
}

HUMAN_CASE = {
    "1ab384fb3a791edfb410213cc6b82151": False,
}
MIAMI = "e43cbc8a0bf9e999884928d11006f894"  # handled as a human handoff


def task_record(task_id: str):
    return next((item for item in load_tasks(TASK_FILE) if item["task_id"] == task_id), None)


def run_browser_case(task_id: str, cfg: dict, headless: bool) -> dict:
    task = task_record(task_id)
    if task is None:
        raise SystemExit(f"Task {task_id} not in {TASK_FILE}")
    description = cfg.get("rewritten_task") or task.get("task") or task.get("confirmed_task")
    output_dir = RESULTS_DIR / OUTPUT_GROUP / task_id
    output_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "task_id": task_id,
        "human_cause": "Task/Judge",
        "label_source": "data/annotations/all_40_failures.xlsx#Human Label",
        "mode": "browser_rerun",
        "recovery_variant": cfg["variant"],
        "max_steps": cfg["max_steps"],
        "policy": cfg["instruction"],
        "baseline_artifact": f"results/browser_use/{task_id}",
        "started_at": NOW(),
    }
    if cfg.get("rewritten_task"):
        record["original_task"] = task.get("task")
        record["rewritten_task"] = cfg["rewritten_task"]
        record["rewrite_reason"] = cfg["rewrite_reason"]

    run_options = dict(
        reference_length=task.get("reference_length"),
        headless=headless,
        task_dir=output_dir,
        recovery_instructions=cfg["instruction"],
        condition="browser_use_deterministic_recovery",
        recovery_metadata={
            "human_cause": "Task/Judge",
            "mode": "browser_rerun",
            "policy": cfg["instruction"],
            "recovery_variant": cfg["variant"],
            "retry_count": 1,
        },
        som_overlay=True,
    )
    if cfg["max_steps"] is not None:
        run_options["max_steps"] = cfg["max_steps"]

    outcome = asyncio.run(run_browser_use_task(
        task_id, description, task.get("website") or task.get("start_url"), **run_options,
    ))
    result = outcome["result"]
    execution_text = " ".join(
        str(step.get("execution_result") or "") for step in result.get("action_history", [])
    ).lower()
    provider_blocked = "error code: 402" in execution_text or "requires more credits" in execution_text
    screenshots = list((output_dir / "trajectory").glob("*.png"))
    judgment = evaluate(task_id, description, task_dir=output_dir) if screenshots and not provider_blocked else {
        "pass": False, "reasoning": "No screenshots produced", "failure_type": "environment",
    }
    if provider_blocked:
        judgment["reasoning"] = "Provider capacity block (HTTP 402); excluded from effectiveness analysis"
        judgment["provider_blocked"] = True
    (output_dir / "evaluation.json").write_text(json.dumps(judgment, indent=2) + "\n")
    recovered = bool(judgment.get("pass")) and not provider_blocked
    record.update({
        "agent_status": outcome["status"],
        "recovery_pass": recovered,
        "recovered": recovered,
        "stop_reason": "provider_capacity_block" if provider_blocked else "success" if recovered else "task_judge_recovery_exhausted",
        "valid_for_effectiveness": not provider_blocked,
        "som_overlay_enabled": True,
        "som_overlay_directory": f"results/{OUTPUT_GROUP}/{task_id}/trajectory_som",
        "finished_at": NOW(),
    })
    (output_dir / "recovery.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: record[k] for k in ("task_id", "recovery_variant", "recovered", "stop_reason")}, ensure_ascii=False))
    return record


def write_human_handoff(task_id: str) -> dict:
    task = task_record(task_id)
    output_dir = RESULTS_DIR / OUTPUT_GROUP / task_id
    output_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "task_id": task_id,
        "human_cause": "Task/Judge",
        "label_source": "data/annotations/all_40_failures.xlsx#Human Label",
        "mode": "human_in_the_loop",
        "recovery_variant": "task_judge_human_handoff",
        "max_steps": None,
        "policy": "Assigned to a human operator to complete the stacked-filter workflow; not rerun automatically.",
        "baseline_artifact": f"results/browser_use/{task_id}",
        "recovered": None,
        "recovery_pass": None,
        "stop_reason": "human_intervention_required",
        "valid_for_effectiveness": False,
        "note": (
            "Baseline stalled with repeated NO ACTION on the Expedia date picker after setting Miami and "
            "opening the calendar; the five stacked filters (9+ rating, 1-4h, under $100, next Mon-Fri) were "
            "never applied. Routed to a human operator rather than an automated rerun."
        ),
        "started_at": NOW(),
        "finished_at": NOW(),
    }
    (output_dir / "recovery.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"task_id": task_id, "recovery_variant": record["recovery_variant"], "stop_reason": record["stop_reason"]}))
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--only", choices=["browser", "human", "all"], default="all")
    args = parser.parse_args()
    ensure_dirs()
    if args.only in ("browser", "all"):
        for task_id, cfg in CASES.items():
            print(f"[run] {task_id} variant={cfg['variant']}", flush=True)
            run_browser_case(task_id, cfg, args.headless)
    if args.only in ("human", "all"):
        print(f"[handoff] {MIAMI}", flush=True)
        write_human_handoff(MIAMI)
    print("DONE")


if __name__ == "__main__":
    main()
