#!/usr/bin/env python3
"""Run a batch of Online-Mind2Web tasks and collect results.

Usage:
    python scripts/run_batch.py                    # run first 10 tasks
    python scripts/run_batch.py --n 20             # run first 20 tasks
    python scripts/run_batch.py --skip-eval        # skip WebJudge evaluation
    python scripts/run_batch.py --resume           # skip tasks that already have results
    python scripts/run_batch.py --task-ids-file data/pilot_task_ids.json --n 5
"""

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.harness.config import ensure_dirs, RESULTS_DIR
from src.harness.tasks import load_tasks
from src.harness.agent import run_task
from src.harness.judge import evaluate


def main():
    parser = argparse.ArgumentParser(description="Run a batch of Online-Mind2Web tasks")
    parser.add_argument("--n", type=int, default=10, help="Number of tasks to run")
    parser.add_argument("--skip-eval", action="store_true", help="Skip WebJudge evaluation")
    parser.add_argument("--resume", action="store_true", help="Skip tasks with existing results")
    parser.add_argument("--offset", type=int, default=0, help="Start from task N (0-indexed)")
    parser.add_argument("--task-ids-file", type=Path, default=None, help="JSON list of task IDs to run, in order")
    args = parser.parse_args()

    ensure_dirs()

    tasks = load_tasks()
    if args.task_ids_file:
        with open(args.task_ids_file) as handle:
            requested = json.load(handle)
        if isinstance(requested, dict):
            requested = requested.get("task_ids", requested.get("tasks", []))
        requested_ids = [item.get("task_id") if isinstance(item, dict) else item for item in requested]
        task_by_id = {task.get("task_id"): task for task in tasks}
        missing = [task_id for task_id in requested_ids if task_id not in task_by_id]
        if missing:
            parser.error(f"{len(missing)} task IDs from {args.task_ids_file} are missing from the task list")
        tasks = [task_by_id[task_id] for task_id in requested_ids]
    selected = tasks[args.offset : args.offset + args.n]
    print(f"Selected {len(selected)} tasks (offset={args.offset}, n={args.n})")

    summary = []

    for i, task in enumerate(selected):
        task_id = task["task_id"]
        task_desc = task.get("task", task.get("description", ""))
        start_url = task.get("website", task.get("start_url", ""))
        difficulty = task.get("difficulty", "unknown")

        print(f"\n{'='*60}")
        print(f"[{i+1}/{len(selected)}] Task: {task_id}")
        print(f"  Description: {task_desc[:80]}")
        print(f"  URL: {start_url}")
        print(f"  Difficulty: {difficulty}")
        print(f"{'='*60}")

        if not start_url:
            print("  SKIPPED: no start URL")
            summary.append({"task_id": task_id, "status": "skipped", "reason": "no_url"})
            continue

        result_file = RESULTS_DIR / task_id / "result.json"
        if args.resume and result_file.exists():
            print("  SKIPPED: result already exists (--resume)")
            existing = json.load(open(result_file))
            eval_file = RESULTS_DIR / task_id / "evaluation.json"
            entry = {"task_id": task_id, "status": "skipped_existing", "difficulty": difficulty}
            if eval_file.exists():
                ev = json.load(open(eval_file))
                entry["pass"] = ev.get("pass", None)
            summary.append(entry)
            continue

        t0 = time.time()
        try:
            result = run_task(task_id, task_desc, start_url)
            agent_time = time.time() - t0
            print(f"  Agent: {result['status']} in {len(result['steps'])} steps ({agent_time:.1f}s)")
        except Exception as e:
            agent_time = time.time() - t0
            print(f"  Agent ERROR ({agent_time:.1f}s): {e}")
            traceback.print_exc()
            summary.append({
                "task_id": task_id, "difficulty": difficulty,
                "status": "agent_error", "error": str(e),
            })
            continue

        entry = {
            "task_id": task_id,
            "difficulty": difficulty,
            "agent_status": result["status"],
            "steps": len(result["steps"]),
            "agent_time_s": round(agent_time, 1),
        }

        if not args.skip_eval:
            print("  Evaluating with WebJudge...")
            t1 = time.time()
            try:
                judgment = evaluate(task_id, task_desc)
                eval_time = time.time() - t1
                entry["pass"] = judgment["pass"]
                entry["eval_time_s"] = round(eval_time, 1)
                print(f"  Judge: {'PASS' if judgment['pass'] else 'FAIL'} ({eval_time:.1f}s)")

                eval_path = RESULTS_DIR / task_id / "evaluation.json"
                with open(eval_path, "w") as f:
                    json.dump(judgment, f, indent=2, default=str)
            except Exception as e:
                eval_time = time.time() - t1
                print(f"  Judge ERROR ({eval_time:.1f}s): {e}")
                entry["pass"] = None
                entry["eval_error"] = str(e)

        summary.append(entry)

    print(f"\n{'='*60}")
    print("BATCH SUMMARY")
    print(f"{'='*60}")

    total = len(summary)
    passed = sum(1 for s in summary if s.get("pass") is True)
    failed = sum(1 for s in summary if s.get("pass") is False)
    errors = sum(1 for s in summary if "error" in s or s.get("eval_error"))
    skipped = sum(1 for s in summary if "skipped" in s.get("status", ""))

    print(f"Total: {total}")
    print(f"  Pass:    {passed}")
    print(f"  Fail:    {failed}")
    print(f"  Errors:  {errors}")
    print(f"  Skipped: {skipped}")

    if passed + failed > 0:
        print(f"  Pass rate: {passed/(passed+failed)*100:.1f}%")

    summary_path = RESULTS_DIR / "batch_summary.json"
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\nSummary saved to: {summary_path}")


if __name__ == "__main__":
    main()
