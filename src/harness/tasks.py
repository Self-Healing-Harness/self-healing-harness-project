"""Task loader for Online-Mind2Web benchmark.

Online-Mind2Web provides 300 tasks across 136 websites. The task list is stored
as a JSON file that we maintain locally. Each task has:
- task_id: hex hash string
- task: natural language task description
- website: start URL
- difficulty: easy/medium/hard (by step count: easy=1-5, medium=6-10, hard=11+)
"""
from __future__ import annotations


import json
from pathlib import Path
from typing import Optional

from src.harness.config import MIND2WEB_DIR, PROJECT_ROOT

TASK_LIST_FILE = PROJECT_ROOT / "data" / "task_list.json"


def load_tasks(task_file: Optional[Path] = None) -> list[dict]:
    """Load all tasks from the task list file."""
    if task_file is None:
        task_file = TASK_LIST_FILE

    if not task_file.exists():
        labels_file = (
            MIND2WEB_DIR / "data" / "evaluation_results"
            / "online_mind2web_evaluation_results" / "human_label.json"
        )
        if labels_file.exists():
            return _load_from_human_labels(labels_file)

        raise FileNotFoundError(
            f"Task list not found at {task_file}. "
            "Either run 'bash scripts/setup.sh' first, or create data/task_list.json manually.\n"
            "See README for task list format."
        )

    with open(task_file) as f:
        return json.load(f)


def _load_from_human_labels(labels_file: Path) -> list[dict]:
    """Extract task info from Online-Mind2Web's human_label.json."""
    with open(labels_file) as f:
        labels = json.load(f)

    tasks = []
    if isinstance(labels, dict):
        for task_id, entry in labels.items():
            task = {
                "task_id": task_id,
                "task": entry.get("task", ""),
                "website": entry.get("website", entry.get("start_url", "")),
            }
            ref_len = entry.get("reference_length", 0)
            if ref_len <= 5:
                task["difficulty"] = "easy"
            elif ref_len <= 10:
                task["difficulty"] = "medium"
            else:
                task["difficulty"] = "hard"
            tasks.append(task)
    elif isinstance(labels, list):
        for entry in labels:
            task = {
                "task_id": entry.get("task_id", ""),
                "task": entry.get("task", ""),
                "website": entry.get("website", entry.get("start_url", "")),
            }
            tasks.append(task)

    return tasks


def get_task(task_id: str, task_file: Optional[Path] = None) -> dict:
    """Get a single task by ID."""
    tasks = load_tasks(task_file)
    for task in tasks:
        if task.get("task_id") == task_id:
            return task
    ids = [t["task_id"] for t in tasks[:10]]
    raise ValueError(f"Task {task_id} not found. First 10 IDs: {ids}...")


def list_task_ids(task_file: Optional[Path] = None) -> list[str]:
    """List all available task IDs."""
    tasks = load_tasks(task_file)
    return [t["task_id"] for t in tasks]
