"""LLM recovery planner: let a model decide how to recover a failed run.

Instead of classifying the failure into one of five fixed buckets and applying a
pre-written recovery prompt, the planner reads the failed trajectory (task,
actions, execution results, WebJudge reasoning, final screenshot) and writes a
single targeted recovery instruction for the agent's next attempt, plus a bounded
step budget. Diagnosis and prescription happen in one free-form call, so no human
label and no fixed cause->method mapping are involved.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import openai

from src.harness.config import (
    FAILURE_CLASSIFIER_MODEL, MODEL_TEMPERATURE, OPENAI_API_KEY, OPENAI_BASE_URL,
)
from src.harness.failure_classifier import _failure_evidence, _last_screenshot, _extract_json

MIN_STEPS, MAX_STEPS = 15, 30

SYSTEM_PROMPT = (
    "You are a recovery planner for a web-browsing agent. The agent just FAILED a task. "
    "From the evidence (task, the step-by-step trajectory with actions/execution results, the "
    "WebJudge reasoning, and the final screenshot), decide the single best way to recover on ONE "
    "more attempt, and write the exact instruction to give the agent for that attempt.\n\n"
    "Think about what actually went wrong THIS run and tailor the fix to it — e.g. a missed "
    "requirement, a wrong/looping plan, clicking or typing the wrong element, a stale element "
    "index, not verifying the page changed, running out of steps while on-track, or a site block "
    "(CAPTCHA / 403 / login / outage). If the failure is a hard environment block you cannot get "
    "past, or the task looks impossible or mis-specified, say so and set should_retry false.\n\n"
    "Return ONLY JSON with keys: diagnosis (one sentence on the root cause), recovery_instruction "
    "(concrete, actionable directions prepended to the agent's next attempt; reference the specific "
    "mistake and how to avoid it; require visible evidence before finishing), max_steps (integer "
    f"{MIN_STEPS}-{MAX_STEPS}; use a larger budget only if the agent was on-track but ran out of "
    "steps), and should_retry (boolean; false only when another attempt is futile)."
)


def plan_recovery(task_dir: Path, *, model: str = FAILURE_CLASSIFIER_MODEL) -> dict[str, Any]:
    """Return an LLM-authored recovery plan for a failed run."""
    result, _evaluation, evidence = _failure_evidence(task_dir)
    content: list[dict[str, Any]] = [{
        "type": "text",
        "text": "Plan the recovery for this failed run.\n\n" + json.dumps(evidence, ensure_ascii=False, default=str),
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
        temperature=MODEL_TEMPERATURE,
        max_tokens=700,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
    )
    raw_text = response.choices[0].message.content or ""
    parsed = _extract_json(raw_text) or {}

    instruction = str(parsed.get("recovery_instruction") or "").strip()
    try:
        max_steps = int(parsed.get("max_steps") or MIN_STEPS)
    except (TypeError, ValueError):
        max_steps = MIN_STEPS
    max_steps = max(MIN_STEPS, min(MAX_STEPS, max_steps))
    should_retry = parsed.get("should_retry")
    should_retry = True if should_retry is None else bool(should_retry)

    return {
        "planner": "LLM recovery planner",
        "planner_model": model,
        "diagnosis": str(parsed.get("diagnosis") or "").strip(),
        "recovery_instruction": instruction,
        "max_steps": max_steps,
        "should_retry": should_retry and bool(instruction),
        "raw_response": raw_text,
    }
