#!/usr/bin/env python3
"""Sample 20 more held-out OMW tasks and assemble the combined 50-task set.

Draws 20 tasks from the OMW pool (`data/task_list.json`) that were used in
NEITHER the 91-task recovery cohort (`data/evaluation_set.json`) NOR the first
held-out 30 (`data/heldout_30.json`), stratified by the pool's difficulty
proportions, with a fixed seed. Then writes the union 50-task set so the 30 and
the new 20 are one dataset while remaining physically distinct runs.

Outputs:
  data/heldout_extra_20.json  - the 20 new tasks { name, seed, tasks: [...] }
  data/heldout_50.json        - the combined 50 tasks (30 existing + 20 new)
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
POOL_FILE = PROJECT_ROOT / "data" / "task_list.json"
USED_91 = PROJECT_ROOT / "data" / "evaluation_set.json"
USED_30 = PROJECT_ROOT / "data" / "heldout_30.json"
DIFFICULTIES = ("easy", "medium", "hard")


def _norm(task: dict) -> dict:
    return {
        "task_id": task["task_id"],
        "task": task["task"],
        "website": task["website"],
        "difficulty": task.get("difficulty", "medium"),
        "reference_length": task.get("reference_length"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sample 20 more held-out OMW tasks and build the 50-task set")
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--seed", type=int, default=1)  # distinct from the first held-out set's seed 0
    args = parser.parse_args()

    pool = json.loads(POOL_FILE.read_text())
    pool = pool if isinstance(pool, list) else pool.get("tasks", [])
    used_91 = {t["task_id"] for t in json.loads(USED_91.read_text())}
    held_30 = json.loads(USED_30.read_text())["tasks"]
    used_30 = {t["task_id"] for t in held_30}
    excluded = used_91 | used_30
    fresh = [t for t in pool if t["task_id"] not in excluded]

    pool_counts = Counter(t.get("difficulty", "medium") for t in pool)
    total_pool = sum(pool_counts[d] for d in DIFFICULTIES)
    targets = {d: round(args.n * pool_counts[d] / total_pool) for d in DIFFICULTIES}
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
        picked.extend(bucket[: min(targets[d], len(bucket))])
    if len(picked) < args.n:
        picked_ids = {t["task_id"] for t in picked}
        remainder = [t for t in fresh if t["task_id"] not in picked_ids]
        rng.shuffle(remainder)
        picked.extend(remainder[: args.n - len(picked)])
    rng.shuffle(picked)
    extra = [_norm(t) for t in picked[: args.n]]

    extra_payload = {
        "name": f"OMW held-out EXTRA set (n={len(extra)}, seed={args.seed})",
        "source": "data/task_list.json minus the 91 used (evaluation_set.json) and the first held-out 30 (heldout_30.json)",
        "seed": args.seed,
        "results_group": "experiment_50",
        "difficulty_targets": targets,
        "difficulty_actual": dict(Counter(t["difficulty"] for t in extra)),
        "tasks": extra,
    }
    (PROJECT_ROOT / "data" / "heldout_extra_20.json").write_text(
        json.dumps(extra_payload, indent=2, ensure_ascii=False) + "\n")

    combined = [_norm(t) for t in held_30] + extra
    assert len({t["task_id"] for t in combined}) == len(combined), "duplicate task across 30 and extra-20"
    combined_payload = {
        "name": f"OMW held-out COMBINED set (n={len(combined)}: 30 + {len(extra)})",
        "source": "data/heldout_30.json (group experiment_30) + data/heldout_extra_20.json (group experiment_50)",
        "seeds": {"first_30": 0, "extra_20": args.seed},
        "difficulty_actual": dict(Counter(t["difficulty"] for t in combined)),
        "groups": {"first_30": "experiment_30", "extra_20": "experiment_50"},
        "tasks": combined,
    }
    (PROJECT_ROOT / "data" / "heldout_50.json").write_text(
        json.dumps(combined_payload, indent=2, ensure_ascii=False) + "\n")

    print(f"fresh pool (not in 91 or 30): {len(fresh)}")
    print(f"wrote data/heldout_extra_20.json ({len(extra)} new) targets={targets} actual={extra_payload['difficulty_actual']}")
    print(f"wrote data/heldout_50.json ({len(combined)} total) actual={combined_payload['difficulty_actual']}")
    for t in extra:
        print(f"  [{t['difficulty']:<6}] {t['task_id']}  {t['task'][:66]}")


if __name__ == "__main__":
    main()
