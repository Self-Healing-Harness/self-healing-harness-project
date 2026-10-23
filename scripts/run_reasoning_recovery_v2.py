#!/usr/bin/env python3
"""Run the five-task paired Reasoning v2 recovery comparison."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
VERSION = "reasoning-v2-mechanical-checklist"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "data/reasoning_recovery_v2.json")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()
    tasks = json.loads(args.config.read_text())["tasks"]

    def run(item: dict) -> tuple[str, int]:
        task_id = item["task_id"]
        record_path = PROJECT_ROOT / "results/recovery_reasoning_v2" / task_id / "recovery.json"
        if args.resume and record_path.exists():
            existing = json.loads(record_path.read_text())
            if existing.get("valid_for_effectiveness") is True and existing.get("version") == VERSION:
                print(f"[{task_id}] existing valid v2 recovery; skipped", flush=True)
                return task_id, 0
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts/run_reasoning_recovery_v2_task.py"),
            "--task-id", task_id, "--config", str(args.config),
        ]
        if args.headless:
            command.append("--headless")
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        return task_id, completed.returncode

    failures = []
    if not args.summarize_only:
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 5))) as executor:
            futures = [executor.submit(run, item) for item in tasks]
            for future in as_completed(futures):
                task_id, code = future.result()
                print(f"[{task_id}] {'complete' if code == 0 else 'ERROR'}", flush=True)
                if code:
                    failures.append(task_id)

    records = []
    for item in tasks:
        path = PROJECT_ROOT / "results/recovery_reasoning_v2" / item["task_id"] / "recovery.json"
        if path.exists():
            records.append(json.loads(path.read_text()))
    valid = [record for record in records if record.get("valid_for_effectiveness") is True]
    v1_summary = json.loads((PROJECT_ROOT / "experiments/recovery_pilot_20_results.json").read_text())
    v1_reasoning = v1_summary.get("by_cause", {}).get("Reasoning", {})
    summary = {
        "version": VERSION,
        "comparison": "reasoning-v1-prompt-only",
        "selected": len(tasks),
        "completed": len(valid),
        "recovered": sum(bool(record.get("recovered")) for record in valid),
        "webjudge_passed": sum(bool(record.get("webjudge_pass")) for record in valid),
        "checklist_gate_passed": sum(bool(record.get("checklist_gate_pass")) for record in valid),
        "provider_blocked": sum(record.get("stop_reason") == "provider_capacity_block" for record in records),
        "process_failures": failures,
        "v1": {
            "selected": v1_reasoning.get("selected", 5),
            "completed": v1_reasoning.get("completed", 5),
            "recovered": v1_reasoning.get("recovered", 0),
        },
        "records": records,
    }
    output = PROJECT_ROOT / "experiments/recovery_reasoning_v2_results.json"
    output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({key: value for key, value in summary.items() if key != "records"}, indent=2))
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
