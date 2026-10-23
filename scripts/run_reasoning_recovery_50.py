#!/usr/bin/env python3
"""Run scoreable 30-step Reasoning failures with the same policy and 50 steps."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
VERSION = "reasoning-v1-prompt-only-50-steps"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot-file", type=Path, default=PROJECT_ROOT / "data/recovery_pilot_20.json")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--summarize-only", action="store_true")
    parser.add_argument(
        "--retry-missing-evaluations",
        action="store_true",
        help="Sequentially score saved browser trajectories that lack a final WebJudge result; never rerun browsers",
    )
    args = parser.parse_args()
    pilot_tasks = {item["task_id"]: item for item in json.loads(args.pilot_file.read_text())["tasks"]}
    prior_summary = json.loads((PROJECT_ROOT / "experiments/recovery_reasoning_30_steps_results.json").read_text())
    failed_ids = [
        item["task_id"] for item in prior_summary.get("records", [])
        if item.get("valid_for_effectiveness") is True and item.get("recovered") is False
    ]
    tasks = [pilot_tasks[task_id] for task_id in failed_ids]

    def paths(item: dict) -> tuple[Path, Path]:
        task_dir = PROJECT_ROOT / "results/recovery_reasoning_50_steps" / item["task_id"]
        return task_dir / "result.json", task_dir / "recovery.json"

    def run_browser(item: dict) -> tuple[str, int]:
        task_id = item["task_id"]
        result_path, record_path = paths(item)
        if args.resume and result_path.exists():
            print(f"[{task_id}] saved browser trajectory preserved; skipped browser rerun", flush=True)
            return task_id, 0
        if record_path.exists():
            existing = json.loads(record_path.read_text())
            if existing.get("valid_for_effectiveness") is True and existing.get("version") == VERSION:
                print(f"[{task_id}] existing valid 50-step recovery; skipped", flush=True)
                return task_id, 0
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts/run_reasoning_recovery_50_task.py"),
            "--task-id", task_id, "--pilot-file", str(args.pilot_file), "--browser-only",
        ]
        if args.headless:
            command.append("--headless")
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        return task_id, completed.returncode

    def needs_evaluation(item: dict) -> bool:
        result_path, record_path = paths(item)
        if not result_path.exists():
            return False
        if not record_path.exists():
            return True
        record = json.loads(record_path.read_text())
        if record.get("valid_for_effectiveness") is True or record.get("stop_reason") == "provider_capacity_block":
            return False
        return record.get("evaluation_status") in {None, "pending", "error"}

    def evaluate_saved(item: dict) -> tuple[str, int]:
        task_id = item["task_id"]
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts/run_reasoning_recovery_50_task.py"),
            "--task-id", task_id, "--pilot-file", str(args.pilot_file), "--eval-only",
        ]
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        return task_id, completed.returncode

    failures = []
    if args.retry_missing_evaluations:
        for item in tasks:
            if not needs_evaluation(item):
                continue
            task_id, code = evaluate_saved(item)
            print(f"[{task_id}] {'evaluation complete' if code == 0 else 'EVALUATION ERROR'}", flush=True)
            if code:
                failures.append(task_id)
    elif not args.summarize_only:
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 5))) as executor:
            futures = [executor.submit(run_browser, item) for item in tasks]
            for future in as_completed(futures):
                task_id, code = future.result()
                print(f"[{task_id}] {'browser complete' if code == 0 else 'BROWSER ERROR'}", flush=True)
                if code:
                    failures.append(task_id)
        # WebJudge is intentionally sequential to avoid OpenRouter admission-control 429s.
        for item in tasks:
            if not needs_evaluation(item):
                continue
            task_id, code = evaluate_saved(item)
            print(f"[{task_id}] {'evaluation complete' if code == 0 else 'EVALUATION ERROR'}", flush=True)
            if code:
                failures.append(task_id)

    records = []
    for item in tasks:
        result_path, record_path = paths(item)
        if record_path.exists():
            record = json.loads(record_path.read_text())
            result = json.loads(result_path.read_text()) if result_path.exists() else {}
            steps_used = len(result.get("action_history", []))
            record.setdefault("max_steps", 50)
            record.setdefault("steps_used", steps_used)
            record.setdefault("budget_utilization", steps_used / 50)
            if record.get("valid_for_effectiveness") is True:
                record.setdefault("evaluation_status", "complete")
            elif record.get("stop_reason") == "provider_capacity_block":
                record.setdefault("evaluation_status", "excluded")
            records.append(record)
    valid = [record for record in records if record.get("valid_for_effectiveness") is True]
    pending = [record for record in records if record.get("evaluation_status") == "pending"]
    excluded = [record for record in records if record.get("stop_reason") == "provider_capacity_block"]
    browser_runs = [item for item in tasks if paths(item)[0].exists()]
    summary = {
        "version": VERSION,
        "comparison": "reasoning-v1-prompt-only-30-steps",
        "policy_changed": False,
        "selection_rule": "scoreable failures from the 30-step run",
        "only_variable_changed": "max_steps: 30 -> 50",
        "selected": len(tasks),
        "browser_runs_completed": len(browser_runs),
        "completed": len(valid),
        "scoreable": len(valid),
        "evaluations_pending": len(pending),
        "excluded_provider_capacity": len(excluded),
        "recovered": sum(bool(record.get("recovered")) for record in valid),
        "webjudge_passed": sum(bool(record.get("webjudge_pass")) for record in valid),
        "provider_blocked": len(excluded),
        "evaluation_mode": "sequential_saved_trajectory",
        "browser_trajectories_rerun_for_evaluation": 0,
        "steps_used": {record["task_id"]: record.get("steps_used") for record in records},
        "process_failures": failures,
        "records": records,
    }
    output = PROJECT_ROOT / "experiments/recovery_reasoning_50_steps_results.json"
    output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({key: value for key, value in summary.items() if key != "records"}, indent=2))
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
