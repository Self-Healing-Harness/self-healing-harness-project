#!/usr/bin/env python3
"""Rerun one scoreable 30-step Reasoning failure with the same policy and 50 steps."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.baselines.browser_use import run_browser_use_task
from src.harness.config import RESULTS_DIR, ensure_dirs
from src.harness.judge import evaluate
from src.harness.tasks import load_tasks
from src.healing.cause_recovery import recovery_instructions

PROJECT_ROOT = Path(__file__).parent.parent
VERSION = "reasoning-v1-prompt-only-50-steps"
MAX_STEPS = 50


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--pilot-file", type=Path, default=PROJECT_ROOT / "data/recovery_pilot_20.json")
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data/evaluation_set.json")
    parser.add_argument("--headless", action="store_true")
    run_mode = parser.add_mutually_exclusive_group()
    run_mode.add_argument("--browser-only", action="store_true", help="Save the browser trajectory without calling WebJudge")
    run_mode.add_argument("--eval-only", action="store_true", help="Score the existing trajectory without rerunning the browser")
    args = parser.parse_args()

    selection = json.loads(args.pilot_file.read_text())
    annotation = next((item for item in selection["tasks"] if item["task_id"] == args.task_id), None)
    if annotation is None or annotation.get("cause") != "Reasoning":
        parser.error(f"Task {args.task_id} is not a Reasoning task in {args.pilot_file}")
    task = next((item for item in load_tasks(args.task_file) if item["task_id"] == args.task_id), None)
    if task is None:
        parser.error(f"Task {args.task_id} is not in {args.task_file}")
    prior_summary = json.loads((PROJECT_ROOT / "experiments/recovery_reasoning_30_steps_results.json").read_text())
    eligible_ids = {
        item["task_id"] for item in prior_summary.get("records", [])
        if item.get("valid_for_effectiveness") is True and item.get("recovered") is False
    }
    if args.task_id not in eligible_ids:
        parser.error(f"Task {args.task_id} is not a scoreable failed 30-step recovery")

    ensure_dirs()
    output_dir = RESULTS_DIR / "recovery_reasoning_50_steps" / args.task_id
    output_dir.mkdir(parents=True, exist_ok=True)
    description = task.get("task") or task.get("confirmed_task")
    policy = recovery_instructions("Reasoning")
    started_at = datetime.now(timezone.utc).isoformat()
    metadata = {
        "human_cause": "Reasoning",
        "version": VERSION,
        "mode": "browser_rerun",
        "policy": policy,
        "max_steps": MAX_STEPS,
        "difference_from_30_step_run": "action-step budget increased from 30 to 50 only",
        "human_recovery_note": annotation.get("human_recovery_note", ""),
    }
    result_path = output_dir / "result.json"
    prior_record_path = output_dir / "recovery.json"
    prior_record = json.loads(prior_record_path.read_text()) if prior_record_path.exists() else {}
    if args.eval_only:
        if not result_path.exists():
            parser.error(f"No saved 50-step browser trajectory exists at {result_path}")
        result = json.loads(result_path.read_text())
        outcome_status = result.get("status", "unknown")
        browser_reused = True
    else:
        outcome = asyncio.run(run_browser_use_task(
            args.task_id,
            description,
            task.get("website") or task.get("start_url"),
            reference_length=task.get("reference_length"),
            max_steps=MAX_STEPS,
            headless=args.headless,
            task_dir=output_dir,
            recovery_instructions=policy,
            condition="browser_use_reasoning_recovery_50_steps",
            recovery_metadata=metadata,
            som_overlay=True,
        ))
        result = outcome["result"]
        outcome_status = outcome["status"]
        browser_reused = False

    actions = result.get("action_history", [])
    execution_text = " ".join(str(step.get("execution_result") or "") for step in actions).lower()
    provider_blocked = "error code: 402" in execution_text or "requires more credits" in execution_text
    screenshots = list((output_dir / "trajectory").glob("*.png"))
    record = {
        "task_id": args.task_id,
        "human_cause": "Reasoning",
        "version": VERSION,
        "mode": "browser_rerun",
        "policy": policy,
        "max_steps": MAX_STEPS,
        "steps_used": len(actions),
        "budget_utilization": len(actions) / MAX_STEPS,
        "baseline_artifact": f"results/browser_use/{args.task_id}",
        "v1_artifact": f"results/recovery_pilot/{args.task_id}",
        "v1_30_artifact": f"results/recovery_reasoning_30_steps/{args.task_id}",
        "artifact": f"results/recovery_reasoning_50_steps/{args.task_id}",
        "started_at": prior_record.get("started_at", started_at),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "agent_status": outcome_status,
        "browser_trajectory_reused_for_evaluation": browser_reused,
        "som_overlay_enabled": True,
    }

    if provider_blocked:
        record.update({
            "evaluation_status": "excluded",
            "webjudge_pass": False,
            "recovered": False,
            "stop_reason": "provider_capacity_block",
            "valid_for_effectiveness": False,
        })
    elif args.browser_only:
        record.update({
            "evaluation_status": "pending",
            "webjudge_pass": None,
            "recovered": False,
            "stop_reason": "judge_evaluation_pending",
            "valid_for_effectiveness": False,
        })
    elif not screenshots:
        record.update({
            "evaluation_status": "unscoreable",
            "webjudge_pass": False,
            "recovered": False,
            "stop_reason": "no_screenshots",
            "valid_for_effectiveness": False,
        })
    else:
        evaluation_started = datetime.now(timezone.utc).isoformat()
        try:
            judgment = evaluate(args.task_id, description, task_dir=output_dir)
        except Exception as error:
            error_text = f"{type(error).__name__}: {error}"
            retryable = "429" in error_text or "rate limit" in error_text.lower() or "admission" in error_text.lower()
            evaluation_error = {
                "status": "pending" if retryable else "error",
                "retryable": retryable,
                "error": error_text,
                "attempted_at": evaluation_started,
                "browser_trajectory_preserved": True,
            }
            (output_dir / "evaluation_error.json").write_text(json.dumps(evaluation_error, indent=2) + "\n")
            record.update({
                "evaluation_status": "pending" if retryable else "error",
                "evaluation_error": error_text,
                "webjudge_pass": None,
                "recovered": False,
                "stop_reason": "judge_evaluation_pending" if retryable else "judge_evaluation_error",
                "valid_for_effectiveness": False,
            })
        else:
            (output_dir / "evaluation.json").write_text(json.dumps(judgment, indent=2) + "\n")
            (output_dir / "evaluation_error.json").unlink(missing_ok=True)
            recovered = bool(judgment.get("pass"))
            record.update({
                "evaluation_status": "complete",
                "evaluation_started_at": evaluation_started,
                "webjudge_pass": recovered,
                "recovered": recovered,
                "stop_reason": "success" if recovered else "reasoning_recovery_50_steps_exhausted",
                "valid_for_effectiveness": True,
            })

    prior_attempts = int(prior_record.get("evaluation_attempts", 0))
    if not args.browser_only and not provider_blocked and screenshots:
        record["evaluation_attempts"] = prior_attempts + 1
    else:
        record["evaluation_attempts"] = prior_attempts
    prior_record_path.write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
