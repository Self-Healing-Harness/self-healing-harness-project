"""LLM-assisted failure classification for completed web-agent runs."""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openai

from src.harness.config import FAILURE_CLASSIFIER_MODEL, OPENAI_API_KEY, OPENAI_BASE_URL, RESULTS_DIR

FAILURE_TYPES = ("Environment", "Reasoning", "Grounding", "Task/Judge")


def _extract_json(text: str) -> dict[str, Any]:
    """Extract one JSON object, tolerating fenced model output."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("Classifier did not return a JSON object")
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise ValueError("Classifier response must be a JSON object")
    return value


def _last_screenshot(task_dir: Path, result: dict[str, Any]) -> Path | None:
    for step in reversed(result.get("action_history", [])):
        if isinstance(step, dict) and step.get("screenshot"):
            candidate = task_dir / "trajectory" / step["screenshot"]
            if candidate.is_file():
                return candidate
    return None


def _normalized_classification(raw: dict[str, Any], model: str) -> dict[str, Any]:
    label = str(raw.get("failure_type", "")).strip()
    label = next((item for item in FAILURE_TYPES if item.lower() == label.lower()), "")
    if not label:
        raise ValueError(f"Unknown failure type: {raw.get('failure_type')!r}")
    try:
        confidence = max(0.0, min(1.0, float(raw.get("confidence", 0))))
    except (TypeError, ValueError):
        confidence = 0.0
    evidence = raw.get("evidence", [])
    if not isinstance(evidence, list):
        evidence = [str(evidence)]
    return {
        "failure_type": label,
        "confidence": confidence,
        "summary": str(raw.get("summary", "")).strip(),
        "evidence": [str(item).strip() for item in evidence[:5] if str(item).strip()],
        "recommended_action": str(raw.get("recommended_action", "")).strip(),
        "classifier": "LLM failure taxonomy",
        "classifier_model": model,
        "classified_at": datetime.now(timezone.utc).isoformat(),
    }


def classify_failure(task_dir: Path, *, model: str = FAILURE_CLASSIFIER_MODEL) -> dict[str, Any]:
    """Classify one failed run and save ``classification.json`` beside its artifacts."""
    result = json.loads((task_dir / "result.json").read_text())
    evaluation = json.loads((task_dir / "evaluation.json").read_text())
    if evaluation.get("pass") is not False:
        raise ValueError("Only runs with a WebJudge FAIL outcome can be failure-classified")

    actions = []
    for step in result.get("action_history", []):
        if not isinstance(step, dict):
            continue
        actions.append({
            "step": step.get("step"),
            "url": step.get("url"),
            "action": step.get("action"),
            "status": step.get("action_status"),
            "thought": step.get("thought"),
            "grounding": step.get("grounding"),
        })
    evidence = {
        "task": result.get("task"),
        "website": result.get("website"),
        "agent": result.get("agent"),
        "agent_status": result.get("status"),
        "agent_error": result.get("error"),
        "actions": actions,
        "judge_reasoning": evaluation.get("reasoning"),
        "judge_key_points": evaluation.get("key_points"),
    }
    content: list[dict[str, Any]] = [{
        "type": "text",
        "text": "Classify this failed run from the evidence below.\n\n" + json.dumps(evidence, ensure_ascii=False, default=str),
    }]
    screenshot = _last_screenshot(task_dir, result)
    if screenshot:
        encoded = base64.b64encode(screenshot.read_bytes()).decode("ascii")
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{encoded}", "detail": "low"},
        })

    client_options: dict[str, Any] = {"api_key": OPENAI_API_KEY}
    if OPENAI_BASE_URL:
        client_options["base_url"] = OPENAI_BASE_URL
    client = openai.OpenAI(**client_options)
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        max_tokens=500,
        messages=[
            {
                "role": "system",
                "content": (
                    "You diagnose failed web-agent trajectories. Choose exactly one primary cause:\n"
                    "Environment: site outage, bot defense, CAPTCHA, login, network/browser/tool failure, or unavailable content.\n"
                    "Reasoning: the agent misunderstood the task, chose a bad plan, looped, stopped early, or made a wrong decision despite usable controls.\n"
                    "Grounding: the plan was reasonable but the agent selected, located, or interacted with the wrong UI element.\n"
                    "Task/Judge: task is ambiguous/impossible/stale, or evaluator evidence/ruling is likely incorrect.\n"
                    "Use the visible evidence, do not invent facts. Return only JSON with keys: failure_type, confidence (0-1), "
                    "summary, evidence (array of short strings), recommended_action."
                ),
            },
            {"role": "user", "content": content},
        ],
    )
    raw_text = response.choices[0].message.content or ""
    classification = _normalized_classification(_extract_json(raw_text), model)
    classification["task_id"] = result.get("task_id", task_dir.name)
    classification["raw_response"] = raw_text
    (task_dir / "classification.json").write_text(json.dumps(classification, indent=2, ensure_ascii=False) + "\n")
    rebuild_classification_index()
    return classification


def rebuild_classification_index() -> Path:
    """Rebuild the project-wide classification index from per-run artifacts."""
    records = []
    for path in RESULTS_DIR.rglob("classification.json"):
        try:
            item = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        item["artifact"] = str(path.relative_to(RESULTS_DIR))
        records.append(item)
    records.sort(key=lambda item: item.get("classified_at", ""), reverse=True)
    output = RESULTS_DIR.parent / "experiments" / "failure_classifications.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    return output
