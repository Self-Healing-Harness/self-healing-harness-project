#!/usr/bin/env python3
"""Sample a held-out Online-Mind2Web test set for the Baseline vs. Our Method experiment.

Draws N tasks (default 30) from the OMW pool (`data/task_list.json`) that were NOT
used in the 91-task recovery cohort (`data/evaluation_set.json`), stratified by
difficulty in the pool's proportions, with a fixed seed for reproducibility.

Output: data/heldout_30.json  { "name", "seed", "tasks": [...] }
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
POOL_FILE = PROJECT_ROOT / "data" / "task_list.json"
USED_FILE = PROJECT_ROOT / "data" / "evaluation_set.json"
DIFFICULTIES = ("easy", "medium", "hard")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sample a held-out OMW test set")
    parser.add_argument("--n", type=int, default=30)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "heldout_30.json")
    args = parser.parse_args()

    pool = json.loads(POOL_FILE.read_text())
    pool = pool if isinstance(pool, list) else pool.get("tasks", [])
    used = {t["task_id"] for t in json.loads(USED_FILE.read_text())}
    fresh = [t for t in pool if t["task_id"] not in used]

    # Target counts stratified by the FULL pool's difficulty proportions.
    pool_counts = Counter(t.get("difficulty", "medium") for t in pool)
    total_pool = sum(pool_counts[d] for d in DIFFICULTIES)
    targets = {d: round(args.n * pool_counts[d] / total_pool) for d in DIFFICULTIES}
    # Fix rounding drift so the targets sum to exactly n.
    drift = args.n - sum(targets.values())
    if drift:
        order = sorted(DIFFICULTIES, key=lambda d: pool_counts[d], reverse=True)
        for i in range(abs(drift)):
            targets[order[i % len(order)]] += 1 if drift > 0 else -1

    rng = random.Random(args.seed)
    by_diff = {d: [t for t in fresh if t.get("difficulty", "medium") == d] for d in DIFFICULTIES}
    picked = []
    for d in DIFFICULTIES:
        bucket = by_diff[d][:]
        rng.shuffle(bucket)
        take = min(targets[d], len(bucket))
        picked.extend(bucket[:take])
    # Backfill if any bucket was short.
    if len(picked) < args.n:
        picked_ids = {t["task_id"] for t in picked}
        remainder = [t for t in fresh if t["task_id"] not in picked_ids]
        rng.shuffle(remainder)
        picked.extend(remainder[: args.n - len(picked)])
    rng.shuffle(picked)

    tasks = [{
        "task_id": t["task_id"],
        "task": t["task"],
        "website": t["website"],
        "difficulty": t.get("difficulty", "medium"),
        "reference_length": t.get("reference_length"),
    } for t in picked[: args.n]]

    payload = {
        "name": f"OMW held-out test set (n={len(tasks)}, seed={args.seed})",
        "source": "data/task_list.json minus data/evaluation_set.json (the 91 used tasks)",
        "seed": args.seed,
        "difficulty_targets": targets,
        "difficulty_actual": dict(Counter(t["difficulty"] for t in tasks)),
        "tasks": tasks,
    }
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {args.output}  ({len(tasks)} tasks)")
    print("difficulty targets:", targets)
    print("difficulty actual: ", payload["difficulty_actual"])
    for t in tasks:
        print(f"  [{t['difficulty']:<6}] {t['task_id']}  {t['task'][:70]}")


if __name__ == "__main__":
    main()
