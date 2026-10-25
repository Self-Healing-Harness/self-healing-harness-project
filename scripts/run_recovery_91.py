#!/usr/bin/env python3
"""Run or resume the human-labeled recovery cohort for the 91-task set."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
COHORT = PROJECT_ROOT / "data" / "recovery_91.json"
RESULTS = PROJECT_ROOT / "results" / "recovery_91"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the amended 91-task recovery cohort")
    parser.add_argument("--cohort", type=Path, default=COHORT)
    parser.add_argument("--n", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--cause")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    payload = json.loads(args.cohort.read_text())
    tasks = payload["tasks"]
    if args.cause:
        tasks = [task for task in tasks if task["cause"] == args.cause]
    tasks = tasks[args.offset:args.offset + args.n if args.n is not None else None]

    summary = []
    for index, task in enumerate(tasks, 1):
        task_id = task["task_id"]
        recovery_path = RESULTS / task_id / "recovery.json"
        if args.resume and recovery_path.exists():
            record = json.loads(recovery_path.read_text())
            print(f"[{index}/{len(tasks)}] {task_id}: existing ({record.get('stop_reason', 'complete')})")
            summary.append(record)
            continue
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts" / "run_recovery_task.py"),
            "--task-id", task_id,
            "--pilot-file", str(args.cohort),
            "--task-file", str(PROJECT_ROOT / "data" / "evaluation_set.json"),
            "--output-group", "recovery_91",
        ]
        if args.headless:
            command.append("--headless")
        print(f"[{index}/{len(tasks)}] {task['cause']} · {task_id}", flush=True)
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        if completed.returncode:
            summary.append({"task_id": task_id, "error": f"process_exit_{completed.returncode}"})
        elif recovery_path.exists():
            summary.append(json.loads(recovery_path.read_text()))

    RESULTS.mkdir(parents=True, exist_ok=True)
    output = {
        "selected": len(tasks),
        "completed": sum("error" not in item for item in summary),
        "recovered": sum(item.get("recovered") is True for item in summary),
        "not_recovered": sum(item.get("recovered") is False for item in summary),
        "records": summary,
    }
    (RESULTS / "summary.json").write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: value for key, value in output.items() if key != "records"}, indent=2))


if __name__ == "__main__":
    main()
