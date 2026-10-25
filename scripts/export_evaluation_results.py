#!/usr/bin/env python3
"""Export the selected evaluation tasks and recorded judgments to Excel."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

PROJECT_ROOT = Path(__file__).parent.parent
DEFAULT_TASKS = PROJECT_ROOT / "data" / "evaluation_set.json"
DEFAULT_RESULTS = PROJECT_ROOT / "results" / "browser_use"
DEFAULT_ANNOTATIONS = PROJECT_ROOT / "data" / "annotations" / "all_40_failures.xlsx"
DEFAULT_OUTPUT = PROJECT_ROOT / "results" / "evaluation_results.xlsx"


def read_json(path: Path) -> Any:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def load_tasks(path: Path) -> list[dict[str, Any]]:
    value = read_json(path)
    if isinstance(value, dict):
        value = value.get("tasks", [])
    if not isinstance(value, list):
        raise ValueError(f"Task file must contain a JSON list: {path}")
    return value


def load_human_annotations(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    sheet = load_workbook(path, read_only=True, data_only=True).active
    rows = sheet.iter_rows(values_only=True)
    headers = [str(value or "").strip() for value in next(rows)]
    annotations: dict[str, dict[str, Any]] = {}
    for values in rows:
        record = dict(zip(headers, values))
        task_id = str(record.get("Task ID") or "").strip()
        if task_id:
            annotations[task_id] = record
    return annotations


def text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def build_rows(tasks: list[dict[str, Any]], results_dir: Path, annotations: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for number, task in enumerate(tasks, 1):
        task_id = str(task.get("task_id") or "")
        task_dir = results_dir / task_id
        result = read_json(task_dir / "result.json")
        evaluation = read_json(task_dir / "evaluation.json")
        classification = read_json(task_dir / "classification.json")
        human = annotations.get(task_id, {})
        judged = evaluation.get("pass")
        verdict = "PASS" if judged is True else "FAIL" if judged is False else "NOT EVALUATED"
        rows.append({
            "Task #": number,
            "Task ID": task_id,
            "Task": task.get("task", ""),
            "Website": task.get("website", ""),
            "Difficulty": task.get("difficulty", ""),
            "Reference Length": task.get("reference_length", ""),
            "Agent Run Status": result.get("status", "NOT RUN"),
            "Agent Reported Success": result.get("agent_reported_success", ""),
            "WebJudge Verdict": verdict,
            "WebJudge Model": evaluation.get("judge_model", ""),
            "WebJudge Reasoning": evaluation.get("reasoning", ""),
            "WebJudge Key Points": evaluation.get("key_points", ""),
            "Failure Type (post-WebJudge GPT classifier)": classification.get("failure_type", "Not applicable" if judged is True else "Unclassified"),
            "Failure Confidence": classification.get("confidence", ""),
            "Failure Classification Summary": classification.get("summary", ""),
            "Failure Classification Evidence": text(classification.get("evidence")),
            "Recommended Action": classification.get("recommended_action", ""),
            "Classification Model": classification.get("classifier_model", classification.get("classifier", "")),
            "Classification Engine": classification.get("classification_engine", ""),
            "Original GPT Label": human.get("Original Label", ""),
            "Authoritative Human Label": human.get("Human Label", ""),
            "Human Root Cause": human.get("Root Cause (Human)", human.get("Root Cause", "")),
            "Human Failure Step": human.get("Failure Step", ""),
            "Human Evidence": human.get("Evidence", ""),
            "Human Recovery": human.get("Recovery", ""),
            "Artifact Directory": str(task_dir.relative_to(PROJECT_ROOT)),
        })
    return rows


def write_workbook(rows: list[dict[str, Any]], output: Path) -> None:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    tasks_sheet = workbook.create_sheet("All Tasks")

    verdicts = Counter(row["WebJudge Verdict"] for row in rows)
    failure_types = Counter(
        row["Failure Type (post-WebJudge GPT classifier)"]
        for row in rows
        if row["WebJudge Verdict"] == "FAIL"
    )
    human_types = Counter(
        row["Authoritative Human Label"] for row in rows if row["Authoritative Human Label"]
    )

    summary_rows = [
        ("Evaluation Results Export", ""),
        ("Total selected tasks", len(rows)),
        ("WebJudge PASS", verdicts["PASS"]),
        ("WebJudge FAIL", verdicts["FAIL"]),
        ("Not evaluated", verdicts["NOT EVALUATED"]),
        ("Pass rate", verdicts["PASS"] / (verdicts["PASS"] + verdicts["FAIL"]) if verdicts["PASS"] + verdicts["FAIL"] else 0),
        ("", ""),
        ("Post-WebJudge failure types", "Count"),
    ]
    summary_rows.extend(sorted(failure_types.items()))
    summary_rows.extend([("", ""), ("Authoritative human labels", "Count")])
    summary_rows.extend(sorted(human_types.items()))
    summary_rows.extend([
        ("", ""),
        ("Interpretation note", "WebJudge supplies PASS/FAIL and reasoning. Failure type is produced by the separate GPT failure classifier after a WebJudge failure; human labels are listed separately."),
    ])
    for row in summary_rows:
        summary.append(row)
    summary["A1"].font = Font(size=16, bold=True)
    summary["A8"].font = Font(bold=True)
    for cell in summary[1]:
        cell.fill = PatternFill("solid", fgColor="DCE6FF")
    for row_index in range(2, summary.max_row + 1):
        summary.cell(row_index, 1).font = Font(bold=True)
    summary["B6"].number_format = "0.0%"
    summary.column_dimensions["A"].width = 36
    summary.column_dimensions["B"].width = 110
    summary["B" + str(summary.max_row)].alignment = Alignment(wrap_text=True, vertical="top")

    headers = list(rows[0]) if rows else []
    tasks_sheet.append(headers)
    header_fill = PatternFill("solid", fgColor="24324A")
    for cell in tasks_sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for row in rows:
        tasks_sheet.append([row[header] for header in headers])

    verdict_column = headers.index("WebJudge Verdict") + 1
    for row_index in range(2, tasks_sheet.max_row + 1):
        verdict_cell = tasks_sheet.cell(row_index, verdict_column)
        color = "E2F0D9" if verdict_cell.value == "PASS" else "FCE4D6" if verdict_cell.value == "FAIL" else "E7E6E6"
        verdict_cell.fill = PatternFill("solid", fgColor=color)
        verdict_cell.font = Font(bold=True)
        for cell in tasks_sheet[row_index]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    widths = {
        "Task #": 9, "Task ID": 34, "Task": 58, "Website": 30, "Difficulty": 12,
        "Reference Length": 16, "Agent Run Status": 16, "Agent Reported Success": 20,
        "WebJudge Verdict": 18, "WebJudge Model": 28, "WebJudge Reasoning": 75,
        "WebJudge Key Points": 55, "Failure Type (post-WebJudge GPT classifier)": 25,
        "Failure Confidence": 18, "Failure Classification Summary": 65,
        "Failure Classification Evidence": 70, "Recommended Action": 60,
        "Classification Model": 28, "Classification Engine": 20, "Original GPT Label": 20,
        "Authoritative Human Label": 24, "Human Root Cause": 45, "Human Failure Step": 18,
        "Human Evidence": 70, "Human Recovery": 60, "Artifact Directory": 55,
    }
    for index, header in enumerate(headers, 1):
        tasks_sheet.column_dimensions[get_column_letter(index)].width = widths.get(header, 18)
    tasks_sheet.freeze_panes = "A2"
    tasks_sheet.auto_filter.ref = tasks_sheet.dimensions
    tasks_sheet.sheet_view.showGridLines = False
    tasks_sheet.row_dimensions[1].height = 42

    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export evaluation tasks, WebJudge verdicts, and failure labels to XLSX")
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--annotations", type=Path, default=DEFAULT_ANNOTATIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    tasks = load_tasks(args.tasks)
    rows = build_rows(tasks, args.results_dir, load_human_annotations(args.annotations))
    write_workbook(rows, args.output)
    verdicts = Counter(row["WebJudge Verdict"] for row in rows)
    print(f"Wrote {len(rows)} tasks to {args.output}")
    print(f"WebJudge: {verdicts['PASS']} PASS, {verdicts['FAIL']} FAIL, {verdicts['NOT EVALUATED']} NOT EVALUATED")


if __name__ == "__main__":
    main()
