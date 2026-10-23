"""Adapt Browser Use histories to Online-Mind2Web v2 trajectories."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageFont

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
    *, som_overlay: bool = False,
) -> list[dict[str, Any]]:
    """Copy Browser Use screenshots and convert each history item into a v2 step."""
    trajectory_dir.mkdir(parents=True, exist_ok=True)
    for prior in trajectory_dir.glob("*.png"):
        prior.unlink()
    som_dir = trajectory_dir.parent / "trajectory_som"
    if som_overlay:
        som_dir.mkdir(parents=True, exist_ok=True)
        for prior in som_dir.glob("*.png"):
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
        elements = (dom_snapshots or {}).get(index, [])
        som_screenshot_name = None
        som_element_count = 0
        if screenshot_path and Path(screenshot_path).exists():
            screenshot_name = f"{index:04d}.png"
            shutil.copy2(screenshot_path, trajectory_dir / screenshot_name)
            if som_overlay:
                som_screenshot_name = screenshot_name
                som_element_count = _draw_som_overlay(
                    trajectory_dir / screenshot_name, som_dir / som_screenshot_name, elements
                )

        action = " ; ".join(_json(entry) for entry in actions) or "Browser Use -> NO ACTION"
        thought_parts = [output.get("thinking"), output.get("next_goal")]
        interacted = state.get("interacted_element")
        steps.append({
            "step": index,
            "screenshot": screenshot_name,
            "som_screenshot": som_screenshot_name,
            "som_element_count": som_element_count,
            "url": state.get("url", ""),
            "action": action,
            "action_status": "FAILED" if errors else "SUCCESS",
            "thought": "\n\n".join(part for part in thought_parts if part) or None,
            "grounding": _json(interacted) if interacted else None,
            "dom_elements": elements,
            "raw_action": _json(actions) if actions else None,
            "raw_value": None,
            "execution_result": _json(results) if results else None,
        })
    return steps


def _draw_som_overlay(source: Path, destination: Path, elements: list[dict[str, Any]]) -> int:
    """Draw selector-map IDs and bounds on a separate recorded screenshot."""
    image = Image.open(source).convert("RGBA")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    width, height = image.size
    colors = {"BUTTON": "#ff5252", "INPUT": "#00bfa5", "TEXTAREA": "#ff8c42", "SELECT": "#29b6f6", "A": "#43a047"}
    drawn = 0
    seen: set[tuple[int, int, int, int, int]] = set()
    for element in elements:
        bounds = element.get("bounds") or {}
        x1 = max(0, min(width, int(float(bounds.get("x", 0)))))
        y1 = max(0, min(height, int(float(bounds.get("y", 0)))))
        x2 = max(0, min(width, int(float(bounds.get("x", 0)) + float(bounds.get("width", 0)))))
        y2 = max(0, min(height, int(float(bounds.get("y", 0)) + float(bounds.get("height", 0)))))
        selector_index = int(element.get("selectorIndex", -1))
        key = (x1, y1, x2, y2, selector_index)
        if x2 - x1 < 2 or y2 - y1 < 2 or key in seen:
            continue
        seen.add(key)
        color = colors.get(str(element.get("tag", "")).upper(), "#ab47bc")
        draw.rectangle((x1, y1, x2, y2), outline=color, width=2)
        label = str(selector_index)
        text_box = draw.textbbox((0, 0), label, font=font)
        label_width = text_box[2] - text_box[0] + 6
        label_height = text_box[3] - text_box[1] + 4
        label_y = y1 if y1 + label_height <= height else max(0, height - label_height)
        draw.rectangle((x1, label_y, min(width, x1 + label_width), label_y + label_height), fill=color)
        draw.text((x1 + 3, label_y + 2), label, fill="white", font=font)
        drawn += 1
    image.convert("RGB").save(destination, format="PNG")
    image.close()
    return drawn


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
    condition: str = "browser_use_no_healing",
    healing_enabled: bool = False,
    recovery_metadata: Optional[dict[str, Any]] = None,
    som_overlay: bool = False,
) -> dict[str, Any]:
    """Write an isolated Browser Use result without overwriting SeeAct evidence."""
    task_dir.mkdir(parents=True, exist_ok=True)
    history_data = _history_data(history)
    steps = history_to_steps(history_data, task_dir / "trajectory", dom_snapshots, som_overlay=som_overlay)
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
        "condition": condition,
        "healing_enabled": healing_enabled,
        "model": model,
        "grounding_strategy": "browser_use_dom_vision",
        "run_config": run_config or {},
        "status": status,
        "agent_reported_success": agent_reported_success,
        "agent_final_answer": final_answer,
        "action_history": steps,
        "error": error,
        "som_overlay_enabled": som_overlay,
        "som_overlay_directory": "trajectory_som" if som_overlay else None,
    }
    if recovery_metadata is not None:
        result["recovery"] = recovery_metadata
    (task_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return result
