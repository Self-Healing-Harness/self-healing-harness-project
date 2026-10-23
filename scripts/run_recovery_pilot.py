#!/usr/bin/env python3
"""Run and summarize the balanced 20-task deterministic recovery pilot."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.healing.cause_recovery import recovery_mode


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot-file", type=Path, default=PROJECT_ROOT / "data/recovery_pilot_20.json")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--summarize-only", action="store_true")
    parser.add_argument("--cause", choices=("Environment", "Reasoning", "Grounding", "Task/Judge"))
    args = parser.parse_args()
    tasks = json.loads(args.pilot_file.read_text())["tasks"]
    run_tasks = [item for item in tasks if not args.cause or item["cause"] == args.cause]

    def run(item: dict) -> tuple[str, int]:
        task_id = item["task_id"]
        recovery = PROJECT_ROOT / "results/recovery_pilot" / task_id / "recovery.json"
        if args.resume and recovery.exists():
            existing = json.loads(recovery.read_text())
            if existing.get("valid_for_effectiveness") is True and existing.get("mode") == recovery_mode(item["cause"]):
                print(f"[{task_id}] existing valid recovery; skipped", flush=True)
                return task_id, 0
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts/run_recovery_task.py"),
            "--task-id", task_id, "--pilot-file", str(args.pilot_file),
        ]
        if args.headless:
            command.append("--headless")
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        return task_id, completed.returncode

    failures = []
    if not args.summarize_only:
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 5))) as executor:
            futures = {executor.submit(run, item): item for item in run_tasks}
            for future in as_completed(futures):
                task_id, code = future.result()
                print(f"[{task_id}] {'complete' if code == 0 else 'ERROR'}", flush=True)
                if code:
                    failures.append(task_id)

    records = []
    for item in tasks:
        path = PROJECT_ROOT / "results/recovery_pilot" / item["task_id"] / "recovery.json"
        if path.exists():
            records.append(json.loads(path.read_text()))
    by_cause = defaultdict(lambda: {"selected": 0, "completed": 0, "recovered": 0, "judge_changes": 0})
    selected_counts = Counter(item["cause"] for item in tasks)
    for cause, count in selected_counts.items():
        by_cause[cause]["selected"] = count
    valid_records = [record for record in records if record.get("valid_for_effectiveness") is True]
    blocked_records = [record for record in records if record.get("stop_reason") == "provider_capacity_block"]
    for record in valid_records:
        cause = record["human_cause"]
        by_cause[cause]["completed"] += 1
        by_cause[cause]["recovered"] += int(bool(record.get("recovered")))
        by_cause[cause]["judge_changes"] += int(bool(record.get("judge_ruling_changed")))
    summary = {
        "pilot_file": str(args.pilot_file.relative_to(PROJECT_ROOT)),
        "selected": len(tasks),
        "completed": len(valid_records),
        "provider_blocked": len(blocked_records),
        "process_failures": failures,
        "browser_recoveries": sum(bool(item.get("recovered")) for item in valid_records if item.get("mode") == "browser_rerun"),
        "browser_reruns_completed": sum(item.get("mode") == "browser_rerun" for item in valid_records),
        "judge_ruling_changes": sum(bool(item.get("judge_ruling_changed")) for item in valid_records),
        "by_cause": dict(by_cause),
        "records": records,
    }
    output = PROJECT_ROOT / "experiments/recovery_pilot_20_results.json"
    output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: value for key, value in summary.items() if key != "records"}, indent=2))
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
