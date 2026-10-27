"""LLM-assisted failure classification for completed web-agent runs."""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import openai

from src.harness.config import (
    CLASSIFICATION_ENGINE,
    FAILURE_CLASSIFIER_MODEL,
    JEV_MODEL,
    MODEL_TEMPERATURE,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENROUTER_API_KEY,
    PI_CLASSIFIER_MODEL,
    PI_CLASSIFIER_PROVIDER,
    PROJECT_ROOT,
    RESULTS_DIR,
)

FAILURE_TYPES = ("Environment", "Reasoning", "Grounding", "Insufficient Budget", "Task/Judge")
CLASSIFICATION_ENGINES = ("pi", "jev", "pi_jev", "llm")
JEV_CRITERIA = {
    "Environment": "Site outage, bot defense, CAPTCHA, login, network, browser, tool, access, or unavailable-content failure.",
    "Reasoning": "The agent misunderstood the task, chose a bad plan, looped, or omitted a requirement despite usable controls and spare steps.",
    "Grounding": "The plan was reasonable but the agent selected, located, or interacted with the wrong UI element or could not execute the intended interaction.",
    "Insufficient Budget": "The agent was on the right track and making correct, relevant progress but ran out of its action-step budget (reached the step ceiling) before completing and verifying the task; it would plausibly have succeeded with more steps.",
    "Task/Judge": "The task is ambiguous, impossible, or stale, or the evaluator evidence and ruling are likely incorrect.",
}
RECOMMENDED_ACTIONS = {
    "Environment": "Retry in a fresh browser session; stop and flag persistent access, browser, or infrastructure failures.",
    "Reasoning": "Turn every requirement into a checklist, revise the plan, and verify all items before stopping.",
    "Grounding": "Observe after each action, retarget the interactive element, and stop repeating an unchanged locator.",
    "Insufficient Budget": "Rerun with the action budget raised to 30 steps, prioritizing unmet constraints and reserving steps to verify the final result.",
    "Task/Judge": "Review the task and WebJudge evidence manually; clarify or correct the benchmark item before rerunning.",
}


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


def _failure_evidence(task_dir: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    result = json.loads((task_dir / "result.json").read_text())
    evaluation = json.loads((task_dir / "evaluation.json").read_text())
    if evaluation.get("pass") is not False:
        raise ValueError("Only runs with a WebJudge FAIL outcome can be failure-classified")
    actions = []
    for step in result.get("action_history", []):
        if not isinstance(step, dict):
            continue
        # execution_result carries the raw browser outcome text (HTTP errors,
        # "Access Denied", CAPTCHA / "Press & Hold" notices) that the thought
        # alone often omits; surface a truncated copy so environment blocks are
        # visible to the classifier.
        exec_result = step.get("execution_result")
        exec_text = ""
        if exec_result is not None:
            exec_text = exec_result if isinstance(exec_result, str) else json.dumps(exec_result, ensure_ascii=False, default=str)
            exec_text = exec_text[:400]
        actions.append({
            "step": step.get("step"),
            "url": step.get("url"),
            "action": step.get("action"),
            "status": step.get("action_status"),
            "thought": step.get("thought"),
            "grounding": step.get("grounding"),
            "execution_result": exec_text,
        })
    run_config = result.get("run_config") or {}
    max_steps = run_config.get("max_steps")
    num_steps = len(actions)
    evidence = {
        "task": result.get("task"),
        "website": result.get("website"),
        "agent": result.get("agent"),
        "agent_model": result.get("model"),
        "agent_status": result.get("status"),
        "agent_error": result.get("error"),
        "num_steps": num_steps,
        "max_steps": max_steps,
        "budget_exhausted": bool(max_steps) and num_steps >= int(max_steps),
        "actions": actions,
        "judge_model": evaluation.get("judge_model"),
        "judge_reasoning": evaluation.get("reasoning"),
        "judge_key_points": evaluation.get("key_points"),
    }
    return result, evaluation, evidence


def _save_classification(task_dir: Path, result: dict[str, Any], classification: dict[str, Any]) -> dict[str, Any]:
    classification["task_id"] = result.get("task_id", task_dir.name)
    (task_dir / "classification.json").write_text(json.dumps(classification, indent=2, ensure_ascii=False) + "\n")
    rebuild_classification_index()
    return classification


def classify_failure_llm(task_dir: Path, *, model: str = FAILURE_CLASSIFIER_MODEL) -> dict[str, Any]:
    """Classify one failed run with a direct chat-model call."""
    result, _evaluation, evidence = _failure_evidence(task_dir)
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
        temperature=MODEL_TEMPERATURE,
        max_tokens=500,
        messages=[
            {
                "role": "system",
                "content": (
                    "You diagnose failed web-agent trajectories. Choose exactly one primary cause:\n"
                    "Environment: site outage, bot defense, CAPTCHA, login, network/browser/tool failure, or unavailable content.\n"
                    "Reasoning: the agent misunderstood the task, chose a bad plan, looped, or omitted a requirement despite usable controls AND spare steps.\n"
                    "Grounding: the plan was reasonable but the agent selected, located, or interacted with the wrong UI element.\n"
                    "Insufficient Budget: the agent was on the right track and making correct, relevant progress but hit its action-step ceiling before finishing and verifying; it would plausibly have succeeded with more steps.\n"
                    "Task/Judge: task is ambiguous/impossible/stale, or evaluator evidence/ruling is likely incorrect.\n"
                    "PRIORITY RULE 1 (Environment first): if the trajectory text, execution_result, or judge notes show the agent was blocked by a CAPTCHA, 'Press & Hold' / 'Press and Hold' challenge, 403 / Access Denied / Forbidden, Cloudflare or bot-detection page, login/paywall, regional restriction, or site outage on a site needed for the task, classify Environment EVEN IF the agent also behaved suboptimally or the judge says it 'should have used the site's tools' - the block is the root cause.\n"
                    "PRIORITY RULE 2 (budget is residual): most failed runs reach max_steps regardless of cause, so budget_exhausted=true by itself does NOT mean Insufficient Budget. After ruling out Environment, decide between Grounding (wrong element / failed interaction), Reasoning (wrong plan / loop / omission despite usable controls), and Task/Judge (broken task). Choose Insufficient Budget ONLY as a last resort: when none of those explain it, budget_exhausted is true, AND the trajectory shows steady correct on-task progress merely cut off by the step limit. If budget_exhausted is false, never choose Insufficient Budget.\n"
                    "Use the visible evidence, do not invent facts. Return only JSON with keys: failure_type, confidence (0-1), "
                    "summary, evidence (array of short strings), recommended_action."
                ),
            },
            {"role": "user", "content": content},
        ],
    )
    raw_text = response.choices[0].message.content or ""
    classification = _normalized_classification(_extract_json(raw_text), model)
    classification.update({
        "classifier": "Direct LLM failure taxonomy",
        "classification_engine": "llm",
        "raw_response": raw_text,
    })
    return _save_classification(task_dir, result, classification)


def _jev_answer(evidence: dict[str, Any], *, model: str = JEV_MODEL) -> dict[str, Any]:
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OpenRouter API key is required for JEV classification")
    payload = {
        "model": model,
        "state": evidence,
        "questions": {
            "failure_type": {
                "type": "choice",
                "instructions": "Select the single primary cause of this failed web-agent run from its task, trajectory, error, and WebJudge evidence.",
                "criteria": JEV_CRITERIA,
            },
        },
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/systemone",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "self-healing-harness/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"JEV returned HTTP {error.code}: {detail[:1000]}") from error
    answer = body.get("answers", {}).get("failure_type", {})
    label = str(answer.get("choice", ""))
    if label not in FAILURE_TYPES:
        raise ValueError(f"JEV returned an unknown failure type: {label!r}")
    return {
        "failure_type": label,
        "confidence": max(0.0, min(1.0, float(answer.get("confidence", 0)))),
        "probabilities": answer.get("probabilities", {}),
        "usage": body.get("usage"),
        "raw_response": body,
    }


def _evidence_lines(evidence: dict[str, Any]) -> list[str]:
    lines = []
    if evidence.get("agent_error"):
        lines.append(f"Agent error: {str(evidence['agent_error'])[:350]}")
    failed = [action for action in evidence.get("actions", []) if action.get("status") == "FAILED"]
    for action in (failed or evidence.get("actions", []))[-2:]:
        lines.append(f"Step {action.get('step')}: {str(action.get('action'))[:350]}")
    if evidence.get("judge_reasoning"):
        lines.append(f"WebJudge: {str(evidence['judge_reasoning'])[:500]}")
    return lines[:5]


def classify_failure_jev(task_dir: Path, *, model: str = JEV_MODEL) -> dict[str, Any]:
    """Classify with TypeSafe JEV's typed System One endpoint through OpenRouter."""
    result, _evaluation, evidence = _failure_evidence(task_dir)
    jev = _jev_answer(evidence, model=model)
    label = jev["failure_type"]
    classification = {
        "failure_type": label,
        "confidence": jev["confidence"],
        "summary": f"JEV selected {label} as the primary cause after evaluating the saved trajectory and WebJudge evidence.",
        "evidence": _evidence_lines(evidence),
        "recommended_action": RECOMMENDED_ACTIONS[label],
        "classifier": "TypeSafe JEV",
        "classifier_model": model,
        "classification_engine": "jev",
        "classified_at": datetime.now(timezone.utc).isoformat(),
        "probabilities": jev["probabilities"],
        "usage": jev["usage"],
        "raw_response": jev["raw_response"],
    }
    return _save_classification(task_dir, result, classification)


def classify_failure_pi(
    task_dir: Path, *, coding_model: str = PI_CLASSIFIER_MODEL, provider: str = PI_CLASSIFIER_PROVIDER,
) -> dict[str, Any]:
    """Classify in a persistent Pi Codex session without calling JEV or the project LLM API."""
    result, _evaluation, evidence = _failure_evidence(task_dir)
    session_id = str(uuid4())
    session_dir = task_dir / "coding_agent_sessions"
    session_dir.mkdir(parents=True, exist_ok=True)
    prompt = (
        "Independently classify this failed web-agent run. Return ONLY one JSON object with keys "
        "failure_type, confidence (0-1), summary, evidence (array of up to 5 concise strings), and recommended_action. "
        f"Allowed labels and definitions: {json.dumps(JEV_CRITERIA, ensure_ascii=False)}\n\n"
        f"Run evidence: {json.dumps(evidence, ensure_ascii=False, default=str)}"
    )
    pi_executable = os.environ.get("PI_EXECUTABLE", "pi")
    completed = subprocess.run(
        [
            pi_executable, "--print", "--provider", provider, "--model", coding_model,
            "--thinking", "medium", "--no-tools", "--no-extensions", "--no-mcp", "--no-skills",
            "--no-prompt-templates", "--no-themes", "--no-context-files", "--approve",
            "--session-dir", str(session_dir), "--session-id", session_id,
            "--name", f"failure-classification-{task_dir.name}", prompt,
        ],
        cwd=PROJECT_ROOT, env=os.environ.copy(), capture_output=True, text=True, timeout=300,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"Pi Codex classification failed: {(completed.stderr or completed.stdout).strip()[:1500]}")
    raw_text = completed.stdout.strip()
    classification = _normalized_classification(_extract_json(raw_text), coding_model)
    classification.update({
        "classifier": "Pi coding-agent session",
        "classification_engine": "pi",
        "coding_agent": "Pi",
        "coding_agent_provider": provider,
        "coding_agent_model": coding_model,
        "coding_agent_session_id": session_id,
        "coding_agent_session_dir": str(session_dir.resolve().relative_to(PROJECT_ROOT.resolve())),
        "raw_response": raw_text,
    })
    return _save_classification(task_dir, result, classification)


def classify_failure_pi_jev(
    task_dir: Path, *, coding_model: str = FAILURE_CLASSIFIER_MODEL, jev_model: str = JEV_MODEL,
) -> dict[str, Any]:
    """Instantiate a persistent Pi coding-agent session to review JEV's typed classification."""
    result, _evaluation, evidence = _failure_evidence(task_dir)
    jev = _jev_answer(evidence, model=jev_model)
    session_id = str(uuid4())
    session_dir = task_dir / "coding_agent_sessions"
    session_dir.mkdir(parents=True, exist_ok=True)
    prompt = (
        "Review this failed web-agent run as a failure-analysis coding agent. "
        "TypeSafe JEV has supplied a typed primary-cause prediction. Validate it against the complete evidence, "
        "changing it only when the evidence clearly supports another taxonomy label. Return ONLY one JSON object "
        "with keys failure_type, confidence (0-1), summary, evidence (array of up to 5 concise strings), and recommended_action. "
        f"Allowed labels and definitions: {json.dumps(JEV_CRITERIA, ensure_ascii=False)}\n\n"
        f"JEV prediction: {json.dumps(jev, ensure_ascii=False, default=str)}\n\n"
        f"Run evidence: {json.dumps(evidence, ensure_ascii=False, default=str)}"
    )
    pi_executable = os.environ.get("PI_EXECUTABLE", "pi")
    environment = os.environ.copy()
    environment["OPENROUTER_API_KEY"] = OPENROUTER_API_KEY
    completed = subprocess.run(
        [
            pi_executable, "--print", "--provider", "openrouter", "--model", coding_model,
            "--no-tools", "--no-extensions", "--no-mcp", "--no-skills", "--no-prompt-templates",
            "--no-themes", "--no-context-files", "--approve", "--session-dir", str(session_dir),
            "--session-id", session_id, "--name", f"failure-classification-{task_dir.name}", prompt,
        ],
        cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=300,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"Pi coding-agent classification failed: {(completed.stderr or completed.stdout).strip()[:1500]}")
    raw_text = completed.stdout.strip()
    classification = _normalized_classification(_extract_json(raw_text), coding_model)
    classification.update({
        "classifier": "Pi coding-agent session + TypeSafe JEV",
        "classification_engine": "pi_jev",
        "jev_model": jev_model,
        "jev_failure_type": jev["failure_type"],
        "jev_confidence": jev["confidence"],
        "jev_probabilities": jev["probabilities"],
        "jev_usage": jev["usage"],
        "coding_agent": "Pi",
        "coding_agent_model": coding_model,
        "coding_agent_session_id": session_id,
        "coding_agent_session_dir": str(session_dir.resolve().relative_to(PROJECT_ROOT.resolve())),
        "raw_response": raw_text,
    })
    return _save_classification(task_dir, result, classification)


def classify_failure(
    task_dir: Path, *, model: str = FAILURE_CLASSIFIER_MODEL, engine: str = CLASSIFICATION_ENGINE,
) -> dict[str, Any]:
    """Classify through JEV, a Pi+JEV coding-agent session, or the legacy direct LLM."""
    if engine == "pi":
        return classify_failure_pi(task_dir, coding_model=model)
    if engine == "jev":
        return classify_failure_jev(task_dir)
    if engine == "pi_jev":
        return classify_failure_pi_jev(task_dir, coding_model=model)
    if engine == "llm":
        return classify_failure_llm(task_dir, model=model)
    raise ValueError(f"Unknown classification engine: {engine}")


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
