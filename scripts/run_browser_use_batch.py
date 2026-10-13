#!/usr/bin/env python3
"""Run the fixed task set with Browser Use through OpenRouter."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
RESULTS_DIR = PROJECT_ROOT / "results" / "browser_use"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a Browser Use comparison batch")
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data/evaluation_set.json")
    parser.add_argument("--task-ids-file", type=Path)
    parser.add_argument("--n", type=int, default=5)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--skip-eval", action="store_true")
    parser.add_argument("--skip-classification", action="store_true", help="Do not LLM-classify WebJudge failures")
    args = parser.parse_args()

    tasks = json.loads(args.task_file.read_text())
    requested = json.loads((args.task_ids_file or args.task_file).read_text())
    if isinstance(requested, dict):
        requested = requested.get("task_ids", requested.get("tasks", []))
    ids = [item.get("task_id") if isinstance(item, dict) else item for item in requested]
    ids = ids[args.offset:args.offset + args.n]
    valid_ids = {task["task_id"] for task in tasks}
    unknown = [task_id for task_id in ids if task_id not in valid_ids]
    if unknown:
        parser.error(f"Task IDs are not in {args.task_file}: {', '.join(unknown)}")

    summary = []
    for index, task_id in enumerate(ids, 1):
        result = RESULTS_DIR / task_id / "result.json"
        evaluation = RESULTS_DIR / task_id / "evaluation.json"
        if args.resume and result.exists() and (args.skip_eval or evaluation.exists()):
            print(f"[{index}/{len(ids)}] {task_id}: already complete")
            if not args.skip_eval and not args.skip_classification and evaluation.exists():
                judgment = json.loads(evaluation.read_text())
                classification = RESULTS_DIR / task_id / "classification.json"
                if judgment.get("pass") is False and not classification.exists():
                    classified = subprocess.run([
                        sys.executable, "-u", str(PROJECT_ROOT / "scripts/classify_failure.py"),
                        "--task-dir", str(RESULTS_DIR / task_id),
                    ], cwd=PROJECT_ROOT)
                    summary.append({"task_id": task_id, "status": "existing" if classified.returncode == 0 else "error"})
                    continue
            summary.append({"task_id": task_id, "status": "existing"})
            continue
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts/run_browser_use_task.py"),
            "--task-id", task_id, "--task-file", str(args.task_file),
        ]
        if args.skip_eval:
            command.append("--skip-eval")
        print(f"[{index}/{len(ids)}] Running {task_id}", flush=True)
        completed = subprocess.run(command, cwd=PROJECT_ROOT)
        if completed.returncode == 0 and not args.skip_eval and not args.skip_classification:
            judgment = json.loads(evaluation.read_text()) if evaluation.exists() else {}
            classification = RESULTS_DIR / task_id / "classification.json"
            if judgment.get("pass") is False and not (args.resume and classification.exists()):
                print(f"[{index}/{len(ids)}] Classifying failure", flush=True)
                completed = subprocess.run([
                    sys.executable, "-u", str(PROJECT_ROOT / "scripts/classify_failure.py"),
                    "--task-dir", str(RESULTS_DIR / task_id),
                ], cwd=PROJECT_ROOT)
        summary.append({"task_id": task_id, "status": "complete" if completed.returncode == 0 else "error"})

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "batch_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    failures = sum(item["status"] == "error" for item in summary)
    print(f"Batch finished: {len(summary) - failures} successful process(es), {failures} error(s)")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
