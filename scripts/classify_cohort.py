#!/usr/bin/env python3
"""Stage B: classify every recoverable failure from saved baseline artifacts.

Runs the failure classifier (default engine `llm`) over each task in
`data/recovery_91.json`, reading the existing baseline trajectory under
`results/browser_use/<task_id>/`. No browser is launched. Produces a
confusion matrix of predicted vs. human (audited) cause so classifier
accuracy can be measured before any recovery browser runs are spent.

The two human-confirmed Success cases are classified but excluded from the
confusion matrix (they are judge false-negatives, not a predictable cause).

Output: experiments/classification_cohort.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.harness.config import FAILURE_CLASSIFIER_MODEL, RESULTS_DIR, PROJECT_ROOT
from src.harness.failure_classifier import FAILURE_TYPES, classify_failure

COHORT_FILE = PROJECT_ROOT / "data" / "recovery_91.json"
BASELINE_GROUP = "browser_use"
# Human labels that are not a predictable cause class (judge false-negatives).
NON_CAUSE_LABELS = {"Success!", "Successed"}


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify the recoverable-failure cohort from saved artifacts")
    parser.add_argument("--engine", default="llm")
    parser.add_argument("--model", default=FAILURE_CLASSIFIER_MODEL)
    parser.add_argument("--limit", type=int, default=0, help="Classify only the first N tasks (0 = all)")
    parser.add_argument("--output", type=Path,
                        default=PROJECT_ROOT / "experiments" / "classification_cohort.json")
    args = parser.parse_args()

    tasks = json.loads(COHORT_FILE.read_text())["tasks"]
    if args.limit:
        tasks = tasks[: args.limit]

    records = []
    confusion: dict[str, Counter] = defaultdict(Counter)  # human -> Counter(predicted)
    errors = []

    for index, task in enumerate(tasks, start=1):
        task_id = task["task_id"]
        human = task["cause"]
        task_dir = RESULTS_DIR / BASELINE_GROUP / task_id
        print(f"[{index}/{len(tasks)}] {human:<20} {task_id}", flush=True)
        try:
            classification = classify_failure(task_dir, engine=args.engine, model=args.model)
            predicted = classification["failure_type"]
        except Exception as error:  # noqa: BLE001 - record and continue
            errors.append({"task_id": task_id, "human": human, "error": str(error)[:500]})
            print(f"    ERROR: {str(error)[:200]}", flush=True)
            continue
        correct = predicted == human
        records.append({
            "task_id": task_id,
            "human": human,
            "predicted": predicted,
            "correct": correct,
            "confidence": classification.get("confidence"),
            "summary": classification.get("summary", ""),
        })
        if human not in NON_CAUSE_LABELS:
            confusion[human][predicted] += 1
        mark = "OK " if correct else "XX "
        print(f"    {mark}predicted={predicted}", flush=True)

    scored = [r for r in records if r["human"] not in NON_CAUSE_LABELS]
    n_correct = sum(1 for r in scored if r["correct"])
    accuracy = (n_correct / len(scored)) if scored else 0.0

    # Per-class recall
    per_class = {}
    for human in FAILURE_TYPES:
        total = sum(1 for r in scored if r["human"] == human)
        hit = sum(1 for r in scored if r["human"] == human and r["correct"])
        if total:
            per_class[human] = {"recall": round(hit / total, 3), "correct": hit, "total": total}

    confusion_table = {h: dict(c) for h, c in confusion.items()}

    summary = {
        "engine": args.engine,
        "model": args.model,
        "n_tasks": len(records),
        "n_scored": len(scored),
        "n_correct": n_correct,
        "accuracy": round(accuracy, 3),
        "per_class_recall": per_class,
        "confusion_human_to_predicted": confusion_table,
        "excluded_non_cause": [r for r in records if r["human"] in NON_CAUSE_LABELS],
        "errors": errors,
        "records": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")

    print("\n==== CLASSIFIER ACCURACY (vs human labels) ====")
    print(f"overall: {n_correct}/{len(scored)} = {accuracy:.0%}")
    for human, stats in per_class.items():
        print(f"  {human:<20} recall {stats['correct']}/{stats['total']} = {stats['recall']:.0%}")
    print("\nconfusion (human → predicted):")
    for human in sorted(confusion_table):
        print(f"  {human:<20} -> {dict(confusion_table[human])}")
    if errors:
        print(f"\n{len(errors)} errors (see output file)")
    print(f"\nwrote {args.output}")


if __name__ == "__main__":
    main()
