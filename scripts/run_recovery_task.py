#!/usr/bin/env python3
"""Run one audited task under deterministic cause-aware recovery."""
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
from src.healing.cause_recovery import recovery_instructions, recovery_max_steps, recovery_mode

PROJECT_ROOT = Path(__file__).parent.parent


def _pilot_record(path: Path, task_id: str) -> dict:
    artifact = json.loads(path.read_text())
    return next((item for item in artifact["tasks"] if item["task_id"] == task_id), {})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--pilot-file", type=Path, default=PROJECT_ROOT / "data/recovery_pilot_20.json")
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data/evaluation_set.json")
    parser.add_argument("--output-group", default="recovery_pilot")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    ensure_dirs()
    annotation = _pilot_record(args.pilot_file, args.task_id)
    if not annotation:
        parser.error(f"Task {args.task_id} is not in {args.pilot_file}")
    cause = annotation["cause"]
    mode = recovery_mode(cause)
    task = next((item for item in load_tasks(args.task_file) if item["task_id"] == args.task_id), None)
    if task is None:
        parser.error(f"Task {args.task_id} is not in {args.task_file}")

    output_dir = RESULTS_DIR / args.output_group / args.task_id
    output_dir.mkdir(parents=True, exist_ok=True)
    previous_recovery_path = output_dir / "recovery.json"
    if previous_recovery_path.exists():
        previous = json.loads(previous_recovery_path.read_text())
        if previous.get("mode") != mode:
            archive = output_dir / f"recovery_{previous.get('mode', 'previous')}.json"
            if not archive.exists():
                archive.write_text(json.dumps(previous, indent=2, ensure_ascii=False) + "\n")
    description = task.get("task") or task.get("confirmed_task")
    record = {
        "task_id": args.task_id,
        "human_cause": cause,
        "label_source": "data/annotations/all_40_failures.xlsx#Human Label",
        "max_steps": recovery_max_steps(cause),
        "mode": mode,
        "policy": recovery_instructions(cause),
        "human_recovery_note": annotation.get("human_recovery_note", ""),
        "baseline_artifact": f"results/browser_use/{args.task_id}",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }

    if mode == "judge_only":
        baseline_dir = RESULTS_DIR / "browser_use" / args.task_id
        baseline_evaluation = json.loads((baseline_dir / "evaluation.json").read_text())
        reevaluation = evaluate(args.task_id, description, task_dir=baseline_dir)
        (output_dir / "judge_reevaluation.json").write_text(json.dumps(reevaluation, indent=2) + "\n")
        changed = bool(reevaluation.get("pass")) != bool(baseline_evaluation.get("pass"))
        recovered = not bool(baseline_evaluation.get("pass")) and bool(reevaluation.get("pass"))
        record.update({
            "baseline_pass": bool(baseline_evaluation.get("pass")),
            "recovery_pass": bool(reevaluation.get("pass")),
            "recovered": recovered,
            "judge_ruling_changed": changed,
            "stop_reason": "judge_ruling_changed" if recovered else "human_adjudication_required",
            "valid_for_effectiveness": True,
        })
    else:
        metadata = {
            "human_cause": cause,
            "label_source": record["label_source"],
            "mode": mode,
            "policy": record["policy"],
            "human_recovery_note": record["human_recovery_note"],
            "retry_count": 1,
        }
        run_options = {
            "reference_length": task.get("reference_length"),
            "headless": args.headless,
            "task_dir": output_dir,
            "recovery_instructions": record["policy"],
            "condition": "browser_use_deterministic_recovery",
            "recovery_metadata": metadata,
            "som_overlay": True,
        }
        if record["max_steps"] is not None:
            run_options["max_steps"] = record["max_steps"]
        outcome = asyncio.run(run_browser_use_task(
            args.task_id,
            description,
            task.get("website") or task.get("start_url"),
            **run_options,
        ))
        result = outcome["result"]
        execution_text = " ".join(
            str(step.get("execution_result") or "") for step in result.get("action_history", [])
        ).lower()
        provider_blocked = "error code: 402" in execution_text or "requires more credits" in execution_text
        screenshots = list((output_dir / "trajectory").glob("*.png"))
        judgment = evaluate(args.task_id, description, task_dir=output_dir) if screenshots and not provider_blocked else {
            "pass": False, "reasoning": "No screenshots produced", "failure_type": "environment"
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
            "stop_reason": "provider_capacity_block" if provider_blocked else "success" if recovered else f"{cause.lower().replace('/', '_')}_recovery_exhausted",
            "valid_for_effectiveness": not provider_blocked,
            "som_overlay_enabled": True,
            "som_overlay_directory": f"results/{args.output_group}/{args.task_id}/trajectory_som",
        })

    record["finished_at"] = datetime.now(timezone.utc).isoformat()
    (output_dir / "recovery.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(record, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
