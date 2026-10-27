#!/usr/bin/env python3
"""One task end-to-end: Browser-Use baseline -> Classify -> Recovery (or human).

Implements the proposed self-healing pipeline for a single task:
  1. Run the Browser-Use baseline (15 steps) and judge it.
  2. If it passes, stop (no recovery needed).
  3. If it fails, classify the failure (5-class LLM classifier).
     - Task/Judge  -> human handoff (not auto-rerun).
     - Insufficient Budget / Reasoning / Grounding / Environment -> run the
       matched recovery method, then re-judge.

Baseline and recovery both run at temperature 0.0 and seed 0 (fixed in
src/baselines/browser_use.py), so the two conditions are directly comparable.

Artifacts: results/<group>/<task_id>/{baseline,recovery}/ and pipeline.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.baselines.browser_use import run_browser_use_task
from src.harness.config import FAILURE_CLASSIFIER_MODEL, RESULTS_DIR, ensure_dirs
from src.harness.failure_classifier import classify_failure
from src.harness.judge import evaluate
from src.healing.cause_recovery import recovery_instructions, recovery_max_steps

PROJECT_ROOT = Path(__file__).parent.parent
# Causes handed to a human operator rather than auto-recovered.
HUMAN_CAUSES = {"Task/Judge"}
# Valid cause labels a human oracle may assign (same taxonomy as the classifier).
ORACLE_CAUSES = ("Environment", "Reasoning", "Grounding", "Insufficient Budget", "Task/Judge")


def load_task_list(task_file: Path) -> list[dict]:
    """Load tasks from a bare list or a {"tasks": [...]} wrapper."""
    data = json.loads(task_file.read_text())
    return data if isinstance(data, list) else data.get("tasks", [])


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _provider_blocked(result: dict) -> bool:
    text = " ".join(str(step.get("execution_result") or "") for step in result.get("action_history", [])).lower()
    return "error code: 402" in text or "requires more credits" in text


def _judge(task_id: str, description: str, task_dir: Path, result: dict) -> tuple[dict, bool]:
    blocked = _provider_blocked(result)
    screenshots = list((task_dir / "trajectory").glob("*.png"))
    if blocked or not screenshots:
        judgment = {
            "pass": False,
            "reasoning": "Provider capacity block (HTTP 402); excluded" if blocked else "No screenshots produced",
            "failure_type": "environment",
            "provider_blocked": blocked,
        }
    else:
        judgment = evaluate(task_id, description, task_dir=task_dir)
    (task_dir / "evaluation.json").write_text(json.dumps(judgment, indent=2) + "\n")
    return judgment, blocked


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one task through the baseline->classify->recovery pipeline")
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data" / "heldout_30.json")
    parser.add_argument("--output-group", default="experiment_30")
    parser.add_argument("--classifier-engine", default="llm")
    parser.add_argument("--classifier-model", default=FAILURE_CLASSIFIER_MODEL)
    parser.add_argument("--mode", choices=["our_method", "naive_restart", "oracle"], default="our_method",
                        help="our_method: classify+matched recovery; naive_restart: plain rerun, no recovery; "
                             "oracle: human-labeled cause selects the matched recovery (no classifier)")
    parser.add_argument("--human-cause", choices=ORACLE_CAUSES,
                        help="Human oracle cause label (required in --mode oracle on a baseline failure)")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Reuse an existing baseline run if present")
    args = parser.parse_args()
    out_name = {"our_method": "pipeline.json", "naive_restart": "pipeline_naive.json",
                "oracle": "pipeline_oracle.json"}[args.mode]

    ensure_dirs()
    task = next((t for t in load_task_list(args.task_file) if t["task_id"] == args.task_id), None)
    if task is None:
        parser.error(f"Task {args.task_id} not in {args.task_file}")
    description = task.get("task") or task.get("confirmed_task")
    website = task.get("website") or task.get("start_url")

    root = RESULTS_DIR / args.output_group / args.task_id
    baseline_dir = root / "baseline"
    recovery_dir = root / "recovery"
    restart_dir = root / "restart"
    oracle_dir = root / "oracle"
    root.mkdir(parents=True, exist_ok=True)

    record = {
        "task_id": args.task_id,
        "difficulty": task.get("difficulty"),
        "task": description,
        "website": website,
        "mode": args.mode,
        "classifier_engine": args.classifier_engine,
        "classifier_model": args.classifier_model,
        "started_at": now(),
    }

    # ---- 1. Baseline ----
    if args.resume and (baseline_dir / "evaluation.json").exists() and (baseline_dir / "result.json").exists():
        baseline_result = json.loads((baseline_dir / "result.json").read_text())
        baseline_eval = json.loads((baseline_dir / "evaluation.json").read_text())
        baseline_blocked = bool(baseline_eval.get("provider_blocked"))
    else:
        baseline_dir.mkdir(parents=True, exist_ok=True)
        outcome = asyncio.run(run_browser_use_task(
            args.task_id, description, website,
            reference_length=task.get("reference_length"),
            headless=args.headless, task_dir=baseline_dir,
            condition="browser_use_no_healing", som_overlay=True,
        ))
        baseline_result = outcome["result"]
        baseline_eval, baseline_blocked = _judge(args.task_id, description, baseline_dir, baseline_result)

    baseline_pass = bool(baseline_eval.get("pass")) and not baseline_blocked
    record.update({
        "baseline_pass": baseline_pass,
        "baseline_blocked": baseline_blocked,
        "baseline_steps": len(baseline_result.get("action_history", [])),
    })

    # ---- Naive-restart control: plain rerun on failure, no classify/recovery ----
    if args.mode == "naive_restart":
        if baseline_pass:
            record.update({
                "predicted_cause": None, "recovery_applied": False, "needs_human": False,
                "recovery_pass": None, "recovered": None, "final_pass": True, "outcome": "baseline_pass",
            })
        else:
            restart_dir.mkdir(parents=True, exist_ok=True)
            outcome = asyncio.run(run_browser_use_task(
                args.task_id, description, website,
                reference_length=task.get("reference_length"), headless=args.headless, task_dir=restart_dir,
                recovery_instructions=None, condition="browser_use_naive_restart",
                recovery_metadata={"mode": "naive_restart", "retry_count": 1}, som_overlay=True,
            ))
            restart_result = outcome["result"]
            restart_eval, restart_blocked = _judge(args.task_id, description, restart_dir, restart_result)
            restart_pass = bool(restart_eval.get("pass")) and not restart_blocked
            record.update({
                "predicted_cause": None, "recovery_applied": True, "needs_human": False,
                "recovery_method": "naive_restart", "recovery_max_steps": None,
                "recovery_blocked": restart_blocked,
                "recovery_pass": restart_pass, "recovered": restart_pass, "final_pass": restart_pass,
                "outcome": "recovered" if restart_pass else "recovery_failed",
            })
        record["finished_at"] = now()
        (root / out_name).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps({k: record.get(k) for k in
                          ("task_id", "baseline_pass", "recovered", "final_pass", "outcome")}, ensure_ascii=False))
        return

    # ---- Oracle control: human-labeled cause selects the matched recovery ----
    # Reuses the SAME baseline trajectory as the automated run; the only change
    # from our_method is that the cause comes from a human label, not the
    # classifier. The gap between this and our_method is the classifier's cost.
    if args.mode == "oracle":
        human_cause = args.human_cause
        record["human_cause"] = human_cause
        if baseline_pass:
            record.update({
                "predicted_cause": None, "recovery_applied": False, "needs_human": False,
                "recovery_pass": None, "recovered": None, "final_pass": True, "outcome": "baseline_pass",
            })
        elif not human_cause:
            parser.error(f"--human-cause is required for baseline-failure task {args.task_id} in oracle mode")
        elif human_cause in HUMAN_CAUSES:
            record.update({
                "predicted_cause": human_cause, "recovery_applied": False, "needs_human": True,
                "recovery_pass": None, "recovered": False, "final_pass": False, "outcome": "human_handoff",
            })
        else:
            oracle_dir.mkdir(parents=True, exist_ok=True)
            instruction = recovery_instructions(human_cause)
            max_steps = recovery_max_steps(human_cause)
            run_options = dict(
                reference_length=task.get("reference_length"), headless=args.headless, task_dir=oracle_dir,
                recovery_instructions=instruction, condition="browser_use_oracle_recovery",
                recovery_metadata={"human_cause": human_cause, "label_source": "human_oracle", "retry_count": 1},
                som_overlay=True,
            )
            if max_steps is not None:
                run_options["max_steps"] = max_steps
            outcome = asyncio.run(run_browser_use_task(args.task_id, description, website, **run_options))
            oracle_eval, oracle_blocked = _judge(args.task_id, description, oracle_dir, outcome["result"])
            oracle_pass = bool(oracle_eval.get("pass")) and not oracle_blocked
            record.update({
                "predicted_cause": human_cause, "recovery_applied": True, "needs_human": False,
                "recovery_method": instruction, "recovery_max_steps": max_steps,
                "recovery_blocked": oracle_blocked,
                "recovery_pass": oracle_pass, "recovered": oracle_pass, "final_pass": oracle_pass,
                "outcome": "recovered" if oracle_pass else "recovery_failed",
            })
        record["finished_at"] = now()
        (root / out_name).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps({k: record.get(k) for k in
                          ("task_id", "baseline_pass", "human_cause", "recovered", "final_pass", "outcome")},
                         ensure_ascii=False))
        return

    # ---- 2/3. Classify + recover only on a genuine baseline failure ----
    if baseline_pass:
        record.update({
            "predicted_cause": None, "recovery_applied": False, "needs_human": False,
            "recovery_pass": None, "recovered": None, "final_pass": True, "outcome": "baseline_pass",
        })
    else:
        classification = classify_failure(baseline_dir, engine=args.classifier_engine, model=args.classifier_model)
        predicted = classification["failure_type"]
        record.update({"predicted_cause": predicted, "classifier_confidence": classification.get("confidence")})

        if predicted in HUMAN_CAUSES:
            record.update({
                "recovery_applied": False, "needs_human": True,
                "recovery_pass": None, "recovered": False, "final_pass": False,
                "outcome": "human_handoff",
            })
        else:
            recovery_dir.mkdir(parents=True, exist_ok=True)
            instruction = recovery_instructions(predicted)
            max_steps = recovery_max_steps(predicted)
            run_options = dict(
                reference_length=task.get("reference_length"), headless=args.headless, task_dir=recovery_dir,
                recovery_instructions=instruction, condition="browser_use_classifier_recovery",
                recovery_metadata={"predicted_cause": predicted, "classifier_engine": args.classifier_engine,
                                   "classifier_model": args.classifier_model, "retry_count": 1},
                som_overlay=True,
            )
            if max_steps is not None:
                run_options["max_steps"] = max_steps
            outcome = asyncio.run(run_browser_use_task(args.task_id, description, website, **run_options))
            recovery_result = outcome["result"]
            recovery_eval, recovery_blocked = _judge(args.task_id, description, recovery_dir, recovery_result)
            recovery_pass = bool(recovery_eval.get("pass")) and not recovery_blocked
            record.update({
                "recovery_applied": True, "needs_human": False,
                "recovery_method": instruction, "recovery_max_steps": max_steps,
                "recovery_blocked": recovery_blocked,
                "recovery_pass": recovery_pass, "recovered": recovery_pass, "final_pass": recovery_pass,
                "outcome": "recovered" if recovery_pass else "recovery_failed",
            })

    record["finished_at"] = now()
    (root / out_name).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: record.get(k) for k in
                      ("task_id", "baseline_pass", "predicted_cause", "recovered", "final_pass", "outcome")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
