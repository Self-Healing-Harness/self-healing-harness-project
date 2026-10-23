#!/usr/bin/env python3
"""Apply the same Reasoning-v2 checklist retrospectively to baseline, v1, and v2."""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import openai

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.harness.config import JUDGE_MODEL, MODEL_TEMPERATURE, OPENAI_API_KEY, OPENAI_BASE_URL

PROJECT_ROOT = Path(__file__).parent.parent
RUNS = {
    "original": "browser_use",
    "v1": "recovery_pilot",
    "v1_30": "recovery_reasoning_30_steps",
    "v2": "recovery_reasoning_v2",
}


def _json_response(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("Auditor did not return a JSON object")
    return json.loads(match.group(0))


def _data_url(path: Path) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def audit_run(task: dict, run_key: str, group: str, *, overwrite: bool = False) -> dict:
    task_id = task["task_id"]
    run_dir = PROJECT_ROOT / "results" / group / task_id
    output_path = run_dir / "checklist_audit.json"
    if output_path.exists() and not overwrite:
        return json.loads(output_path.read_text())

    result = json.loads((run_dir / "result.json").read_text())
    history = result.get("action_history", [])
    screenshots = []
    action_lines = []
    for index, step in enumerate(history):
        if not isinstance(step, dict):
            continue
        number = int(step.get("step", index))
        name = step.get("screenshot")
        path = run_dir / "trajectory" / str(name) if name else None
        if path and path.is_file():
            screenshots.append((number, path))
        action = str(step.get("action", "")).strip().replace("\n", " ")
        if action:
            action_lines.append(f"Step {number}: {action[:500]}")

    requirements_text = "\n".join(f"{item['id']}: {item['text']}" for item in task["requirements"])
    content: list[dict] = [{
        "type": "text",
        "text": (
            f"Task: {task['task']}\nRun: {run_key}\n\n"
            f"Checklist:\n{requirements_text}\n\n"
            f"Action history (supporting context only; visible screenshot evidence is required):\n"
            f"{chr(10).join(action_lines)}\n\n"
            "Audit every checklist item against the attached RAW screenshots. A requirement is COMPLETE only "
            "when a screenshot visibly proves it. Agent claims and actions alone are not proof. For comparative "
            "or final-state requirements, require the visible comparison/final state. Cite one attached step. "
            "Return JSON only with this shape: "
            '{"items":[{"id":"R1","complete":true,"step":3,"evidence":"what is visibly shown"}],'
            '"summary":"brief overall assessment"}. Include every checklist ID exactly once. Use step:null when incomplete.'
        ),
    }]
    for number, path in screenshots:
        content.extend([
            {"type": "text", "text": f"RAW SCREENSHOT — STEP {number}"},
            {"type": "image_url", "image_url": {"url": _data_url(path), "detail": "low"}},
        ])

    options = {"api_key": OPENAI_API_KEY}
    if OPENAI_BASE_URL:
        options["base_url"] = OPENAI_BASE_URL
    client = openai.OpenAI(**options)
    response = client.chat.completions.create(
        model=JUDGE_MODEL,
        temperature=MODEL_TEMPERATURE,
        max_tokens=1800,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a strict screenshot-evidence auditor. Evaluate only whether each supplied requirement "
                    "is visibly evidenced in the trajectory. Do not infer hidden state or award partial completion."
                ),
            },
            {"role": "user", "content": content},
        ],
    )
    raw = response.choices[0].message.content.strip()
    parsed = _json_response(raw)
    expected = {item["id"]: item["text"] for item in task["requirements"]}
    seen = set()
    items = []
    available_steps = {number for number, _ in screenshots}
    for item in parsed.get("items", []):
        item_id = str(item.get("id", "")).upper()
        if item_id not in expected or item_id in seen:
            continue
        seen.add(item_id)
        step = item.get("step")
        complete = item.get("complete") is True and isinstance(step, int) and step in available_steps
        items.append({
            "id": item_id,
            "text": expected[item_id],
            "complete": complete,
            "step": step if complete else None,
            "evidence": str(item.get("evidence", "")).strip(),
        })
    for item_id, text in expected.items():
        if item_id not in seen:
            items.append({"id": item_id, "text": text, "complete": False, "step": None, "evidence": "Auditor omitted this item."})
    items.sort(key=lambda item: int(item["id"][1:]))
    audit = {
        "schema_version": "reasoning-checklist-retrospective-v1",
        "task_id": task_id,
        "run": run_key,
        "artifact": f"results/{group}/{task_id}",
        "auditor": "vision-model screenshot evidence audit",
        "model": JUDGE_MODEL,
        "requirements_complete": sum(item["complete"] for item in items),
        "requirements_total": len(items),
        "completion_rate": sum(item["complete"] for item in items) / len(items) if items else 0,
        "items": items,
        "summary": str(parsed.get("summary", "")).strip(),
    }
    output_path.write_text(json.dumps(audit, indent=2) + "\n")
    return audit


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    config = json.loads((PROJECT_ROOT / "data/reasoning_recovery_v2.json").read_text())
    task_descriptions = {
        item["task_id"]: item["task"]
        for item in json.loads((PROJECT_ROOT / "data/evaluation_set.json").read_text())
    }
    tasks = [{**item, "task": task_descriptions[item["task_id"]]} for item in config["tasks"]]
    jobs = [(task, run_key, group) for task in tasks for run_key, group in RUNS.items()]
    audits = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 5))) as executor:
        futures = {
            executor.submit(audit_run, task, run_key, group, overwrite=args.overwrite): (task["task_id"], run_key)
            for task, run_key, group in jobs
        }
        for future in as_completed(futures):
            task_id, run_key = futures[future]
            audit = future.result()
            audits.append(audit)
            print(f"[{task_id} · {run_key}] {audit['requirements_complete']}/{audit['requirements_total']}", flush=True)

    order = {key: index for index, key in enumerate(RUNS)}
    audits.sort(key=lambda item: (item["task_id"], order[item["run"]]))
    versions = {}
    for run_key in RUNS:
        subset = [item for item in audits if item["run"] == run_key]
        complete = sum(item["requirements_complete"] for item in subset)
        total = sum(item["requirements_total"] for item in subset)
        versions[run_key] = {
            "label": {
                "original": "Original baseline",
                "v1": "Recovery Method 1 · prompt-only · 15 steps",
                "v1_30": "Recovery Method 1 · prompt-only · 30 steps",
                "v2": "Recovery Method 2 · mechanical gate · 15 steps",
            }[run_key],
            "tasks_audited": len(subset),
            "requirements_complete": complete,
            "requirements_total": total,
            "completion_rate": complete / total if total else 0,
        }
    summary = {
        "schema_version": "reasoning-checklist-retrospective-v1",
        "method": "Same fixed 29-item checklist applied by a strict vision-model audit of raw screenshots.",
        "versions": versions,
        "audits": audits,
    }
    output = PROJECT_ROOT / "experiments/reasoning_checklist_retrospective.json"
    output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(versions, indent=2))


if __name__ == "__main__":
    main()
