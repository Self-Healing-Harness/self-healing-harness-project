#!/usr/bin/env python3
"""Select five audited Browser Use failures per cause with a fixed seed."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from openpyxl import load_workbook

PROJECT_ROOT = Path(__file__).parent.parent
CAUSES = ("Environment", "Reasoning", "Grounding", "Task/Judge")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--per-cause", type=int, default=5)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data/recovery_pilot_20.json")
    args = parser.parse_args()

    workbook = load_workbook(
        PROJECT_ROOT / "data/annotations/all_40_failures.xlsx", data_only=True, read_only=True
    )
    rows = workbook["40 Failure Cases"].iter_rows(values_only=True)
    headers = [str(value or "").strip() for value in next(rows)]
    grouped = {cause: [] for cause in CAUSES}
    for values in rows:
        record = dict(zip(headers, values))
        cause = str(record.get("Human Label") or "").strip()
        if cause in grouped:
            grouped[cause].append({
                "task_id": str(record.get("Task ID") or "").strip(),
                "cause": cause,
                "website": str(record.get("Website") or "").strip(),
                "task": str(record.get("Task") or "").strip(),
                "human_recovery_note": str(record.get("Recovery") or "").strip(),
            })
    workbook.close()

    randomizer = random.Random(args.seed)
    selected = []
    for cause in CAUSES:
        candidates = sorted(grouped[cause], key=lambda item: item["task_id"])
        if len(candidates) < args.per_cause:
            raise ValueError(f"{cause} has only {len(candidates)} audited failures")
        selected.extend(randomizer.sample(candidates, args.per_cause))

    artifact = {
        "seed": args.seed,
        "per_cause": args.per_cause,
        "label_source": "data/annotations/all_40_failures.xlsx#Human Label",
        "tasks": selected,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, indent=2, ensure_ascii=False) + "\n")
    print(f"Selected {len(selected)} tasks -> {args.output}")


if __name__ == "__main__":
    main()
