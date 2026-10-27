#!/usr/bin/env python3
"""Export the held-out 30 tasks to an Excel workbook for human classification.

Produces a shareable .xlsx so other people can label each baseline failure's
cause (the same 5-class taxonomy the classifier uses). Three sheets:

  1. "Classify failures" - one row per baseline failure (the only runs that need
     a cause): task, website, WebJudge reasoning, an embedded final-state
     screenshot, and a dropdown-validated "Human Cause" column + notes.
  2. "All 30 tasks"       - reference list of every held-out task with its
     baseline outcome.
  3. "Cause guide"        - the 5 cause definitions and the recovery each maps to.

The classifier's own guess is deliberately left out so human labels stay
independent. Run with the project venv (Pillow is required for the images):

    .venv/bin/python scripts/export_heldout_30_xlsx.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image as PILImage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROUP = PROJECT_ROOT / "results" / "experiment_30"
OUT = PROJECT_ROOT / "data" / "annotations" / "heldout_30_classification.xlsx"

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


def _style_header(ws, row: int, ncols: int) -> None:
    for col in range(1, ncols + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER


def _embed_final_screenshot(ws, cell: str, task_id: str, max_w: int = 260) -> int:
    """Place the baseline final-state screenshot in a cell; return row height (pt)."""
    shots = sorted((GROUP / task_id / "baseline" / "trajectory").glob("*.png"))
    if not shots:
        ws[cell] = "No screenshot recorded"
        ws[cell].alignment = WRAP_TOP
        return 60
    path = shots[-1]
    with PILImage.open(path) as image:
        width, height = image.size
    scale = min(1.0, max_w / width)
    draw_w, draw_h = int(width * scale), int(height * scale)
    picture = XLImage(str(path))
    picture.width, picture.height = draw_w, draw_h
    ws.add_image(picture, cell)
    return int(draw_h * 0.78) + 8  # px -> approx points, plus padding


def main() -> None:
    summary = _read_json(GROUP / "experiment_summary.json", {})
    records = summary.get("records", [])
    if not records:
        sys.exit(f"No records in {GROUP / 'experiment_summary.json'} - run the pipeline experiment first.")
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
    widths = [4, 20, 11, 26, 46, 60, 40, 22, 30]
    for idx, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    dv = DataValidation(type="list", formula1='"%s"' % ",".join(CAUSES), allow_blank=True,
                        showDropDown=False, promptTitle="Pick one cause",
                        prompt="Choose the single best cause for this failure.")
    ws.add_data_validation(dv)

    for i, record in enumerate(failures, 1):
        task_id = record.get("task_id", "")
        evaluation = _read_json(GROUP / task_id / "baseline" / "evaluation.json", {})
        row = i + 1
        ws.cell(row, 1, i)
        ws.cell(row, 2, task_id)
        ws.cell(row, 3, record.get("difficulty", ""))
        ws.cell(row, 4, record.get("website", ""))
        ws.cell(row, 5, record.get("task", ""))
        ws.cell(row, 6, evaluation.get("reasoning", ""))
        img_height = _embed_final_screenshot(ws, f"G{row}", task_id)
        cause_cell = ws.cell(row, 8)
        cause_cell.fill = INPUT_FILL
        dv.add(cause_cell)
        notes_cell = ws.cell(row, 9)
        notes_cell.fill = INPUT_FILL
        ws.row_dimensions[row].height = max(img_height, 90)
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row, col)
            cell.border = BORDER
            if col != 7:
                cell.alignment = CENTER if col in (1, 3, 8) else WRAP_TOP
    ws.freeze_panes = "A2"

    # ---- Sheet 2: all 30 tasks reference ----
    ref = wb.create_sheet("All 30 tasks")
    ref_headers = ["#", "Task ID", "Difficulty", "Website", "Task", "Baseline outcome", "Needs classifying?"]
    ref.append(ref_headers)
    _style_header(ref, 1, len(ref_headers))
    for idx, width in enumerate([4, 20, 11, 28, 60, 16, 18], 1):
        ref.column_dimensions[get_column_letter(idx)].width = width
    for i, record in enumerate(records, 1):
        passed = bool(record.get("baseline_pass"))
        row = i + 1
        values = [i, record.get("task_id", ""), record.get("difficulty", ""), record.get("website", ""),
                  record.get("task", ""), "PASS" if passed else "FAIL",
                  "No - baseline passed" if passed else "Yes"]
        for col, value in enumerate(values, 1):
            cell = ref.cell(row, col, value)
            cell.border = BORDER
            cell.alignment = CENTER if col in (1, 3, 6, 7) else WRAP_TOP
            if col == 6:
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
    note_row = 2 + len(CAUSE_GUIDE) + 1
    guide.cell(note_row, 1, "How to label:")
    guide.cell(note_row, 1).font = Font(bold=True)
    guide.cell(note_row + 1, 1,
               "Read the task and the WebJudge reasoning on 'Classify failures', look at the final "
               "screenshot, then pick the single best cause from the dropdown. Choose Insufficient "
               "Budget only when the agent was doing the right thing and simply ran out of steps.")
    guide.merge_cells(start_row=note_row + 1, start_column=1, end_row=note_row + 1, end_column=3)
    guide.cell(note_row + 1, 1).alignment = WRAP_TOP
    guide.row_dimensions[note_row + 1].height = 46

    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    print(f"Wrote {OUT.relative_to(PROJECT_ROOT)}")
    print(f"  {len(failures)} failures to classify · {len(records)} tasks total")


if __name__ == "__main__":
    main()
