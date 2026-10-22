"""Adapt Browser Use histories to Online-Mind2Web v2 trajectories."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional

SCHEMA_VERSION = "online-mind2web-v2"
AGENT_NAME = "browser_use"
BROWSER_USE_VERSION = "0.13.11"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _history_data(history: Any) -> dict[str, Any]:
    if history is None:
        return {"history": []}
    if isinstance(history, dict):
        return history
    return history.model_dump()


def history_to_steps(
    history: Any, trajectory_dir: Path, dom_snapshots: Optional[dict[int, list[dict[str, Any]]]] = None,
) -> list[dict[str, Any]]:
    """Copy Browser Use screenshots and convert each history item into a v2 step."""
    trajectory_dir.mkdir(parents=True, exist_ok=True)
    for prior in trajectory_dir.glob("*.png"):
        prior.unlink()

    steps = []
    for index, item in enumerate(_history_data(history).get("history", [])):
        state = item.get("state") or {}
        output = item.get("model_output") or {}
        results = item.get("result") or []
        actions = output.get("action") or []
        errors = [result.get("error") for result in results if result.get("error")]
        screenshot_name = None
        screenshot_path = state.get("screenshot_path")
        if screenshot_path and Path(screenshot_path).exists():
            screenshot_name = f"{index:04d}.png"
            shutil.copy2(screenshot_path, trajectory_dir / screenshot_name)

        action = " ; ".join(_json(entry) for entry in actions) or "Browser Use -> NO ACTION"
        thought_parts = [output.get("thinking"), output.get("next_goal")]
        interacted = state.get("interacted_element")
        steps.append({
            "step": index,
            "screenshot": screenshot_name,
            "url": state.get("url", ""),
            "action": action,
            "action_status": "FAILED" if errors else "SUCCESS",
            "thought": "\n\n".join(part for part in thought_parts if part) or None,
            "grounding": _json(interacted) if interacted else None,
            "dom_elements": (dom_snapshots or {}).get(index, []),
            "raw_action": _json(actions) if actions else None,
            "raw_value": None,
            "execution_result": _json(results) if results else None,
        })
    return steps


def save_browser_use_result(
    task_dir: Path,
    task_id: str,
    task_description: str,
    website: str,
    history: Any,
    *,
    status: str,
    model: str,
    error: Optional[str] = None,
    reference_length: Optional[int] = None,
    run_config: Optional[dict[str, Any]] = None,
    dom_snapshots: Optional[dict[int, list[dict[str, Any]]]] = None,
) -> dict[str, Any]:
    """Write an isolated Browser Use result without overwriting SeeAct evidence."""
    task_dir.mkdir(parents=True, exist_ok=True)
    history_data = _history_data(history)
    steps = history_to_steps(history_data, task_dir / "trajectory", dom_snapshots)
    raw_path = task_dir / "browser_use_history.json"
    raw_path.write_text(json.dumps(history_data, indent=2, ensure_ascii=False, default=str) + "\n")
    if dom_snapshots:
        (task_dir / "dom_snapshots.json").write_text(json.dumps(dom_snapshots, indent=2, ensure_ascii=False, default=str) + "\n")

    final_answer = None
    agent_reported_success = None
    if history_data.get("history"):
        final_results = history_data["history"][-1].get("result") or []
        if final_results:
            final_answer = final_results[-1].get("extracted_content")
            agent_reported_success = final_results[-1].get("success")

    result = {
        "schema_version": SCHEMA_VERSION,
        "task": task_description,
        "task_id": task_id,
        "website": website,
        "reference_length": reference_length,
        "agent": AGENT_NAME,
        "agent_version": BROWSER_USE_VERSION,
        "condition": "browser_use_no_healing",
        "healing_enabled": False,
        "model": model,
        "grounding_strategy": "browser_use_dom_vision",
        "run_config": run_config or {},
        "status": status,
        "agent_reported_success": agent_reported_success,
        "agent_final_answer": final_answer,
        "action_history": steps,
        "error": error,
    }
    (task_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return result
