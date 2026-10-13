"""Adapt SeeAct actions and screenshots to Online-Mind2Web v2 trajectories."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional

SCHEMA_VERSION = "online-mind2web-v2"
AGENT_NAME = "seeact"
SEEACT_VERSION = "0.2.9.0"
SEEACT_COMMIT = "2434627b196b33d1b0668a418188dd2f348883bb"


def format_action(prediction: Optional[dict[str, Any]], executed: str, error: bool = False) -> str:
    """Return an Online-Mind2Web-readable action while retaining SeeAct's wording."""
    if prediction is None:
        return "SeeAct -> TERMINATE -> No prediction returned"
    action = str(prediction.get("action") or "NONE").upper()
    value = prediction.get("value")
    text = executed or action
    if value and str(value).lower() != "none" and str(value) not in text:
        text = f"{text}: {value}"
    if error and "FAILED" not in text.upper():
        text = f"{text} | FAILED"
    return text


def copy_screenshot(source: Path, trajectory_dir: Path, step: int) -> str:
    """Copy a SeeAct/browser screenshot into deterministic v2 naming."""
    trajectory_dir.mkdir(parents=True, exist_ok=True)
    name = f"{step:04d}.png"
    shutil.copy2(source, trajectory_dir / name)
    return name


def build_step(
    step: int,
    screenshot: str,
    url: str,
    action: str,
    status: Optional[str],
    prediction: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build one self-contained Online-Mind2Web v2 action-history item."""
    prediction = prediction or {}
    return {
        "step": step,
        "screenshot": screenshot,
        "url": url,
        "action": action,
        "action_status": status,
        "thought": prediction.get("action_generation"),
        "grounding": prediction.get("action_grounding"),
        "raw_action": prediction.get("action"),
        "raw_value": prediction.get("value"),
    }


def save_result(
    task_dir: Path,
    task_id: str,
    task: str,
    website: str,
    steps: list[dict[str, Any]],
    *,
    status: str,
    model: str,
    grounding_strategy: str,
    error: Optional[str] = None,
    model_calls: Optional[list[dict[str, Any]]] = None,
    run_config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Write a tagged, immutable no-healing SeeAct result for WebJudge."""
    task_dir.mkdir(parents=True, exist_ok=True)
    result = {
        "schema_version": SCHEMA_VERSION,
        "task": task,
        "task_id": task_id,
        "website": website,
        "agent": AGENT_NAME,
        "agent_version": SEEACT_VERSION,
        "agent_source_commit": SEEACT_COMMIT,
        "condition": "baseline_no_healing",
        "healing_enabled": False,
        "model": model,
        "grounding_strategy": grounding_strategy,
        "run_config": run_config or {},
        "status": status,
        "action_history": steps,
        "model_calls": model_calls or [],
        "reference_length": len(steps),
        "agent_final_answer": _final_answer(steps),
        "error": error,
    }
    temporary = task_dir / "result.json.tmp"
    temporary.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    temporary.replace(task_dir / "result.json")
    return result


def _final_answer(steps: list[dict[str, Any]]) -> Optional[str]:
    for step in reversed(steps):
        if str(step.get("raw_action", "")).upper() == "SAY":
            return step.get("raw_value")
    return None
