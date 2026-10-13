#!/usr/bin/env python3
"""Run one frozen SeeAct baseline task and optionally evaluate it with WebJudge."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.baselines.seeact import run_seeact_task, seeact_available
from src.harness.config import RESULTS_DIR, ensure_dirs
from src.harness.judge import evaluate
from src.harness.tasks import load_tasks


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one no-healing SeeAct baseline task")
    parser.add_argument("--task-id", help="Task ID; defaults to the first runnable task")
    parser.add_argument("--task-file", type=Path, help="Optional JSON task list")
    parser.add_argument("--skip-eval", action="store_true", help="Skip WebJudge evaluation")
    parser.add_argument(
        "--eval-only",
        action="store_true",
        help="Evaluate an existing SeeAct trajectory without rerunning the browser agent",
    )
    browser_mode = parser.add_mutually_exclusive_group()
    browser_mode.add_argument("--headless", action="store_true", help="Hide the Chromium window (headed is the default)")
    browser_mode.add_argument("--headed", action="store_true", help="Show the Chromium window (default; retained for compatibility)")
    parser.add_argument("--max-steps", type=int, default=None, help="Override the pinned action budget for debugging")
    parser.add_argument("--check", action="store_true", help="Check SeeAct installation without running a task")
    args = parser.parse_args()

    available, detail = seeact_available()
    if args.check:
        print(f"SeeAct installation: {'OK' if available else 'NOT READY'} ({detail})")
        raise SystemExit(0 if available else 1)
    if not available:
        parser.error(f"Pinned SeeAct 0.2.9.0 is unavailable ({detail}). Run bash scripts/setup.sh")

    ensure_dirs()
    task_file = args.task_file
    if task_file is None:
        full_tasks = load_tasks()
        if not any((task.get("task") or task.get("confirmed_task")) and (task.get("website") or task.get("start_url")) for task in full_tasks):
            task_file = Path(__file__).parent.parent / "data" / "task_list_sample.json"
            print(f"Main task metadata is incomplete; using Phase 1 samples from {task_file}")
    tasks = load_tasks(task_file)
    runnable = [
        task for task in tasks
        if (task.get("task") or task.get("description") or task.get("confirmed_task"))
        and (task.get("website") or task.get("start_url"))
    ]
    if not runnable:
        parser.error("No runnable tasks have both a description and website URL")
    task = next((item for item in runnable if item.get("task_id") == args.task_id), None) if args.task_id else runnable[0]
    if task is None:
        parser.error(f"Task {args.task_id} was not found in the runnable task list")

    task_id = task["task_id"]
    description = task.get("task") or task.get("description") or task.get("confirmed_task")
    website = task.get("website") or task.get("start_url")
    print("=" * 64)
    print("SEEACT · NO-HEALING BASELINE")
    print(f"Task ID: {task_id}")
    print(f"Task:    {description}")
    print(f"Website: {website}")
    print(f"Browser: {'headless' if args.headless else 'headed (visible)'}")
    print("=" * 64, flush=True)

    if args.eval_only:
        result_path = RESULTS_DIR / task_id / "result.json"
        if not result_path.exists():
            parser.error(f"No existing trajectory result found at {result_path}")
        existing = json.loads(result_path.read_text(encoding="utf-8"))
        if str(existing.get("agent", "")).lower() != "seeact":
            parser.error(f"Existing result for {task_id} was not produced by SeeAct")
        if not list((RESULTS_DIR / task_id / "trajectory").glob("*.png")):
            parser.error(f"Existing result for {task_id} has no trajectory screenshots")
        print("Using existing SeeAct trajectory; browser agent will not be rerun.", flush=True)
    else:
        options = {"headless": args.headless}
        if args.max_steps is not None:
            options["max_steps"] = args.max_steps
        outcome = asyncio.run(run_seeact_task(task_id, description, website, **options))
        print(f"SeeAct status: {outcome['status']} ({len(outcome['steps'])} recorded steps)", flush=True)

    if args.skip_eval:
        return
    if not list((RESULTS_DIR / task_id / "trajectory").glob("*.png")):
        print("WebJudge skipped: no trajectory screenshots were produced")
        raise SystemExit(1)

    print("Evaluating with WebJudge…", flush=True)
    judgment = evaluate(task_id, description)
    evaluation_path = RESULTS_DIR / task_id / "evaluation.json"
    evaluation_path.write_text(json.dumps(judgment, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"WebJudge result: {'PASS' if judgment['pass'] else 'FAIL'}")
    print(f"Evaluation saved to {evaluation_path}")


if __name__ == "__main__":
    main()
