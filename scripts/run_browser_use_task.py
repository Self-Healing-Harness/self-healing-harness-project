#!/usr/bin/env python3
"""Run one Browser Use comparison task through OpenRouter and WebJudge."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.baselines.browser_use import browser_use_available, run_browser_use_task
from src.harness.config import BROWSER_USE_MODEL, RESULTS_DIR, ensure_dirs
from src.harness.judge import evaluate
from src.harness.tasks import load_tasks


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one Browser Use task with OpenRouter")
    parser.add_argument("--task-id", help="Task ID; defaults to the first task")
    parser.add_argument("--task-file", type=Path, default=Path(__file__).parent.parent / "data/evaluation_set.json")
    parser.add_argument("--skip-eval", action="store_true")
    parser.add_argument("--eval-only", action="store_true")
    browser_mode = parser.add_mutually_exclusive_group()
    browser_mode.add_argument("--headless", action="store_true", help="Hide the browser window (headed is the default)")
    browser_mode.add_argument("--headed", action="store_true", help="Show the browser window (default; retained for compatibility)")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    available, detail = browser_use_available()
    if args.check:
        print(f"Browser Use installation: {'OK' if available else 'NOT READY'} ({detail})")
        print(f"Provider: OpenRouter\nModel: {BROWSER_USE_MODEL}")
        raise SystemExit(0 if available else 1)
    if not available:
        parser.error(f"Pinned Browser Use 0.13.11 is unavailable ({detail}). Python 3.11+ is required.")

    ensure_dirs()
    tasks = load_tasks(args.task_file)
    task = next((item for item in tasks if item.get("task_id") == args.task_id), None) if args.task_id else tasks[0]
    if task is None:
        parser.error(f"Task {args.task_id} was not found in {args.task_file}")
    task_id = task["task_id"]
    description = task.get("task") or task.get("confirmed_task")
    website = task.get("website") or task.get("start_url")
    task_dir = RESULTS_DIR / "browser_use" / task_id

    print("=" * 64)
    print("BROWSER USE · OPENROUTER COMPARISON")
    print(f"Task ID: {task_id}\nTask:    {description}\nWebsite: {website}")
    print(f"Model:   {BROWSER_USE_MODEL}")
    print(f"Browser: {'headless' if args.headless else 'headed (visible)'}")
    print("=" * 64, flush=True)

    if not args.eval_only:
        options = {
            "headless": args.headless,
            "reference_length": task.get("reference_length"),
        }
        if args.max_steps is not None:
            options["max_steps"] = args.max_steps
        outcome = asyncio.run(run_browser_use_task(task_id, description, website, **options))
        print(f"Browser Use status: {outcome['status']} ({len(outcome['steps'])} recorded steps)")
    elif not (task_dir / "result.json").exists():
        parser.error(f"No Browser Use trajectory found at {task_dir}")

    if args.skip_eval:
        return
    if not list((task_dir / "trajectory").glob("*.png")):
        parser.error("No Browser Use screenshots were produced; WebJudge cannot run")
    print("Evaluating with WebJudge…", flush=True)
    judgment = evaluate(task_id, description, task_dir=task_dir)
    (task_dir / "evaluation.json").write_text(json.dumps(judgment, indent=2, default=str) + "\n")
    print(f"WebJudge result: {'PASS' if judgment['pass'] else 'FAIL'}")
    print(f"Evaluation saved to {task_dir / 'evaluation.json'}")


if __name__ == "__main__":
    main()
