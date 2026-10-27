#!/usr/bin/env python3
"""Export a held-out task set to an Excel workbook for human classification.

Produces a shareable .xlsx so other people can label each baseline failure's
cause (the same 5-class taxonomy the classifier uses). Works for either set:

    .venv/bin/python scripts/export_heldout_xlsx.py --set 30
    .venv/bin/python scripts/export_heldout_xlsx.py --set 50

--set 30 reads results/experiment_30; --set 50 merges the first 30
(experiment_30) with the 20 more (experiment_50) into one 50-task workbook,
resolving each task's screenshots from whichever group it ran in.

Three sheets: "Classify failures" (one row per baseline failure with task,
WebJudge reasoning, an embedded final-state screenshot, and a dropdown-validated
"Human cause" column + notes), "All tasks" (reference list), and "Cause guide".
The classifier's own guess is left out so human labels stay independent.
Requires the project venv (Pillow for the images).
"""
from __future__ import annotations

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image as PILImage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS = PROJECT_ROOT / "results"

CAUSES = ["Environment", "Reasoning", "Grounding", "Insufficient Budget", "Task/Judge"]
CAUSE_GUIDE = [
    ("Environment", "A site-side block stopped the agent: CAPTCHA, login wall, 403/Cloudflare, "
                    "region lock, paywall, HTTP/network error, or unavailable content.",
     "Reload once; never bypass the block (reports to a human if it persists)."),
    ("Reasoning", "The page was reachable and operable, but the agent planned wrong: skipped a "
                  "required filter/constraint, mis-read the task, or stopped with the wrong answer.",
     "Requirement checklist: every task constraint must have visible evidence before finishing."),
    ("Grounding", "The agent knew what to do but mis-acted on the UI: clicked/typed the wrong "
                  "element, used a stale index, or didn't verify the page changed.",
     "Semantic retargeting: act by role/name/label/text, verify the page state, one corrected retry."),
    ("Insufficient Budget", "The agent was on the right track and making correct progress, but the "
                            "15-step limit cut it off before finishing. Use only when no other cause fits.",
     "Rerun with the budget raised to 30 steps."),
    ("Task/Judge", "Not the agent's fault: the task is ambiguous/impossible/unsupported, or WebJudge "
                   "scored it wrong. These go to a human, not automatic recovery.",
     "Human handoff (no automatic rerun)."),
]

HEAD_FILL = PatternFill("solid", fgColor="1F2933")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=10)
PASS_FILL = PatternFill("solid", fgColor="E3F0DD")
FAIL_FILL = PatternFill("solid", fgColor="F7E0D8")
INPUT_FILL = PatternFill("solid", fgColor="FFF7D6")
THIN = Side(style="thin", color="C9C7BD")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP_TOP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _load_records(which: str, summary: str = "experiment_summary.json") -> list[dict]:
    """Return per-task records, each tagged with its results group."""
    def tag(path: Path, group: str) -> list[dict]:
        recs = _read_json(path / summary, {}).get("records", [])
        for r in recs:
            r["_group"] = group
        return recs

    records = tag(RESULTS / "experiment_30", "experiment_30")
    if which == "50":
        records = records + tag(RESULTS / "experiment_50", "experiment_50")
    return records


def _style_header(ws, row: int, ncols: int) -> None:
    for col in range(1, ncols + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER


def _embed_final_screenshot(ws, cell: str, group: str, task_id: str, max_w: int = 260) -> int:
    shots = sorted((RESULTS / group / task_id / "baseline" / "trajectory").glob("*.png"))
    if not shots:
        ws[cell] = "No screenshot recorded"
        ws[cell].alignment = WRAP_TOP
        return 60
    with PILImage.open(shots[-1]) as image:
        width, height = image.size
    scale = min(1.0, max_w / width)
    picture = XLImage(str(shots[-1]))
    picture.width, picture.height = int(width * scale), int(height * scale)
    ws.add_image(picture, cell)
    return int(height * scale * 0.78) + 8


def _trajectory_thumb(path: Path, keepalive: list, target_w: int = 210):
    """Downscale a screenshot to a thumbnail (keeps the workbook small)."""
    with PILImage.open(path) as image:
        image = image.convert("RGB")
        scale = min(1.0, target_w / image.width)
        thumb = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    buffer = BytesIO()
    thumb.save(buffer, format="PNG")
    buffer.seek(0)
    keepalive.append(buffer)
    picture = XLImage(buffer)
    picture.width, picture.height = thumb.width, thumb.height
    return picture, thumb.width, thumb.height


def _build_trajectory_sheet(wb, records: list[dict]) -> None:
    """One band per task: header + the baseline step screenshots left-to-right."""
    ws = wb.create_sheet("Trajectories")
    keepalive: list = []  # keep BytesIO streams alive until wb.save()
    max_cols = 18
    for idx in range(1, max_cols + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 30

    row = 1
    for i, record in enumerate(records, 1):
        group = record.get("_group", "experiment_30")
        task_id = record.get("task_id", "")
        shots = sorted((RESULTS / group / task_id / "baseline" / "trajectory").glob("*.png"))
        passed = bool(record.get("baseline_pass"))
        outcome = "baseline PASS" if passed else f"baseline FAIL → {record.get('outcome', '')}"
        header = (f"#{i}  [{record.get('difficulty', '')}]  {record.get('task', '')}"
                  f"   ·   {outcome}   ·   {len(shots)} steps   ·   {task_id}")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=max_cols)
        hcell = ws.cell(row, 1, header)
        hcell.font = Font(bold=True, size=10, color="FFFFFF")
        hcell.fill = PASS_FILL if passed else HEAD_FILL
        if passed:
            hcell.font = Font(bold=True, size=10, color="1F2933")
        hcell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.row_dimensions[row].height = 26

        shot_row, caption_row = row + 1, row + 2
        if not shots:
            ws.cell(shot_row, 1, "No screenshots recorded").alignment = WRAP_TOP
            row = shot_row + 2
            continue
        thumb_h = 100
        for step, path in enumerate(shots[:max_cols], 1):
            picture, _, thumb_h = _trajectory_thumb(path, keepalive)
            ws.add_image(picture, f"{get_column_letter(step)}{shot_row}")
            cap = ws.cell(caption_row, step, f"Step {step}")
            cap.font = Font(size=8, color="6E746B")
            cap.alignment = CENTER
        ws.row_dimensions[shot_row].height = int(thumb_h * 0.75) + 4
        ws.row_dimensions[caption_row].height = 12
        row = caption_row + 2  # one blank spacer row between tasks
    ws.freeze_panes = "A1"


def main() -> None:
    parser = argparse.ArgumentParser(description="Export a held-out set to a classification workbook")
    parser.add_argument("--set", dest="which", choices=["30", "50"], default="30")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    out = args.out or (PROJECT_ROOT / "data" / "annotations" / f"heldout_{args.which}_classification.xlsx")

    records = _load_records(args.which)
    if not records:
        sys.exit("No records found - run the pipeline experiment(s) first.")
    failures = [r for r in records if not r.get("baseline_pass")]

    wb = Workbook()

    # ---- Sheet 1: failures to classify (with embedded screenshots) ----
    ws = wb.active
    ws.title = "Classify failures"
    headers = ["#", "Task ID", "Difficulty", "Website", "Task",
               "WebJudge reasoning (why it failed)", "Final screenshot",
               "Human cause  <-- fill in", "Notes (optional)"]
    ws.append(headers)
    _style_header(ws, 1, len(headers))
    for idx, width in enumerate([4, 20, 11, 26, 46, 60, 40, 22, 30], 1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    dv = DataValidation(type="list", formula1='"%s"' % ",".join(CAUSES), allow_blank=True,
                        showDropDown=False, promptTitle="Pick one cause",
                        prompt="Choose the single best cause for this failure.")
    ws.add_data_validation(dv)

    for i, record in enumerate(failures, 1):
        group = record.get("_group", "experiment_30")
        task_id = record.get("task_id", "")
        evaluation = _read_json(RESULTS / group / task_id / "baseline" / "evaluation.json", {})
        row = i + 1
        ws.cell(row, 1, i)
        ws.cell(row, 2, task_id)
        ws.cell(row, 3, record.get("difficulty", ""))
        ws.cell(row, 4, record.get("website", ""))
        ws.cell(row, 5, record.get("task", ""))
        ws.cell(row, 6, evaluation.get("reasoning", ""))
        img_height = _embed_final_screenshot(ws, f"G{row}", group, task_id)
        ws.cell(row, 8).fill = INPUT_FILL
        dv.add(ws.cell(row, 8))
        ws.cell(row, 9).fill = INPUT_FILL
        ws.row_dimensions[row].height = max(img_height, 90)
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row, col)
            cell.border = BORDER
            if col != 7:
                cell.alignment = CENTER if col in (1, 3, 8) else WRAP_TOP
    ws.freeze_panes = "A2"

    # ---- Sheet 2: all tasks reference ----
    ref = wb.create_sheet("All tasks")
    ref_headers = ["#", "Task ID", "Difficulty", "Website", "Task", "Set", "Baseline", "Needs classifying?"]
    ref.append(ref_headers)
    _style_header(ref, 1, len(ref_headers))
    for idx, width in enumerate([4, 20, 11, 28, 56, 14, 12, 18], 1):
        ref.column_dimensions[get_column_letter(idx)].width = width
    for i, record in enumerate(records, 1):
        passed = bool(record.get("baseline_pass"))
        group = record.get("_group", "experiment_30")
        set_label = "first 30" if group == "experiment_30" else "extra 20"
        row = i + 1
        values = [i, record.get("task_id", ""), record.get("difficulty", ""), record.get("website", ""),
                  record.get("task", ""), set_label, "PASS" if passed else "FAIL",
                  "No - baseline passed" if passed else "Yes"]
        for col, value in enumerate(values, 1):
            cell = ref.cell(row, col, value)
            cell.border = BORDER
            cell.alignment = CENTER if col in (1, 3, 6, 7, 8) else WRAP_TOP
            if col == 7:
                cell.fill = PASS_FILL if passed else FAIL_FILL
    ref.freeze_panes = "A2"

    # ---- Sheet 3: cause guide ----
    guide = wb.create_sheet("Cause guide")
    guide.append(["Cause", "When to choose it", "Recovery it maps to"])
    _style_header(guide, 1, 3)
    for idx, width in enumerate([22, 78, 56], 1):
        guide.column_dimensions[get_column_letter(idx)].width = width
    for cause, definition, recovery in CAUSE_GUIDE:
        guide.append([cause, definition, recovery])
    for row in range(2, 2 + len(CAUSE_GUIDE)):
        guide.row_dimensions[row].height = 58
        for col in range(1, 4):
            cell = guide.cell(row, col)
            cell.border = BORDER
            cell.alignment = WRAP_TOP
            if col == 1:
                cell.font = Font(bold=True)

    # ---- Sheet 4: results (three-condition findings export) ----
    naive_by_id = {r["task_id"]: r for r in _load_records(args.which, "experiment_summary_naive.json")}
    res = wb.create_sheet("Results")
    n = len(records)
    base_pass = sum(1 for r in records if r.get("baseline_pass"))
    our_pass = sum(1 for r in records if r.get("final_pass"))
    naive_pass = sum(1 for r in naive_by_id.values() if r.get("final_pass"))
    pct = lambda p: f"{p / n:.0%}" if n else "—"
    res.append([f"Held-out OMW pipeline results  ·  n = {n} tasks  ·  temp 0.0 / seed 0"])
    res.cell(1, 1).font = Font(bold=True, size=12)
    res.append([])
    res.append(["Condition", "Passed", "Success rate", "Recovered / attempted"])
    _style_header(res, 3, 4)
    summary_rows = [
        ("Baseline (single run)", base_pass, pct(base_pass), "—"),
        ("Random retry (blind rerun)", naive_pass, pct(naive_pass),
         f"{sum(1 for r in naive_by_id.values() if r.get('recovered') is True)} / "
         f"{sum(1 for r in naive_by_id.values() if r.get('recovery_applied'))}"),
        ("Our Method (classify + recovery)", our_pass, pct(our_pass),
         f"{sum(1 for r in records if r.get('recovered') is True)} / "
         f"{sum(1 for r in records if r.get('recovery_applied'))}"),
    ]
    for label, passed, rate, rec in summary_rows:
        res.append([label, f"{passed} / {n}", rate, rec])
        row = res.max_row
        tone = PASS_FILL if label.startswith("Our Method") else None
        for col in range(1, 5):
            res.cell(row, col).border = BORDER
            res.cell(row, col).alignment = CENTER if col > 1 else WRAP_TOP
            if tone:
                res.cell(row, col).fill = tone

    res.append([])
    per_task_header = res.max_row + 1
    res.append(["#", "Task ID", "Difficulty", "Set", "Task",
                "Baseline", "Random retry", "Our Method", "Predicted cause", "Outcome"])
    _style_header(res, per_task_header, 10)
    mark = lambda v: "PASS" if v else "FAIL"
    for i, record in enumerate(records, 1):
        tid = record.get("task_id", "")
        nrec = naive_by_id.get(tid, {})
        row = [i, tid, record.get("difficulty", ""),
               "first 30" if record.get("_group") == "experiment_30" else "extra 20",
               record.get("task", ""),
               mark(record.get("baseline_pass")), mark(nrec.get("final_pass")), mark(record.get("final_pass")),
               record.get("predicted_cause") or ("—" if record.get("baseline_pass") else ""),
               record.get("outcome", "")]
        res.append(row)
        r = res.max_row
        for col in range(1, 11):
            cell = res.cell(r, col)
            cell.border = BORDER
            cell.alignment = CENTER if col in (1, 3, 4, 6, 7, 8) else WRAP_TOP
            if col in (6, 7, 8):
                cell.fill = PASS_FILL if cell.value == "PASS" else FAIL_FILL
    for idx, width in enumerate([4, 20, 10, 10, 50, 11, 13, 12, 18, 18], 1):
        res.column_dimensions[get_column_letter(idx)].width = width
    res.freeze_panes = f"A{per_task_header + 1}"

    # ---- Sheet 5: full step-by-step trajectories (one band per task) ----
    _build_trajectory_sheet(wb, records)

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    try:
        shown = out.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        shown = out
    print(f"Wrote {shown}")
    print(f"  {len(failures)} failures to classify · {len(records)} tasks total (set={args.which})")


if __name__ == "__main__":
    main()
