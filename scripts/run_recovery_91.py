#!/usr/bin/env python3
"""Run or resume a human-labeled recovery cohort with bounded workers."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
COHORT = PROJECT_ROOT / "data" / "recovery_91.json"
RESULTS_ROOT = PROJECT_ROOT / "results"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a current human-labeled recovery cohort")
    parser.add_argument("--cohort", type=Path, default=COHORT)
    parser.add_argument("--output-group", default="recovery_91")
    parser.add_argument("--batch-label")
    parser.add_argument("--n", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--cause")
    parser.add_argument("--workers", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    payload = json.loads(args.cohort.read_text())
    tasks = payload["tasks"]
    if args.cause:
        tasks = [task for task in tasks if task["cause"] == args.cause]
    tasks = tasks[args.offset:args.offset + args.n if args.n is not None else None]
    results_dir = RESULTS_ROOT / args.output_group
    results_dir.mkdir(parents=True, exist_ok=True)
    started_at = now()

    def run_one(index: int, task: dict) -> dict:
        task_id = task["task_id"]
        recovery_path = results_dir / task_id / "recovery.json"
        if args.resume and recovery_path.exists():
            record = json.loads(recovery_path.read_text())
            print(f"[{index}/{len(tasks)}] {task_id}: existing ({record.get('stop_reason', 'complete')})", flush=True)
            return record
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts" / "run_recovery_task.py"),
            "--task-id", task_id,
            "--pilot-file", str(args.cohort),
            "--task-file", str(PROJECT_ROOT / "data" / "evaluation_set.json"),
            "--output-group", args.output_group,
        ]
        if args.headless:
            command.append("--headless")
        log_path = results_dir / task_id / "console.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{index}/{len(tasks)}] {task['cause']} · {task_id}", flush=True)
        with log_path.open("w") as log:
            completed = subprocess.run(command, cwd=PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT)
        if completed.returncode:
            return {"task_id": task_id, "human_cause": task["cause"], "error": f"process_exit_{completed.returncode}"}
        return json.loads(recovery_path.read_text()) if recovery_path.exists() else {
            "task_id": task_id, "human_cause": task["cause"], "error": "missing_recovery_record"
        }

    summary: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(run_one, index, task): task for index, task in enumerate(tasks, 1)}
        for future in as_completed(futures):
            summary.append(future.result())
    order = {task["task_id"]: index for index, task in enumerate(tasks)}
    summary.sort(key=lambda item: order.get(item.get("task_id"), len(order)))

    finished_at = now()
    recorded_starts = [item.get("started_at") for item in summary if item.get("started_at")]
    recorded_finishes = [item.get("finished_at") for item in summary if item.get("finished_at")]
    effective_start = min(recorded_starts) if recorded_starts else started_at
    effective_finish = max(recorded_finishes) if recorded_finishes else finished_at
    output = {
        "batch_id": args.output_group,
        "label": args.batch_label or payload.get("name", args.output_group),
        "cohort": str(args.cohort.resolve().relative_to(PROJECT_ROOT)),
        "workers": args.workers,
        "started_at": effective_start,
        "finished_at": effective_finish,
        "selected": len(tasks),
        "completed": sum("error" not in item for item in summary),
        "recovered": sum(item.get("recovered") is True for item in summary),
        "not_recovered": sum(item.get("recovered") is False for item in summary),
        "errors": sum("error" in item for item in summary),
        "records": summary,
    }
    (results_dir / "summary.json").write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")

    batch_dir = RESULTS_ROOT / "batches"
    batch_dir.mkdir(parents=True, exist_ok=True)
    batch = {
        "batchId": args.output_group,
        "label": output["label"],
        "agent": "browser_use",
        "artifactGroup": args.output_group,
        "difficulty": "5 each · Insufficient Budget · Reasoning · Grounding · Environment",
        "status": "completed" if output["completed"] == len(tasks) else "failed",
        "taskIds": [task["task_id"] for task in tasks],
        "tasks": [{"taskId": task["task_id"], "difficulty": task["difficulty"], "description": task["task"]} for task in tasks],
        "totalTasks": len(tasks),
        "completedTasks": output["completed"],
        "workers": args.workers,
        "startedAt": effective_start,
        "finishedAt": effective_finish,
        "recoveryBatch": True,
        "cohort": output["cohort"],
    }
    (batch_dir / f"{args.output_group}.json").write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: value for key, value in output.items() if key != "records"}, indent=2))
    raise SystemExit(1 if output["errors"] else 0)


if __name__ == "__main__":
    main()
