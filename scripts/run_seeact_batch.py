#!/usr/bin/env python3
"""Run a pinned list of tasks with the frozen SeeAct no-healing baseline."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
RESULTS_DIR = PROJECT_ROOT / "results"


def _ids(path: Path) -> list[str]:
    data = json.loads(path.read_text())
    if isinstance(data, dict):
        data = data.get("task_ids", data.get("tasks", []))
    return [item.get("task_id") if isinstance(item, dict) else item for item in data]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a no-healing SeeAct baseline batch")
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data/evaluation_set.json", help="JSON task objects")
    parser.add_argument("--task-ids-file", type=Path, help="Optional ordered JSON list of selected task IDs")
    parser.add_argument("--n", type=int, default=5)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--skip-eval", action="store_true")
    args = parser.parse_args()

    if not args.task_file.exists():
        parser.error(f"Task file does not exist: {args.task_file}")
    task_ids = _ids(args.task_ids_file or args.task_file)
    task_ids = task_ids[args.offset:args.offset + args.n]
    summary = []

    for index, task_id in enumerate(task_ids, 1):
        evaluation = RESULTS_DIR / task_id / "evaluation.json"
        result = RESULTS_DIR / task_id / "result.json"
        if args.resume and result.exists() and (args.skip_eval or evaluation.exists()):
            print(f"[{index}/{len(task_ids)}] {task_id}: already complete")
            summary.append({"task_id": task_id, "status": "existing"})
            continue
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts/run_seeact_task.py"),
            "--task-id", task_id, "--task-file", str(args.task_file),
        ]
        if args.skip_eval:
            command.append("--skip-eval")
        print(f"[{index}/{len(task_ids)}] Running {task_id}", flush=True)
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        summary.append({"task_id": task_id, "status": "complete" if completed.returncode == 0 else "error", "return_code": completed.returncode})

    path = RESULTS_DIR / "seeact_batch_summary.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2) + "\n")
    failures = sum(item["status"] == "error" for item in summary)
    print(f"Batch finished: {len(summary) - failures} successful process(es), {failures} error(s). Summary: {path}")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
