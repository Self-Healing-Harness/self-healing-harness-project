#!/usr/bin/env python3
"""Pilot the LLM recovery planner on 5 human-labeled failures per cause.

For each selected failure it reuses the existing baseline trajectory
(results/browser_use/<id>), asks the LLM planner what to do, runs ONE recovery
attempt with the planner's free-form instruction + budget, and re-judges. It then
compares the planner's per-cause recovery to the fixed cause->method recovery
already recorded for the same tasks (results/recovery_current_20/<id>/recovery.json).

No human label or fixed mapping is used by the planner — diagnosis + prescription
happen in one call. Causes are only used to stratify the sample and to line up the
head-to-head against the fixed method.

    .venv/bin/python scripts/run_planner_pilot.py --headless            # select + run 5/cause
    .venv/bin/python scripts/run_planner_pilot.py --task-id <id> --headless   # one task (worker)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.baselines.browser_use import run_browser_use_task
from src.harness.config import RESULTS_DIR, FAILURE_CLASSIFIER_MODEL, ensure_dirs
from src.harness.judge import evaluate
from src.healing.llm_planner import plan_recovery, plan_recovery_hybrid

COHORT = PROJECT_ROOT / "data" / "recovery_91.json"
CAUSES = ("Environment", "Reasoning", "Grounding", "Insufficient Budget")
FIXED_GROUP = "recovery_current_20"
GROUP_BY_MODE = {"free": "recovery_planner_pilot", "hybrid": "recovery_planner_hybrid_pilot"}
RESULTS_BY_MODE = {"free": "planner_pilot_results.json", "hybrid": "planner_hybrid_pilot_results.json"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_cohort() -> list[dict]:
    data = json.loads(COHORT.read_text())
    return data["tasks"] if isinstance(data, dict) and "tasks" in data else data


def select(seed: int, per_cause: int) -> list[dict]:
    by_cause: dict[str, list[dict]] = defaultdict(list)
    for task in load_cohort():
        if task.get("cause") in CAUSES:
            by_cause[task["cause"]].append(task)
    rng = random.Random(seed)
    picked = []
    for cause in CAUSES:
        bucket = by_cause[cause][:]
        rng.shuffle(bucket)
        picked.extend(bucket[:per_cause])
    return picked


def _provider_blocked(result: dict) -> bool:
    text = " ".join(str(s.get("execution_result") or "") for s in result.get("action_history", [])).lower()
    return "error code: 402" in text or "requires more credits" in text


def run_one(task: dict, model: str, headless: bool, mode: str) -> dict:
    task_id = task["task_id"]
    baseline_dir = RESULTS_DIR / "browser_use" / task_id
    out_dir = RESULTS_DIR / GROUP_BY_MODE[mode] / task_id
    out_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "task_id": task_id, "cause": task.get("cause"), "difficulty": task.get("difficulty"),
        "task": task.get("task"), "website": task.get("website"),
        "mode": mode, "planner_model": model, "started_at": now(),
    }
    plan = plan_recovery_hybrid(baseline_dir, model=model) if mode == "hybrid" else plan_recovery(baseline_dir, model=model)
    record.update({
        "diagnosis": plan["diagnosis"], "recovery_instruction": plan["recovery_instruction"],
        "planned_max_steps": plan["max_steps"], "should_retry": plan["should_retry"],
        "chosen_method": plan.get("chosen_method"), "chosen_cause": plan.get("chosen_cause"),
    })
    (out_dir / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n")

    if not plan["should_retry"]:
        record.update({"recovery_applied": False, "recovery_pass": None, "recovered": False,
                       "outcome": "planner_declined", "finished_at": now()})
    else:
        outcome = asyncio.run(run_browser_use_task(
            task_id, task.get("task"), task.get("website"),
            headless=headless, task_dir=out_dir, max_steps=plan["max_steps"],
            recovery_instructions=plan["recovery_instruction"],
            condition=f"browser_use_llm_planner_{mode}_recovery",
            recovery_metadata={"planner_model": model, "mode": mode, "chosen_method": plan.get("chosen_method"),
                               "planned_max_steps": plan["max_steps"], "retry_count": 1},
            som_overlay=True,
        ))
        result = outcome["result"]
        blocked = _provider_blocked(result)
        screenshots = list((out_dir / "trajectory").glob("*.png"))
        judgment = (evaluate(task_id, task.get("task"), task_dir=out_dir) if screenshots and not blocked
                    else {"pass": False, "reasoning": "No screenshots" if not blocked else "Provider block (402)",
                          "provider_blocked": blocked})
        (out_dir / "evaluation.json").write_text(json.dumps(judgment, indent=2) + "\n")
        recovered = bool(judgment.get("pass")) and not blocked
        record.update({
            "recovery_applied": True, "recovery_blocked": blocked,
            "recovery_pass": recovered, "recovered": recovered,
            "valid_for_effectiveness": not blocked,
            "outcome": "provider_blocked" if blocked else "recovered" if recovered else "recovery_failed",
            "finished_at": now(),
        })
    (out_dir / "planner_pilot.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: record.get(k) for k in ("task_id", "cause", "recovered", "outcome")}, ensure_ascii=False))
    return record


def _fixed_recovered(task_id: str) -> bool | None:
    path = RESULTS_DIR / FIXED_GROUP / task_id / "recovery.json"
    if not path.exists():
        return None
    return bool(json.loads(path.read_text()).get("recovered"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Pilot the LLM recovery planner (5 failures per cause)")
    parser.add_argument("--task-id", help="Run a single task (worker mode)")
    parser.add_argument("--mode", choices=["free", "hybrid"], default="hybrid",
                        help="free: LLM writes a custom fix; hybrid: LLM picks a known-good method or custom")
    parser.add_argument("--model", default=FAILURE_CLASSIFIER_MODEL)
    parser.add_argument("--per-cause", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    ensure_dirs()

    if args.task_id:
        task = next((t for t in load_cohort() if t["task_id"] == args.task_id), None)
        if not task:
            parser.error(f"Task {args.task_id} not in cohort")
        run_one(task, args.model, args.headless, args.mode)
        return

    tasks = select(args.seed, args.per_cause)
    results_dir = RESULTS_DIR / GROUP_BY_MODE[args.mode]
    results_dir.mkdir(parents=True, exist_ok=True)

    def worker(task: dict) -> dict:
        task_id = task["task_id"]
        done_path = results_dir / task_id / "planner_pilot.json"
        if args.resume and done_path.exists():
            return json.loads(done_path.read_text())
        command = [sys.executable, "-u", str(PROJECT_ROOT / "scripts" / "run_planner_pilot.py"),
                   "--task-id", task_id, "--mode", args.mode, "--model", args.model]
        if args.headless:
            command.append("--headless")
        log = results_dir / task_id / "console.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("w") as handle:
            proc = subprocess.run(command, cwd=PROJECT_ROOT, stdout=handle, stderr=subprocess.STDOUT)
        if proc.returncode or not done_path.exists():
            return {"task_id": task_id, "cause": task.get("cause"), "error": f"exit_{proc.returncode}"}
        return json.loads(done_path.read_text())

    started = now()
    records: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(worker, t): t for t in tasks}
        for i, future in enumerate(as_completed(futures), 1):
            rec = future.result()
            records.append(rec)
            print(f"[{i}/{len(tasks)}] {rec.get('cause')}: {rec.get('outcome') or rec.get('error')}", flush=True)
    order = {t["task_id"]: i for i, t in enumerate(tasks)}
    records.sort(key=lambda r: order.get(r.get("task_id"), 999))

    # Per-cause: planner recovered vs the fixed method on the same tasks.
    by_cause = {c: {"n": 0, "planner": 0, "fixed": 0, "declined": 0, "blocked": 0} for c in CAUSES}
    rows = []
    for r in records:
        c = r.get("cause")
        if c not in by_cause:
            continue
        b = by_cause[c]
        b["n"] += 1
        pr = r.get("recovered") is True
        fr = _fixed_recovered(r["task_id"])
        b["planner"] += int(pr)
        b["fixed"] += int(fr is True)
        b["declined"] += int(r.get("outcome") == "planner_declined")
        b["blocked"] += int(r.get("outcome") == "provider_blocked")
        rows.append({"task_id": r["task_id"], "cause": c, "difficulty": r.get("difficulty"),
                     "planner_recovered": pr, "fixed_recovered": fr, "chosen_method": r.get("chosen_method"),
                     "chosen_cause": r.get("chosen_cause"), "diagnosis": r.get("diagnosis"), "outcome": r.get("outcome")})

    totals = {k: sum(b[k] for b in by_cause.values()) for k in ("n", "planner", "fixed", "declined", "blocked")}
    method_counts = Counter(r.get("chosen_method") for r in records if r.get("chosen_method"))
    # How often the hybrid's chosen method agrees with the human cause label.
    agree = sum(1 for r in records if r.get("chosen_cause") and r.get("chosen_cause") == r.get("cause"))
    report = {
        "experiment": "llm_planner_pilot", "mode": args.mode, "planner_model": args.model, "seed": args.seed,
        "per_cause": args.per_cause, "started_at": started, "finished_at": now(),
        "by_cause": by_cause, "totals": totals, "chosen_method_counts": dict(method_counts),
        "chosen_cause_matches_human": agree, "errors": [r for r in records if "error" in r],
        "tasks": rows,
    }
    out = PROJECT_ROOT / "experiments" / RESULTS_BY_MODE[args.mode]
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    print(f"\n==== LLM PLANNER PILOT [{args.mode}] (recovered / n) ====")
    print(f"{'cause':22}{'planner':>10}{'fixed method':>14}")
    for c in CAUSES:
        b = by_cause[c]
        print(f"{c:22}{b['planner']}/{b['n']:>8}{b['fixed']}/{b['n']:>12}")
    print(f"{'TOTAL':22}{totals['planner']}/{totals['n']:>8}{totals['fixed']}/{totals['n']:>12}")
    if totals["declined"] or totals["blocked"]:
        print(f"(planner declined to retry: {totals['declined']} · provider-blocked: {totals['blocked']})")
    if method_counts:
        print(f"methods chosen: {dict(method_counts)} · chosen-cause matches human label: {agree}/{totals['n']}")
    print(f"\nwrote {out}")
    raise SystemExit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
