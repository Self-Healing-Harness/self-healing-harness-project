#!/usr/bin/env python3
"""Baseline vs. Our Method experiment over a held-out OMW sample.

Runs each task through scripts/run_pipeline_task.py (baseline -> classify ->
recovery/human) with a bounded worker pool, then emits the head-to-head table:
Baseline success rate vs. Our Method (baseline passes + classifier-routed
recoveries), with a per-cause recovery breakdown and the human-handoff count.

Baseline and recovery run at temperature 0.0 / seed 0 (fixed in the baseline
module), so the two conditions are directly comparable.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
RESULTS_ROOT = PROJECT_ROOT / "results"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Baseline vs. Our Method pipeline experiment")
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data" / "heldout_30.json")
    parser.add_argument("--output-group", default="experiment_30")
    parser.add_argument("--classifier-engine", default="llm")
    parser.add_argument("--classifier-model", default="google/gemini-3-flash-preview")
    parser.add_argument("--mode", choices=["our_method", "naive_restart", "oracle"], default="our_method")
    parser.add_argument("--oracle-labels", type=Path, default=PROJECT_ROOT / "data" / "oracle_labels_30.json",
                        help="Human oracle labels (mode=oracle): {task_id: {label: <cause>}}")
    parser.add_argument("--workers", type=int, choices=range(1, 6), default=5)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--n", type=int, help="Run only the first N tasks (smoke test)")
    args = parser.parse_args()
    out_name = {"our_method": "pipeline.json", "naive_restart": "pipeline_naive.json",
                "oracle": "pipeline_oracle.json"}[args.mode]

    oracle_labels: dict[str, str] = {}
    if args.mode == "oracle":
        if not args.oracle_labels.exists():
            parser.error(f"Oracle labels not found: {args.oracle_labels}. Label the failures in the dashboard first.")
        raw = json.loads(args.oracle_labels.read_text())
        oracle_labels = {tid: (entry.get("label") if isinstance(entry, dict) else entry)
                         for tid, entry in raw.items()}

    payload = json.loads(args.task_file.read_text())
    tasks = payload["tasks"]
    if args.n:
        tasks = tasks[: args.n]
    results_dir = RESULTS_ROOT / args.output_group
    results_dir.mkdir(parents=True, exist_ok=True)
    started_at = now()

    def run_one(index: int, task: dict) -> dict:
        task_id = task["task_id"]
        pipeline_path = results_dir / task_id / out_name
        if args.resume and pipeline_path.exists():
            record = json.loads(pipeline_path.read_text())
            print(f"[{index}/{len(tasks)}] {task_id}: existing ({record.get('outcome')})", flush=True)
            return record
        command = [
            sys.executable, "-u", str(PROJECT_ROOT / "scripts" / "run_pipeline_task.py"),
            "--task-id", task_id, "--task-file", str(args.task_file),
            "--output-group", args.output_group, "--mode", args.mode,
            "--classifier-engine", args.classifier_engine,
            "--classifier-model", args.classifier_model,
        ]
        if args.mode == "oracle" and oracle_labels.get(task_id):
            command += ["--human-cause", oracle_labels[task_id]]
        if args.resume:
            command.append("--resume")
        if args.headless:
            command.append("--headless")
        log_path = results_dir / task_id / "console.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{index}/{len(tasks)}] {task.get('difficulty','?'):<6} · {task_id}", flush=True)
        with log_path.open("w") as log:
            completed = subprocess.run(command, cwd=PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT)
        if completed.returncode:
            return {"task_id": task_id, "error": f"process_exit_{completed.returncode}"}
        return json.loads(pipeline_path.read_text()) if pipeline_path.exists() else {
            "task_id": task_id, "error": "missing_pipeline_record"}

    summary: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(run_one, i, t): t for i, t in enumerate(tasks, 1)}
        for future in as_completed(futures):
            summary.append(future.result())
    order = {t["task_id"]: i for i, t in enumerate(tasks)}
    summary.sort(key=lambda item: order.get(item.get("task_id"), len(order)))

    ok = [r for r in summary if "error" not in r]
    errors = [r for r in summary if "error" in r]
    n = len(ok)
    baseline_pass = sum(1 for r in ok if r.get("baseline_pass"))
    final_pass = sum(1 for r in ok if r.get("final_pass"))
    recovered = sum(1 for r in ok if r.get("recovered") is True)
    human = sum(1 for r in ok if r.get("needs_human"))
    recovery_attempts = sum(1 for r in ok if r.get("recovery_applied"))
    by_cause = Counter(r.get("predicted_cause") for r in ok if r.get("recovery_applied"))
    recov_by_cause = Counter(r.get("predicted_cause") for r in ok if r.get("recovered") is True)

    report = {
        "batch_id": args.output_group,
        "mode": args.mode,
        "task_file": args.task_file.name,
        "classifier": {"engine": args.classifier_engine, "model": args.classifier_model},
        "workers": args.workers,
        "temperature": 0.0,
        "seed": 0,
        "started_at": started_at,
        "finished_at": now(),
        "n_tasks": n,
        "errors": len(errors),
        "baseline": {"passed": baseline_pass, "rate": round(baseline_pass / n, 3) if n else 0},
        "our_method": {"passed": final_pass, "rate": round(final_pass / n, 3) if n else 0,
                        "recovered": recovered, "recovery_attempts": recovery_attempts,
                        "human_handoff": human},
        "lift": {"tasks": final_pass - baseline_pass,
                 "points": round((final_pass - baseline_pass) / n, 3) if n else 0},
        "recovery_by_predicted_cause": {c: {"attempted": by_cause[c], "recovered": recov_by_cause[c]}
                                        for c in by_cause},
        "records": summary,
    }
    summary_name = {"our_method": "experiment_summary.json", "naive_restart": "experiment_summary_naive.json",
                    "oracle": "experiment_summary_oracle.json"}[args.mode]
    (results_dir / summary_name).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    condition = {"our_method": "OUR METHOD", "naive_restart": "NAIVE RESTART",
                 "oracle": "ORACLE (HUMAN)"}[args.mode]
    print(f"\n==== BASELINE vs. {condition} ====")
    print(f"tasks scored: {n}" + (f"  ({len(errors)} errors)" if errors else ""))
    print(f"  Baseline     : {baseline_pass}/{n} = {report['baseline']['rate']:.0%}")
    print(f"  {condition:<12} : {final_pass}/{n} = {report['our_method']['rate']:.0%}  "
          f"(+{final_pass - baseline_pass} tasks, +{report['lift']['points']:.0%})")
    print(f"  recovered    : {recovered} of {recovery_attempts} rerun attempts")
    print(f"  human handoff: {human}")
    if by_cause and args.mode in {"our_method", "oracle"}:
        label = "human cause" if args.mode == "oracle" else "predicted cause"
        print(f"  recovery by {label} (recovered/attempted):")
        for c in by_cause:
            print(f"    {str(c):<20} {recov_by_cause[c]}/{by_cause[c]}")
    print(f"\nwrote {results_dir / summary_name}")
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
