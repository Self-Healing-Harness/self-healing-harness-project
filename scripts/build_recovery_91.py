#!/usr/bin/env python3
"""Build the recovery cohort for the amended 91-task evaluation set."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook

from src.healing.cause_recovery import recovery_instructions, recovery_max_steps, recovery_mode

PROJECT_ROOT = Path(__file__).parent.parent
TASK_FILE = PROJECT_ROOT / "data" / "evaluation_set.json"
ANNOTATIONS = PROJECT_ROOT / "data" / "annotations" / "all_40_failures.xlsx"
RESULTS = PROJECT_ROOT / "results" / "browser_use"
OUTPUT = PROJECT_ROOT / "data" / "recovery_91.json"


def human_annotations() -> dict[str, dict]:
    workbook = load_workbook(ANNOTATIONS, read_only=True, data_only=True)
    sheet = workbook.active
    rows = sheet.iter_rows(values_only=True)
    headers = [str(value or "").strip() for value in next(rows)]
    annotations = {}
    for values in rows:
        record = dict(zip(headers, values))
        task_id = str(record.get("Task ID") or "").strip()
        label = str(record.get("Human Label") or "").strip()
        if task_id and label:
            annotations[task_id] = record
    workbook.close()
    return annotations


def main() -> None:
    tasks = json.loads(TASK_FILE.read_text())
    annotations = human_annotations()
    cohort = []
    excluded = []
    passing = 0
    for task in tasks:
        task_id = task["task_id"]
        evaluation_path = RESULTS / task_id / "evaluation.json"
        if not evaluation_path.exists():
            excluded.append({"task_id": task_id, "reason": "not_evaluated"})
            continue
        evaluation = json.loads(evaluation_path.read_text())
        if evaluation.get("pass") is True:
            passing += 1
            continue
        annotation = annotations.get(task_id)
        if not annotation:
            excluded.append({"task_id": task_id, "reason": "human_label_required"})
            continue
        cause = str(annotation["Human Label"]).strip()
        cohort.append({
            "task_id": task_id,
            "task": task["task"],
            "website": task["website"],
            "difficulty": task["difficulty"],
            "cause": cause,
            "mode": recovery_mode(cause),
            "max_steps": recovery_max_steps(cause),
            "policy": recovery_instructions(cause),
            "human_root_cause": str(annotation.get("Root Cause (Human)") or annotation.get("Root Cause") or "").strip(),
            "human_recovery_note": str(annotation.get("Recovery") or "").strip(),
            "baseline_artifact": f"results/browser_use/{task_id}",
        })

    causes = Counter(item["cause"] for item in cohort)
    modes = Counter(item["mode"] for item in cohort)
    payload = {
        "name": "Amended 91-task recovery cohort",
        "task_file": "data/evaluation_set.json",
        "label_source": "data/annotations/all_40_failures.xlsx#Human Label",
        "selected_tasks": len(tasks),
        "baseline_passes": passing,
        "baseline_failures": len(cohort) + sum(item["reason"] == "human_label_required" for item in excluded),
        "recoverable_tasks": len(cohort),
        "cause_counts": dict(causes),
        "mode_counts": dict(modes),
        "excluded": excluded,
        "tasks": cohort,
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {len(cohort)} recovery tasks to {OUTPUT}")
    print(f"Causes: {dict(causes)}")
    print(f"Modes: {dict(modes)}")
    print(f"Excluded: {len(excluded)}")


if __name__ == "__main__":
    main()
