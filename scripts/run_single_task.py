#!/usr/bin/env python3
"""Run a single Online-Mind2Web task end-to-end and evaluate with WebJudge.

Usage:
    python scripts/run_single_task.py                          # runs the first available task
    python scripts/run_single_task.py --task-id abc123def456    # runs a specific task
    python scripts/run_single_task.py --list                    # list available task IDs
    python scripts/run_single_task.py --skip-eval               # run agent only, no evaluation
    python scripts/run_single_task.py --official-eval           # use official evaluator
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.harness.config import ensure_dirs, RESULTS_DIR
from src.harness.tasks import load_tasks, list_task_ids
from src.harness.agent import run_task
from src.harness.judge import evaluate, evaluate_official


def main():
    parser = argparse.ArgumentParser(description="Run a single Online-Mind2Web task")
    parser.add_argument("--task-id", type=str, default=None, help="Task ID (hex hash) to run")
    parser.add_argument("--task-file", type=Path, default=None, help="Optional JSON task list (for example, data/task_list_sample.json)")
    parser.add_argument("--list", action="store_true", help="List available task IDs")
    parser.add_argument("--skip-eval", action="store_true", help="Skip WebJudge evaluation")
    parser.add_argument("--official-eval", action="store_true", help="Use official Online-Mind2Web evaluator")
    args = parser.parse_args()

    ensure_dirs()

    if args.list:
        try:
            ids = list_task_ids(args.task_file)
            print(f"Available task IDs ({len(ids)} total):")
            for tid in ids[:20]:
                print(f"  {tid}")
            if len(ids) > 20:
                print(f"  ... and {len(ids) - 20} more")
        except FileNotFoundError as e:
            print(f"Error: {e}")
        return

    try:
        tasks = load_tasks(args.task_file)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        print("\nTo get started, you need a task list. Create data/task_list.json with format:")
        print('[{"task_id": "hex_hash", "task": "description", "website": "https://..."}]')
        sys.exit(1)

    if args.task_id is not None:
        task = next((t for t in tasks if t.get("task_id") == args.task_id), None)
        if task is None:
            print(f"Error: Task {args.task_id} not found.")
            sys.exit(1)
    else:
        task = tasks[0]

    task_id = task["task_id"]
    task_desc = task.get("task", task.get("description", task.get("confirmed_task", "")))
    start_url = task.get("website", task.get("start_url", ""))

    print(f"{'='*60}")
    print(f"Task ID:     {task_id}")
    print(f"Description: {task_desc}")
    print(f"Start URL:   {start_url}")
    print(f"Difficulty:  {task.get('difficulty', 'unknown')}")
    print(f"{'='*60}")

    if not start_url:
        print("Error: No start URL for this task.")
        sys.exit(1)

    print("\nRunning agent...")
    result = run_task(task_id, task_desc, start_url)

    print(f"\nAgent finished with status: {result['status']}")
    print(f"Steps taken: {len(result['steps'])}")
    for step in result["steps"]:
        status = f" [{step['action_status']}]" if step.get("action_status") else ""
        print(f"  Step {step['step']}: {step['action']}{status}")

    if args.skip_eval:
        print("\nSkipping evaluation (--skip-eval)")
        return

    if args.official_eval:
        print("\nRunning official Online-Mind2Web evaluator...")
        output_path = RESULTS_DIR / "official_eval"
        result_file = evaluate_official(RESULTS_DIR, output_path)
        if result_file:
            print(f"Results saved to: {result_file}")
        else:
            print("Official evaluator not available. Run 'bash scripts/setup.sh' first.")
        return

    print("\nEvaluating with WebJudge...")
    judgment = evaluate(task_id, task_desc)

    print(f"\n{'='*60}")
    print(f"RESULT:     {'PASS' if judgment['pass'] else 'FAIL'}")
    print(f"Screenshots: {judgment.get('num_screenshots_filtered', '?')}/{judgment.get('num_screenshots_total', '?')} passed filter")
    print(f"Reasoning:  {judgment.get('reasoning', '')[:200]}")
    print(f"{'='*60}")

    eval_path = RESULTS_DIR / task_id / "evaluation.json"
    with open(eval_path, "w") as f:
        json.dump(judgment, f, indent=2, default=str)
    print(f"\nEvaluation saved to: {eval_path}")


if __name__ == "__main__":
    main()
