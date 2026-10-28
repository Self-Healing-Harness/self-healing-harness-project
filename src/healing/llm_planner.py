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
from src.healing.cause_recovery import recovery_instructions, recovery_max_steps

MIN_STEPS, MAX_STEPS = 15, 30

# Hybrid planner: the LLM picks one of the known-good fixed methods (each mapped to
# a cause) or writes a custom instruction only when none fit.
METHOD_TO_CAUSE = {
    "reload": "Environment",
    "checklist": "Reasoning",
    "retarget": "Grounding",
    "extend_budget": "Insufficient Budget",
    "human": "Task/Judge",
}
HYBRID_SYSTEM_PROMPT = (
    "You are a recovery planner for a web-browsing agent that just FAILED a task. From the evidence "
    "(task, step-by-step trajectory with actions/execution results, WebJudge reasoning, final "
    "screenshot), choose how to recover on ONE more attempt. Prefer one of these proven methods and "
    "only write a custom plan if none fit:\n"
    "- reload: the page hit a transient load problem OR a site block (CAPTCHA, 403/Access Denied, "
    "Cloudflare, login wall, outage). Reloads once and STOPS without bypassing a persistent block. "
    "Pick this for any environment/access block — never try to evade it.\n"
    "- checklist: controls were usable but the agent misread the task, omitted a required "
    "filter/constraint, looped, or hallucinated. Turns each requirement into an evidence-gated checklist.\n"
    "- retarget: the plan was fine but the agent clicked/typed the WRONG element or reused a stale "
    "index. Verifies page-state after each action and retargets by role/name/label/visible text.\n"
    "- extend_budget: the agent was on-track and making correct progress but ran out of steps. Reruns "
    "with a larger (30-step) budget.\n"
    "- human: the task is ambiguous/impossible/mis-specified or the judge is likely wrong. No retry.\n"
    "- custom: none of the above fits; you supply a specific instruction and budget.\n\n"
    "Return ONLY JSON: diagnosis (one sentence), method (reload|checklist|retarget|extend_budget|"
    "human|custom), custom_instruction (string, only if method=custom), custom_max_steps (integer "
    f"{MIN_STEPS}-{MAX_STEPS}, only if method=custom), should_retry (boolean; false for method=human "
    "or a hopeless block)."
)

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


def _clamp_steps(value: Any) -> int:
    try:
        steps = int(value or MIN_STEPS)
    except (TypeError, ValueError):
        steps = MIN_STEPS
    return max(MIN_STEPS, min(MAX_STEPS, steps))


def _ask_planner(task_dir: Path, system_prompt: str, model: str) -> tuple[dict[str, Any], str]:
    """Send the failure evidence + final screenshot to the model; return (parsed, raw)."""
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
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
    )
    raw_text = response.choices[0].message.content or ""
    return _extract_json(raw_text) or {}, raw_text


def plan_recovery(task_dir: Path, *, model: str = FAILURE_CLASSIFIER_MODEL) -> dict[str, Any]:
    """Free-form plan: the LLM writes a custom recovery instruction + budget."""
    parsed, raw_text = _ask_planner(task_dir, SYSTEM_PROMPT, model)
    instruction = str(parsed.get("recovery_instruction") or "").strip()
    should_retry = parsed.get("should_retry")
    should_retry = True if should_retry is None else bool(should_retry)
    return {
        "planner": "LLM recovery planner (free-form)",
        "planner_model": model,
        "mode": "free",
        "diagnosis": str(parsed.get("diagnosis") or "").strip(),
        "recovery_instruction": instruction,
        "max_steps": _clamp_steps(parsed.get("max_steps")),
        "should_retry": should_retry and bool(instruction),
        "raw_response": raw_text,
    }


def plan_recovery_hybrid(task_dir: Path, *, model: str = FAILURE_CLASSIFIER_MODEL) -> dict[str, Any]:
    """Hybrid plan: the LLM picks a known-good fixed method (or writes a custom one)."""
    parsed, raw_text = _ask_planner(task_dir, HYBRID_SYSTEM_PROMPT, model)
    method = str(parsed.get("method") or "").strip().lower()
    should_retry = parsed.get("should_retry")
    should_retry = True if should_retry is None else bool(should_retry)

    chosen_cause = METHOD_TO_CAUSE.get(method)
    if method == "human" or chosen_cause == "Task/Judge":
        instruction, max_steps, should_retry = "", MIN_STEPS, False
    elif method == "custom" or chosen_cause is None:
        method = "custom"
        instruction = str(parsed.get("custom_instruction") or "").strip()
        max_steps = _clamp_steps(parsed.get("custom_max_steps"))
        should_retry = should_retry and bool(instruction)
    else:
        # A proven method: use its fixed instruction and budget (never the model's wording).
        instruction = recovery_instructions(chosen_cause)
        max_steps = recovery_max_steps(chosen_cause) or MIN_STEPS

    return {
        "planner": "LLM recovery planner (hybrid)",
        "planner_model": model,
        "mode": "hybrid",
        "diagnosis": str(parsed.get("diagnosis") or "").strip(),
        "chosen_method": method,
        "chosen_cause": chosen_cause,
        "recovery_instruction": instruction,
        "max_steps": max_steps,
        "should_retry": should_retry,
        "raw_response": raw_text,
    }
