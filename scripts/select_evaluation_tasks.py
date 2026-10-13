#!/usr/bin/env python3
"""Create the fixed, balanced Phase 2 evaluation and pilot task sets."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
DEFAULT_POOL = PROJECT_ROOT / "data" / "task_list.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "evaluation_set.json"
DEFAULT_PILOT = PROJECT_ROOT / "data" / "pilot_task_ids.json"
DEFAULT_MANIFEST = PROJECT_ROOT / "data" / "evaluation_set_manifest.json"
DIFFICULTIES = ("easy", "medium", "hard")


def _load_pool(path: Path) -> list[dict]:
    data = json.loads(path.read_text())
    if not isinstance(data, list):
        raise ValueError(f"Task pool must be a JSON list: {path}")

    tasks = []
    for item in data:
        task = {
            "task_id": item.get("task_id"),
            "task": item.get("task") or item.get("confirmed_task"),
            "website": item.get("website") or item.get("start_url"),
            "difficulty": item.get("difficulty") or item.get("level"),
            "reference_length": item.get("reference_length"),
        }
        if not all(task.get(key) for key in ("task_id", "task", "website", "difficulty")):
            raise ValueError(f"Incomplete task metadata for {task.get('task_id') or '<unknown>'}")
        tasks.append(task)

    ids = [task["task_id"] for task in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Task pool contains duplicate task IDs")
    return tasks


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Select 30 easy, 30 medium, and 30 hard tasks")
    parser.add_argument("--pool", type=Path, default=DEFAULT_POOL)
    parser.add_argument("--seed", type=int, default=20261009)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--pilot-output", type=Path, default=DEFAULT_PILOT)
    parser.add_argument("--manifest-output", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()

    pool = _load_pool(args.pool)
    buckets = {difficulty: sorted(
        (task for task in pool if task["difficulty"] == difficulty),
        key=lambda task: task["task_id"],
    ) for difficulty in DIFFICULTIES}
    for difficulty, tasks in buckets.items():
        if len(tasks) < 30:
            raise ValueError(f"Need 30 {difficulty} tasks, found {len(tasks)}")

    rng = random.Random(args.seed)
    selected = []
    for difficulty in DIFFICULTIES:
        selected.extend(rng.sample(buckets[difficulty], 30))

    # The pilot spans every difficulty while keeping the full selection fixed.
    pilot = (
        rng.sample(selected[0:30], 2)
        + rng.sample(selected[30:60], 2)
        + rng.sample(selected[60:90], 1)
    )
    pilot_ids = [task["task_id"] for task in pilot]

    _write_json(args.output, selected)
    _write_json(args.pilot_output, {"task_ids": pilot_ids})
    selected_bytes = args.output.read_bytes()
    _write_json(args.manifest_output, {
        "selection_status": "fixed",
        "random_seed": args.seed,
        "source": str(args.pool.relative_to(PROJECT_ROOT)),
        "metadata_origin": "https://raw.githubusercontent.com/browserbase/stagehand/2785d0d1/packages/evals/datasets/onlineMind2Web/onlineMind2Web.jsonl",
        "source_task_count": len(pool),
        "source_difficulty_counts": dict(Counter(task["difficulty"] for task in pool)),
        "selected_task_count": len(selected),
        "selected_difficulty_counts": dict(Counter(task["difficulty"] for task in selected)),
        "pilot_task_ids": pilot_ids,
        "evaluation_set_sha256": hashlib.sha256(selected_bytes).hexdigest(),
    })
    print(f"Wrote {len(selected)} fixed tasks to {args.output}")
    print(f"Split: {dict(Counter(task['difficulty'] for task in selected))}")
    print(f"Pilot IDs: {', '.join(pilot_ids)}")


if __name__ == "__main__":
    main()
