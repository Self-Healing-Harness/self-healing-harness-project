#!/usr/bin/env python3
"""Serve a live, local progress dashboard for the project.

Usage:
    python3 scripts/project_dashboard.py
    python3 scripts/project_dashboard.py --open --port 8080
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import urllib.request
import webbrowser
from uuid import uuid4
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread, Timer
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = PROJECT_ROOT / "dashboard"
README = PROJECT_ROOT / "README.md"
VERIFICATION_FILE = PROJECT_ROOT / "verification" / "phase_checks.json"
HUMAN_REVIEWS_FILE = PROJECT_ROOT / "verification" / "human_reviews.json"
RUN_LOCK = Lock()
RUN_STATE = {
    "status": "idle", "taskId": None, "taskIds": [], "startedAt": None, "finishedAt": None,
    "returnCode": None, "output": [], "completedTasks": 0, "totalTasks": 0,
}
BATCHES_DIR = PROJECT_ROOT / "results" / "batches"

OPENROUTER_MODEL_CHOICES = [
    {"id": "openai/gpt-4o-mini", "label": "GPT-4o mini"},
    {"id": "openai/gpt-4.1-mini", "label": "GPT-4.1 mini"},
    {"id": "google/gemini-2.5-flash", "label": "Gemini 2.5 Flash"},
    {"id": "anthropic/claude-sonnet-4.5", "label": "Claude Sonnet 4.5"},
    {"id": "openai/gpt-4.1", "label": "GPT-4.1"},
]
OPENAI_MODEL_CHOICES = [
    {"id": "gpt-4o-mini", "label": "GPT-4o mini"},
    {"id": "gpt-4.1-mini", "label": "GPT-4.1 mini"},
    {"id": "gpt-4.1", "label": "GPT-4.1"},
]
# Estimated input/output token ranges per task. Screenshot tokens are included
# in input. Prices themselves come from OpenRouter rather than these constants.
TOKEN_ESTIMATES = {
    "agent": {
        "easy": {"input": (10000, 45000), "output": (1000, 4000)},
        "medium": {"input": (20000, 75000), "output": (2000, 7000)},
        "hard": {"input": (30000, 120000), "output": (3000, 10000)},
    },
    "judge": {
        "easy": {"input": (12000, 50000), "output": (1000, 5000)},
        "medium": {"input": (18000, 80000), "output": (1500, 8000)},
        "hard": {"input": (25000, 130000), "output": (2000, 12000)},
    },
    "classifier": {"input": (4000, 12000), "output": (300, 1000)},
}


def _read_json(path: Path, default):
    try:
        with path.open() as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


@lru_cache(maxsize=1)
def _openrouter_pricing() -> dict:
    """Fetch current per-token model prices from OpenRouter once per server process."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        request = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            headers={"Accept": "application/json", "User-Agent": "self-healing-harness/1.0"},
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            payload = json.load(response)
        prices = {}
        for model in payload.get("data", []):
            pricing = model.get("pricing") or {}
            try:
                prompt = float(pricing["prompt"])
                completion = float(pricing["completion"])
            except (KeyError, TypeError, ValueError):
                continue
            prices[model["id"]] = {
                "name": model.get("name", model["id"]),
                "promptPerToken": prompt,
                "completionPerToken": completion,
                "promptPerMillion": prompt * 1_000_000,
                "completionPerMillion": completion * 1_000_000,
            }
        return {"source": "OpenRouter /api/v1/models", "fetchedAt": fetched_at, "models": prices, "error": None}
    except Exception as error:
        return {"source": "OpenRouter /api/v1/models", "fetchedAt": fetched_at, "models": {}, "error": f"{type(error).__name__}: {error}"}


def _phase_data() -> list[dict]:
    """Extract phase names and checklists from README so it remains the source of truth."""
    text = README.read_text(encoding="utf-8") if README.exists() else ""
    matches = list(re.finditer(r"^### Phase (\d+):\s*(.+?)(?:\s*← CURRENT)?\s*$", text, re.MULTILINE))
    phases = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end():end]
        items = []
        for checked, label in re.findall(r"^- \[([ xX])\]\s+(.+)$", block, re.MULTILINE):
            label = re.sub(r"\*\*(.*?)\*\*", r"\1", label).strip()
            items.append({"label": label, "done": checked.lower() == "x"})
        completed = sum(item["done"] for item in items)
        status = "complete" if items and completed == len(items) else "active" if completed else "planned"
        phases.append({
            "number": int(match.group(1)),
            "name": match.group(2).strip(),
            "status": status,
            "completed": completed,
            "total": len(items),
            "items": items,
        })
    return phases


def _runnable_tasks() -> list[dict]:
    """Return the fixed evaluation set, or Phase 1 task sources before selection."""
    candidates = []
    seen = set()
    evaluation_set = _read_json(PROJECT_ROOT / "data" / "evaluation_set.json", [])
    sources = ("data/evaluation_set.json",) if isinstance(evaluation_set, list) and evaluation_set else (
        "data/task_list.json", "data/task_list_sample.json",
    )
    for relative in sources:
        tasks = _read_json(PROJECT_ROOT / relative, [])
        if not isinstance(tasks, list):
            continue
        for task in tasks:
            task_id = task.get("task_id")
            description = task.get("task") or task.get("description") or task.get("confirmed_task")
            url = task.get("website") or task.get("start_url")
            if task_id and description and url and task_id not in seen:
                candidates.append({
                    "taskId": task_id, "description": description, "url": url,
                    "difficulty": task.get("difficulty", "unknown"), "source": relative,
                })
                seen.add(task_id)
    return candidates


@lru_cache(maxsize=1)
def _browser_installed() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            return Path(playwright.chromium.executable_path).exists()
    except Exception:
        return False


def _secret_value(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name].strip()
    try:
        for line in (PROJECT_ROOT / ".env").read_text().splitlines():
            if line.strip().startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def _api_credential_compatible() -> bool:
    key = _secret_value("OPENROUTER_API_KEY") or _secret_value("OPENAI_API_KEY")
    # The harness automatically routes sk-or-* credentials through OpenRouter.
    return (key.startswith("sk-or-") or key.startswith("sk-")) and len(key) > 20


def _save_model_defaults(models: dict[str, str]) -> None:
    readiness = _run_readiness()
    allowed = {item["id"] for item in readiness["modelChoices"]}
    required = {"agent", "judge", "classifier"}
    if set(models) != required or any(value not in allowed for value in models.values()):
        raise ValueError("Select a supported model for the agent, WebJudge, and classifier")
    env_path = PROJECT_ROOT / ".env"
    text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    updates = {
        "SEEACT_MODEL": models["agent"],
        "BROWSER_USE_MODEL": models["agent"],
        "AGENT_MODEL": models["agent"],
        "JUDGE_MODEL": models["judge"],
        "FAILURE_CLASSIFIER_MODEL": models["classifier"],
    }
    for name, value in updates.items():
        pattern = re.compile(rf"^{re.escape(name)}=.*$", re.MULTILINE)
        line = f"{name}={value}"
        text = pattern.sub(line, text) if pattern.search(text) else text.rstrip() + f"\n{line}\n"
    temporary = env_path.with_suffix(".tmp")
    temporary.write_text(text.lstrip("\n"), encoding="utf-8")
    temporary.replace(env_path)


def _run_readiness() -> dict:
    tasks = _runnable_tasks()
    openrouter = bool(_secret_value("OPENROUTER_API_KEY")) or _secret_value("OPENAI_API_KEY").startswith("sk-or-")
    default_model = "openai/gpt-4o-mini" if openrouter else "gpt-4o-mini"
    shared_checks = [
        {"id": "credential", "label": "OpenAI-compatible API credential configured", "passed": _api_credential_compatible()},
        {"id": "browser", "label": "Playwright Chromium installed", "passed": _browser_installed()},
        {"id": "task", "label": "Fixed evaluation tasks available", "passed": bool(tasks)},
        {"id": "judge", "label": "WebJudge and failure classifier available", "passed": all((PROJECT_ROOT / path).exists() for path in ("src/harness/judge.py", "src/harness/failure_classifier.py"))},
    ]
    seeact_checks = [
        {"id": "seeact", "label": "Pinned SeeAct integration available", "passed": (PROJECT_ROOT / "src/baselines/seeact.py").exists()},
        {"id": "runner", "label": "SeeAct task runner available", "passed": (PROJECT_ROOT / "scripts/run_seeact_task.py").exists()},
        {"id": "adapter", "label": "Online-Mind2Web v2 trajectory adapter available", "passed": (PROJECT_ROOT / "src/baselines/seeact_adapter.py").exists()},
    ]
    try:
        import browser_use  # noqa: F401
        browser_use_installed = True
        browser_use_label = "Pinned Browser Use package installed"
    except Exception:
        browser_use_installed = False
        browser_use_label = f"Pinned Browser Use package missing in Python {sys.version_info.major}.{sys.version_info.minor} · restart with .venv/bin/python"
    browser_use_checks = [
        {"id": "browser-use", "label": browser_use_label, "passed": browser_use_installed},
        {"id": "browser-use-runner", "label": "Browser Use task runner available", "passed": (PROJECT_ROOT / "scripts/run_browser_use_task.py").exists()},
    ]
    harnesses = {
        "seeact": {"checks": shared_checks + seeact_checks},
        "browser_use": {"checks": shared_checks + browser_use_checks},
    }
    for harness in harnesses.values():
        harness["ready"] = all(item["passed"] for item in harness["checks"])
    model_choices = list(OPENROUTER_MODEL_CHOICES if openrouter else OPENAI_MODEL_CHOICES)
    pricing = _openrouter_pricing()
    if openrouter:
        existing_ids = {choice["id"] for choice in model_choices}
        gemini_3_flash = [
            {"id": model_id, "label": details["name"].removeprefix("Google: ")}
            for model_id, details in pricing["models"].items()
            if model_id.startswith("google/gemini-3")
            and "flash" in model_id
            and ":batch" not in model_id
            and "image" not in model_id
            and model_id not in existing_ids
        ]
        model_choices.extend(sorted(gemini_3_flash, key=lambda item: item["id"], reverse=True))
    else:
        pricing = dict(pricing, models=dict(pricing["models"]))
        for choice in OPENAI_MODEL_CHOICES:
            qualified = f"openai/{choice['id']}"
            if qualified in pricing["models"]:
                pricing["models"][choice["id"]] = pricing["models"][qualified]
    return {
        "ready": harnesses["seeact"]["ready"],
        "checks": harnesses["seeact"]["checks"],
        "tasks": tasks,
        "harnesses": harnesses,
        "models": {
            "seeact": _secret_value("SEEACT_MODEL") or _secret_value("AGENT_MODEL") or default_model,
            "browser_use": _secret_value("BROWSER_USE_MODEL") or _secret_value("SEEACT_MODEL") or default_model,
            "judge": _secret_value("JUDGE_MODEL") or default_model,
            "classifier": _secret_value("FAILURE_CLASSIFIER_MODEL") or _secret_value("JUDGE_MODEL") or default_model,
        },
        "modelChoices": model_choices,
        "openRouterPricing": pricing,
        "tokenEstimates": TOKEN_ESTIMATES,
    }


def _result_dir(task_id: str, agent: str) -> Path:
    return PROJECT_ROOT / "results" / ("browser_use" if agent == "browser_use" else "") / task_id


def _balanced_task_order(tasks: list[dict]) -> list[dict]:
    """Interleave easy, medium, and hard tasks for mixed-difficulty batches."""
    buckets = {level: [task for task in tasks if task.get("difficulty") == level] for level in ("easy", "medium", "hard")}
    ordered = []
    for index in range(max((len(items) for items in buckets.values()), default=0)):
        ordered.extend(buckets[level][index] for level in ("easy", "medium", "hard") if index < len(buckets[level]))
    ordered.extend(task for task in tasks if task.get("difficulty") not in buckets)
    return ordered


def _append_run_output(line: str) -> None:
    with RUN_LOCK:
        RUN_STATE["output"] = (RUN_STATE["output"] + [line])[-1000:]


def _save_batch(batch: dict) -> None:
    BATCHES_DIR.mkdir(parents=True, exist_ok=True)
    target = BATCHES_DIR / f"{batch['batchId']}.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(target)


def _run_tasks_process(
    tasks: list[dict], agent: str = "seeact", resume: bool = True,
    classify: bool = True, batch_id: str = "", models: dict[str, str] | None = None,
) -> None:
    runner = "run_browser_use_task.py" if agent == "browser_use" else "run_seeact_task.py"
    models = models or {}
    child_env = os.environ.copy()
    child_env.update({
        "SEEACT_MODEL": models.get("agent", ""),
        "BROWSER_USE_MODEL": models.get("agent", ""),
        "AGENT_MODEL": models.get("agent", ""),
        "JUDGE_MODEL": models.get("judge", ""),
        "FAILURE_CLASSIFIER_MODEL": models.get("classifier", ""),
    })
    child_env = {key: value for key, value in child_env.items() if value}
    failures = 0
    for index, task in enumerate(tasks, 1):
        task_id = task["taskId"]
        task_dir = _result_dir(task_id, agent)
        with RUN_LOCK:
            RUN_STATE["taskId"] = task_id
        _append_run_output(f"\n[{index}/{len(tasks)}] {task['difficulty'].upper()} · {task_id}")
        evaluation_path = task_dir / "evaluation.json"
        if resume and (task_dir / "result.json").exists() and evaluation_path.exists():
            _append_run_output("Existing evaluated run found; skipping agent execution.")
            return_code = 0
        else:
            command = [
                sys.executable, "-u", str(PROJECT_ROOT / "scripts" / runner),
                "--task-id", task_id, "--task-file", str(PROJECT_ROOT / task["source"]),
            ]
            try:
                process = subprocess.Popen(
                    command, cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1, env=child_env,
                )
                assert process.stdout is not None
                for line in process.stdout:
                    _append_run_output(line.rstrip())
                return_code = process.wait()
            except Exception as error:
                _append_run_output(f"Dashboard runner error: {error}")
                return_code = -1

        if return_code != 0:
            failures += 1
        elif classify and evaluation_path.exists():
            evaluation = _read_json(evaluation_path, {})
            classification_path = task_dir / "classification.json"
            if evaluation.get("pass") is False and not (resume and classification_path.exists()):
                _append_run_output("WebJudge failed the task; requesting LLM failure classification…")
                classification = subprocess.run(
                    [sys.executable, "-u", str(PROJECT_ROOT / "scripts/classify_failure.py"), "--task-dir", str(task_dir)],
                    cwd=PROJECT_ROOT, capture_output=True, text=True, env=child_env,
                )
                if classification.stdout:
                    for line in classification.stdout.splitlines():
                        _append_run_output(line)
                if classification.returncode != 0:
                    _append_run_output(f"Classification error: {classification.stderr.strip()}")
            elif evaluation.get("pass") is True:
                _append_run_output("WebJudge passed the task; failure classification not needed.")
        with RUN_LOCK:
            RUN_STATE["completedTasks"] = index

        batch_path = BATCHES_DIR / f"{batch_id}.json"
        batch = _read_json(batch_path, {})
        if batch:
            batch["completedTasks"] = index
            batch["updatedAt"] = datetime.now(timezone.utc).isoformat()
            _save_batch(batch)

    final_status = "completed" if failures == 0 else "failed"
    with RUN_LOCK:
        RUN_STATE.update({
            "status": final_status,
            "returnCode": 0 if failures == 0 else 1, "finishedAt": datetime.now(timezone.utc).isoformat(),
        })
    batch = _read_json(BATCHES_DIR / f"{batch_id}.json", {})
    if batch:
        batch.update({
            "status": final_status,
            "completedTasks": len(tasks),
            "finishedAt": datetime.now(timezone.utc).isoformat(),
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        })
        _save_batch(batch)


def _start_task_run(
    agent: str = "seeact", difficulty: str = "all", count: int | str = 1,
    resume: bool = True, classify: bool = True, task_id: str | None = None,
    task_ids: list[str] | None = None, models: dict[str, str] | None = None,
    seed: str = "42",
) -> dict:
    if agent not in {"seeact", "browser_use"}:
        raise ValueError("Unknown agent; choose seeact or browser_use")
    seed = str(seed).strip()[:80] or "42"
    readiness = _run_readiness()
    harness = readiness["harnesses"][agent]
    selected_models = models or {
        "agent": readiness["models"][agent],
        "judge": readiness["models"]["judge"],
        "classifier": readiness["models"]["classifier"],
    }
    allowed_models = {item["id"] for item in readiness["modelChoices"]}
    if set(selected_models) != {"agent", "judge", "classifier"} or any(model not in allowed_models for model in selected_models.values()):
        raise ValueError("One or more selected models are not supported by the configured provider")
    if not harness["ready"]:
        failed = ", ".join(item["label"] for item in harness["checks"] if not item["passed"])
        raise ValueError(f"Selected harness is not ready: {failed}")
    if difficulty not in {"all", "easy", "medium", "hard"}:
        raise ValueError("Difficulty must be easy, medium, hard, or all")
    available_tasks = readiness["tasks"]
    available_by_id = {item["taskId"]: item for item in available_tasks}
    if task_ids is not None:
        if not isinstance(task_ids, list) or not task_ids:
            raise ValueError("Select at least one task")
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("Task selection contains duplicates")
        unknown = [selected_id for selected_id in task_ids if selected_id not in available_by_id]
        if unknown:
            raise ValueError(f"Unknown or non-runnable task: {unknown[0]}")
        tasks = [available_by_id[selected_id] for selected_id in task_ids]
        selected_levels = list(dict.fromkeys(item["difficulty"] for item in tasks))
        difficulty = selected_levels[0] if len(selected_levels) == 1 else "mixed"
        count = len(tasks)
    elif task_id:
        tasks = [item for item in available_tasks if item["taskId"] == task_id]
    else:
        tasks = available_tasks
        if difficulty != "all":
            tasks = [item for item in tasks if item["difficulty"] == difficulty]
        else:
            tasks = _balanced_task_order(tasks)
        if count != "all":
            count = int(count)
            if count < 1:
                raise ValueError("Task count must be at least 1")
            tasks = tasks[:count]
    if not tasks:
        raise ValueError("No runnable tasks match this selection")
    batch_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    started_at = datetime.now(timezone.utc).isoformat()
    batch = {
        "batchId": batch_id,
        "agent": agent,
        "difficulty": difficulty,
        "requestedCount": len(tasks),
        "selectionSeed": seed,
        "taskIds": [item["taskId"] for item in tasks],
        "tasks": [{"taskId": item["taskId"], "difficulty": item["difficulty"], "description": item["description"]} for item in tasks],
        "resume": resume,
        "classifyFailures": classify,
        "models": selected_models,
        "status": "running",
        "completedTasks": 0,
        "totalTasks": len(tasks),
        "startedAt": started_at,
        "updatedAt": started_at,
        "finishedAt": None,
    }
    with RUN_LOCK:
        if RUN_STATE["status"] == "running":
            raise ValueError("A baseline run is already in progress")
        _save_batch(batch)
        RUN_STATE.update({
            "status": "running", "batchId": batch_id, "taskId": tasks[0]["taskId"], "taskIds": [item["taskId"] for item in tasks], "agent": agent,
            "models": selected_models, "startedAt": started_at, "finishedAt": None,
            "returnCode": None, "completedTasks": 0, "totalTasks": len(tasks),
            "output": [
                f"Starting {agent} batch: {len(tasks)} task(s), difficulty={difficulty}, seed={seed}, resume={resume}, classify_failures={classify}",
                f"Models: agent={selected_models['agent']} · WebJudge={selected_models['judge']} · classifier={selected_models['classifier'] if classify else 'disabled'}",
            ],
        })
    Thread(target=_run_tasks_process, args=(tasks, agent, resume, classify, batch_id, selected_models), daemon=True).start()
    return dict(RUN_STATE)


def _past_runs() -> list[dict]:
    runs = []
    results_root = PROJECT_ROOT / "results"
    difficulty_by_id = {task["taskId"]: task["difficulty"] for task in _runnable_tasks()}
    result_paths = list(results_root.glob("*/result.json")) + list(results_root.glob("browser_use/*/result.json"))
    for result_path in result_paths:
        result = _read_json(result_path, {})
        task_id = result_path.parent.relative_to(results_root).as_posix()
        evaluation = _read_json(result_path.parent / "evaluation.json", {})
        classification = _read_json(result_path.parent / "classification.json", {})
        history = result.get("action_history", [])
        model_calls = result.get("model_calls", []) if isinstance(result.get("model_calls", []), list) else []
        screenshots = []
        step_details = []
        previous_actions = []
        for index, step in enumerate(history):
            name = step.get("screenshot") if isinstance(step, dict) else None
            screenshot_url = None
            if name and (result_path.parent / "trajectory" / name).exists():
                screenshot_url = f"/artifacts/results/{task_id}/trajectory/{name}"
                screenshots.append(screenshot_url)
            prior_name = history[index - 1].get("screenshot") if index > 0 and isinstance(history[index - 1], dict) else name
            observed_url = (
                f"/artifacts/results/{task_id}/trajectory/{prior_name}"
                if prior_name and (result_path.parent / "trajectory" / prior_name).exists() else screenshot_url
            )
            step_number = step.get("step", index) if isinstance(step, dict) else index
            calls_for_step = [call for call in model_calls if call.get("step") == step_number]
            step_details.append({
                "step": step_number,
                "url": step.get("url", "") if isinstance(step, dict) else "",
                "observedScreenshot": observed_url,
                "resultScreenshot": screenshot_url,
                "previousActions": list(previous_actions),
                "thought": step.get("thought") if isinstance(step, dict) else None,
                "grounding": step.get("grounding") if isinstance(step, dict) else None,
                "requestedAction": step.get("raw_action") if isinstance(step, dict) else None,
                "requestedValue": step.get("raw_value") if isinstance(step, dict) else None,
                "executedAction": step.get("action", "") if isinstance(step, dict) else "",
                "actionStatus": step.get("action_status") if isinstance(step, dict) else None,
                "modelCalls": calls_for_step,
            })
            if isinstance(step, dict):
                previous_actions.append(step.get("action", ""))
        passed = evaluation.get("pass") if isinstance(evaluation.get("pass"), bool) else None
        runs.append({
            "taskId": task_id, "task": result.get("task", ""), "steps": len(history),
            "benchmarkTaskId": result.get("task_id", result_path.parent.name),
            "difficulty": difficulty_by_id.get(result.get("task_id", result_path.parent.name), "unknown"),
            "passed": passed, "evaluated": passed is not None,
            "agentStatus": result.get("status", "unknown"),
            "agent": result.get("agent", result.get("agent_name", "unknown")),
            "agentVersion": result.get("agent_version", ""),
            "condition": result.get("condition", "unknown"),
            "healingEnabled": result.get("healing_enabled"),
            "schemaVersion": result.get("schema_version", "unknown"),
            "website": result.get("website", ""),
            "model": result.get("model", "not recorded"),
            "baselineMethod": result.get("condition", "not recorded"),
            "evaluator": evaluation.get("evaluator", "WebJudge"),
            "judgeModel": evaluation.get("judge_model", evaluation.get("model", "not recorded")),
            "groundingStrategy": result.get("grounding_strategy", "not recorded"),
            "runConfig": result.get("run_config", {}),
            "error": result.get("error"),
            "updatedAt": datetime.fromtimestamp(result_path.stat().st_mtime, timezone.utc).isoformat(),
            "screenshots": screenshots,
            "stepDetails": step_details,
            "actions": [step.get("action", "") for step in history if isinstance(step, dict)],
            "reasoning": evaluation.get("reasoning", ""),
            "classification": classification or None,
        })
    return sorted(runs, key=lambda item: item["updatedAt"], reverse=True)


def _past_batches(runs: list[dict]) -> list[dict]:
    """Group task artifacts by dashboard launch while retaining legacy runs."""
    run_by_id = {run["taskId"]: run for run in runs}
    batches = []
    referenced = set()
    for path in BATCHES_DIR.glob("*.json") if BATCHES_DIR.exists() else []:
        batch = _read_json(path, {})
        if not isinstance(batch, dict) or not batch.get("batchId"):
            continue
        prefix = "browser_use/" if batch.get("agent") == "browser_use" else ""
        run_ids = [prefix + task_id for task_id in batch.get("taskIds", [])]
        referenced.update(run_ids)
        available = [run_by_id[run_id] for run_id in run_ids if run_id in run_by_id]
        batch["runIds"] = run_ids
        batch["availableTasks"] = len(available)
        batch["passedTasks"] = sum(run.get("passed") is True for run in available)
        batch["failedTasks"] = sum(run.get("passed") is False for run in available)
        batch["classifiedFailures"] = sum(bool(run.get("classification")) for run in available)
        batches.append(batch)

    legacy_ids = [run_id for run_id in run_by_id if run_id not in referenced]
    if legacy_ids:
        dates = [run_by_id[run_id]["updatedAt"] for run_id in legacy_ids]
        batches.append({
            "batchId": "legacy-runs",
            "agent": "mixed",
            "difficulty": "mixed",
            "status": "completed",
            "runIds": legacy_ids,
            "totalTasks": len(legacy_ids),
            "completedTasks": len(legacy_ids),
            "availableTasks": len(legacy_ids),
            "passedTasks": sum(run_by_id[run_id].get("passed") is True for run_id in legacy_ids),
            "failedTasks": sum(run_by_id[run_id].get("passed") is False for run_id in legacy_ids),
            "classifiedFailures": sum(bool(run_by_id[run_id].get("classification")) for run_id in legacy_ids),
            "startedAt": min(dates),
            "updatedAt": max(dates),
            "finishedAt": max(dates),
            "legacy": True,
        })
    return sorted(batches, key=lambda item: item.get("updatedAt", item.get("startedAt", "")), reverse=True)


def _task_health() -> dict:
    path = PROJECT_ROOT / "data" / "task_list.json"
    tasks = _read_json(path, [])
    if not isinstance(tasks, list):
        tasks = []
    missing_description = sum(not (item.get("task") or item.get("description") or item.get("confirmed_task")) for item in tasks)
    missing_url = sum(not (item.get("website") or item.get("start_url")) for item in tasks)
    difficulty = Counter(item.get("difficulty", "unclassified") for item in tasks)
    return {
        "total": len(tasks),
        "missingDescription": missing_description,
        "missingUrl": missing_url,
        "runnable": sum(
            bool(item.get("task") or item.get("description") or item.get("confirmed_task"))
            and bool(item.get("website") or item.get("start_url"))
            for item in tasks
        ),
        "difficulty": dict(difficulty),
    }


def _results_health() -> dict:
    results_dir = PROJECT_ROOT / "results"
    result_files = list(results_dir.rglob("result.json")) if results_dir.exists() else []
    eval_files = list(results_dir.rglob("evaluation.json")) if results_dir.exists() else []
    judgments = [_read_json(path, {}) for path in eval_files]
    passed = sum(item.get("pass") is True for item in judgments)
    failed = sum(item.get("pass") is False for item in judgments)
    errors = sum(item.get("pass") is None for item in judgments)
    return {
        "trajectories": len(result_files),
        "evaluated": len(eval_files),
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "passRate": round(passed / (passed + failed) * 100, 1) if passed + failed else None,
    }


def _git_health() -> dict:
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=PROJECT_ROOT,
            capture_output=True, text=True, timeout=3, check=True,
        ).stdout.splitlines()
        commits = subprocess.run(
            ["git", "rev-list", "--count", "HEAD"], cwd=PROJECT_ROOT,
            capture_output=True, text=True, timeout=3,
        )
        return {
            "available": True,
            "changes": len(status),
            "commits": int(commits.stdout.strip()) if commits.returncode == 0 else 0,
        }
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"available": False, "changes": 0, "commits": 0}


def _implementation_health() -> dict:
    groups = {}
    for name, relative in {
        "Harness": "src/harness", "Healing": "src/healing", "Analysis": "src/analysis",
        "Scripts": "scripts", "Experiments": "experiments",
    }.items():
        folder = PROJECT_ROOT / relative
        files = [path for path in folder.rglob("*.py") if path.name != "__init__.py"] if folder.exists() else []
        groups[name] = {"files": len(files), "lines": sum(len(path.read_text(errors="ignore").splitlines()) for path in files)}
    return groups


def _artifact_has_keys(path: Path, keys: set[str]) -> bool:
    data = _read_json(path, {})
    return isinstance(data, dict) and keys.issubset(data)


def _verification_data(tasks: dict, results: dict) -> list[dict]:
    manifest = _read_json(VERIFICATION_FILE, {})
    reviews = _read_json(HUMAN_REVIEWS_FILE, {})
    result_dirs = list((PROJECT_ROOT / "results").glob("*/result.json"))
    evaluation_files = list((PROJECT_ROOT / "results").glob("*/evaluation.json"))
    evaluation_set = _read_json(PROJECT_ROOT / "data" / "evaluation_set.json", [])
    if isinstance(evaluation_set, dict):
        evaluation_set = evaluation_set.get("tasks", [])
    if not isinstance(evaluation_set, list):
        evaluation_set = []
    evaluation_ids = [item.get("task_id") for item in evaluation_set if isinstance(item, dict) and item.get("task_id")]
    split = Counter(item.get("difficulty") for item in evaluation_set if isinstance(item, dict))

    pilot_set = _read_json(PROJECT_ROOT / "data" / "pilot_task_ids.json", [])
    if isinstance(pilot_set, dict):
        pilot_set = pilot_set.get("task_ids", pilot_set.get("tasks", []))
    pilot_ids = [item.get("task_id") if isinstance(item, dict) else item for item in pilot_set] if isinstance(pilot_set, list) else []
    pilot_ids = [item for item in pilot_ids if item]
    trajectory_ids = {
        path.parent.name for path in result_dirs
        if list(path.parent.joinpath("trajectory").glob("*.png"))
    }
    evaluated_ids = {path.parent.name for path in evaluation_files}
    judged_ids = {
        path.parent.name for path in evaluation_files
        if isinstance(_read_json(path, {}).get("pass"), bool)
    }
    seeact_ids = {
        path.parent.name for path in result_dirs
        if str(_read_json(path, {}).get("agent", _read_json(path, {}).get("agent_name", ""))).lower().startswith("seeact")
    }

    # A Phase 1 run is valid only when the saved artifacts prove the exact
    # pinned, no-healing condition—not merely because result files exist.
    phase1_runs = []
    for result_path in result_dirs:
        result_data = _read_json(result_path, {})
        evaluation_data = _read_json(result_path.parent / "evaluation.json", {})
        history = result_data.get("action_history", [])
        referenced_screenshots = [
            result_path.parent / "trajectory" / step.get("screenshot", "")
            for step in history if isinstance(step, dict) and step.get("screenshot")
        ]
        valid = all([
            result_data.get("schema_version") == "online-mind2web-v2",
            str(result_data.get("agent", "")).lower() == "seeact",
            result_data.get("agent_version") == "0.2.9.0",
            result_data.get("condition") == "baseline_no_healing",
            result_data.get("healing_enabled") is False,
            bool(history),
            any(path.exists() for path in referenced_screenshots),
            isinstance(evaluation_data.get("pass"), bool),
        ])
        if not valid:
            continue
        evidence_text = " ".join([
            *(str(step.get("action", "")) for step in history if isinstance(step, dict)),
            str(evaluation_data.get("reasoning", "")),
        ]).lower()
        phase1_runs.append({
            "task_id": result_path.parent.name,
            "task": result_data.get("task", ""),
            "status": result_data.get("status", "unknown"),
            "judge_pass": evaluation_data["pass"],
            "screenshots": sum(path.exists() for path in referenced_screenshots),
            "access_blocked": any(term in evidence_text for term in (
                "cloudflare", "captcha", "access denied", "security verification",
            )),
            "has_error": bool(result_data.get("error")),
            "updated": result_path.stat().st_mtime,
        })
    phase1_runs.sort(key=lambda item: item["updated"], reverse=True)

    core_files = [
        PROJECT_ROOT / "src/harness/agent.py", PROJECT_ROOT / "src/harness/judge.py",
        PROJECT_ROOT / "src/harness/tasks.py", PROJECT_ROOT / "src/harness/config.py",
    ]
    syntax_ok = True
    for path in [*PROJECT_ROOT.glob("src/**/*.py"), *PROJECT_ROOT.glob("scripts/*.py")]:
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError):
            syntax_ok = False
            break
    trajectory_ok = any(
        list(path.parent.joinpath("trajectory").glob("*.png")) for path in result_dirs
    )

    phase3 = PROJECT_ROOT / "experiments" / "phase3_results.json"
    phase4 = PROJECT_ROOT / "experiments" / "phase4_results.json"
    final_report = PROJECT_ROOT / "reports" / "final_report.md"
    check_values = {
        "single-seeact-run": bool(phase1_runs),
        "seeact-integration": all([
            (PROJECT_ROOT / "src" / "baselines" / "seeact.py").exists(),
            (PROJECT_ROOT / "scripts" / "setup.sh").exists(),
            "2434627b196b33d1b0668a418188dd2f348883bb" in (PROJECT_ROOT / "src" / "baselines" / "seeact_adapter.py").read_text(errors="ignore"),
            "2434627b196b33d1b0668a418188dd2f348883bb" in (PROJECT_ROOT / "scripts" / "setup.sh").read_text(errors="ignore"),
        ]),
        "seeact-adapter": all([
            (PROJECT_ROOT / "src" / "baselines" / "seeact_adapter.py").exists(),
            (PROJECT_ROOT / "tests" / "test_seeact_adapter.py").exists(),
            "online-mind2web-v2" in (PROJECT_ROOT / "src" / "baselines" / "seeact_adapter.py").read_text(errors="ignore"),
        ]),
        "foundation-files": all(path.exists() and path.stat().st_size > 0 for path in core_files),
        "python-syntax": syntax_ok,
        "task-metadata": tasks["runnable"] > 0,
        "single-trajectory": trajectory_ok,
        "single-evaluation": results["evaluated"] > 0,
        "evaluation-set": len(evaluation_ids) == 90 and len(set(evaluation_ids)) == 90,
        "balanced-split": all(split[level] == 30 for level in ("easy", "medium", "hard")),
        "pilot-set": len(pilot_ids) == 5 and len(set(pilot_ids)) == 5 and set(pilot_ids).issubset(evaluation_ids),
        "pilot-trajectories": len(pilot_ids) == 5 and set(pilot_ids).issubset(trajectory_ids & seeact_ids),
        "pilot-evaluations": len(pilot_ids) == 5 and set(pilot_ids).issubset(evaluated_ids) and set(pilot_ids).issubset(seeact_ids),
        "baseline-90": len(evaluation_ids) == 90 and set(evaluation_ids).issubset(trajectory_ids & seeact_ids),
        "evaluated-90": len(evaluation_ids) == 90 and set(evaluation_ids).issubset(evaluated_ids) and set(evaluation_ids).issubset(seeact_ids),
        "classifications": (PROJECT_ROOT / "experiments" / "failure_classifications.json").exists(),
        "cause-recovery": (PROJECT_ROOT / "src" / "healing" / "cause_recovery.py").exists(),
        "cause-recovery-tests": (PROJECT_ROOT / "tests" / "test_cause_recovery.py").exists(),
        "phase3-results": phase3.exists(),
        "regression-data": _artifact_has_keys(phase3, {"recoveries", "stops", "regressions", "by_cause"}),
        "meta-harness": (PROJECT_ROOT / "src" / "healing" / "meta_harness.py").exists(),
        "meta-harness-tests": (PROJECT_ROOT / "tests" / "test_meta_harness.py").exists(),
        "phase4-results": phase4.exists(),
        "cost-tracking": _artifact_has_keys(phase4, {"repair_source", "tokens", "api_calls", "estimated_cost", "regressions"}),
        "final-report": final_report.exists() and final_report.stat().st_size > 0,
        "comparison-data": (PROJECT_ROOT / "results" / "condition_comparison.json").exists(),
        "failure-breakdown": (PROJECT_ROOT / "results" / "failure_breakdown.json").exists(),
        "reproducibility": final_report.exists() and "reproduc" in final_report.read_text(errors="ignore").lower(),
    }

    phase1_evidence = {
        "seeact-integration": [
            {"label": "VERSION", "value": "SeeAct 0.2.9.0"},
            {"label": "SOURCE PIN", "value": "2434627b196b33d1b0668a418188dd2f348883bb"},
            {"label": "WRAPPER", "value": "src/baselines/seeact.py"},
            {"label": "INSTALL", "value": "scripts/setup.sh"},
        ],
        "seeact-adapter": [
            {"label": "SCHEMA", "value": "online-mind2web-v2"},
            {"label": "ADAPTER", "value": "src/baselines/seeact_adapter.py"},
            {"label": "TESTS", "value": "tests/test_seeact_adapter.py"},
        ],
        "single-seeact-run": [],
    }
    if phase1_runs:
        run = phase1_runs[0]
        task_id = run["task_id"]
        phase1_evidence["single-seeact-run"] = [
            {"label": "TASK", "value": run["task"] or task_id},
            {"label": "TASK ID", "value": task_id},
            {"label": "CONDITION", "value": "baseline_no_healing · healing=false"},
            {"label": "TRAJECTORY", "value": f"{run['screenshots']} screenshots", "href": f"/?view=runs#{task_id}"},
            {"label": "WEBJUDGE", "value": "PASS" if run["judge_pass"] else "FAIL", "href": f"/artifacts/results/{task_id}/evaluation.json"},
            {"label": "RESULT JSON", "value": "Open artifact", "href": f"/artifacts/results/{task_id}/result.json"},
        ]

    output = []
    for phase_number, definition in manifest.items():
        automated = [
            dict(
                item,
                passed=bool(check_values.get(item["id"], False)),
                evidence=phase1_evidence.get(item["id"], []),
            )
            for item in definition.get("automated", [])
        ]
        human = []
        phase_reviews = reviews.get(str(phase_number), {})
        for item in definition.get("human", []):
            review = phase_reviews.get(item["id"], {})
            human.append(dict(item, passed=bool(review.get("passed", False)), note=review.get("note", ""), updatedAt=review.get("updatedAt")))
        passed = sum(item["passed"] for item in automated + human)
        phase_output = {
            "phase": int(phase_number), "objective": definition.get("objective", ""),
            "automated": automated, "human": human, "passed": passed,
            "total": len(automated) + len(human),
        }
        if int(phase_number) == 1:
            run = phase1_runs[0] if phase1_runs else None
            sample_suitable = bool(run and not run["access_blocked"] and not run["has_error"])
            phase_output["acceptance"] = {
                "workflowPassed": bool(run),
                "sampleSuitable": sample_suitable,
                "summary": "Phase 1 verifies the execution pipeline, not whether SeeAct succeeds at the task.",
                "criteria": [
                    {"label": "Pinned SeeAct launched", "passed": bool(check_values["seeact-integration"])},
                    {"label": "No healing or recovery was enabled", "passed": bool(run)},
                    {"label": "Trajectory is inspectable", "passed": bool(run and run["screenshots"] > 0)},
                    {"label": "WebJudge recorded PASS or FAIL", "passed": bool(run)},
                    {"label": "Suitable for the later evaluation set", "passed": sample_suitable},
                ],
                "note": (
                    "This run proves Phase 1, but do not automatically select it for Phase 2: access was blocked or the agent run ended with an infrastructure error."
                    if run and not sample_suitable else
                    "This run has no detected access block or infrastructure error and can be considered for later task selection."
                    if run else
                    "Run one SeeAct task and obtain a WebJudge outcome to complete this rubric."
                ),
            }
        output.append(phase_output)
    return output


def _set_roadmap_item(phase_number: int, item_index: int, done: bool) -> None:
    """Persist a manually checked roadmap requirement back to README.md."""
    text = README.read_text(encoding="utf-8")
    phase_matches = list(re.finditer(r"^### Phase (\d+):\s*(.+?)(?:\s*← CURRENT)?\s*$", text, re.MULTILINE))
    phase_position = next((index for index, match in enumerate(phase_matches) if int(match.group(1)) == phase_number), None)
    if phase_position is None:
        raise ValueError("Unknown roadmap phase")
    phase_match = phase_matches[phase_position]
    block_end = phase_matches[phase_position + 1].start() if phase_position + 1 < len(phase_matches) else len(text)
    block = text[phase_match.end():block_end]
    items = list(re.finditer(r"^- \[([ xX])\]\s+(.+)$", block, re.MULTILINE))
    if item_index < 0 or item_index >= len(items):
        raise ValueError("Unknown roadmap requirement")
    checkbox = items[item_index]
    absolute = phase_match.end() + checkbox.start(1)
    updated = text[:absolute] + ("x" if done else " ") + text[absolute + 1:]
    temporary = README.with_suffix(".tmp")
    temporary.write_text(updated, encoding="utf-8")
    temporary.replace(README)


def _save_human_review(phase: str, check_id: str, passed: bool, note: str) -> None:
    manifest = _read_json(VERIFICATION_FILE, {})
    valid_ids = {item["id"] for item in manifest.get(phase, {}).get("human", [])}
    if check_id not in valid_ids:
        raise ValueError("Unknown human verification check")
    reviews = _read_json(HUMAN_REVIEWS_FILE, {})
    reviews.setdefault(phase, {})[check_id] = {
        "passed": passed, "note": note[:500], "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    HUMAN_REVIEWS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = HUMAN_REVIEWS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(reviews, indent=2) + "\n", encoding="utf-8")
    temporary.replace(HUMAN_REVIEWS_FILE)


def _experimental_methods() -> list[dict]:
    return [
        {
            "id": "baseline", "name": "SeeAct · No Healing", "role": "CONTROL", "status": "selected",
            "model": "Pinned SeeAct configuration", "automation": "SeeAct browser agent",
            "strategy": "Original SeeAct policy; one frozen no-healing run", "repair": "None",
            "description": "SeeAct is the selected baseline. Its version, prompts, model, browser settings, and action budget stay fixed, and the harness records the original outcome without recovery.",
            "measures": "The pass rate and failure distribution before any harness-level intervention.",
        },
        {
            "id": "heuristic", "name": "Cause-Aware Deterministic Recovery", "role": "COMPARISON A", "status": "planned",
            "model": "Same frozen SeeAct baseline", "automation": "SeeAct + bounded recovery rules",
            "strategy": "Diagnose cause → apply matching response → enforce stop rule", "repair": "Deterministic; no additional repair-model call",
            "description": "Classifies each blocker as Environment, Reasoning, Grounding, or Task/Judge and applies the corresponding bounded response from the recovery policy.",
            "measures": "Recovery success and regressions by diagnosed failure cause without added repair-model cost.",
        },
        {
            "id": "llm", "name": "LLM-Assisted Meta-Harness", "role": "COMPARISON B", "status": "wip",
            "model": "SeeAct + deterministic recovery + Claude", "automation": "Separate validated meta-harness",
            "strategy": "Run deterministic recovery first → diagnose remaining failure → propose harness fix → validate → retry", "repair": "Harness-level repair; work in progress",
            "description": "Implements comparison A first. If it cannot recover, a separate meta-harness uses trajectory and failure evidence to try to repair the web-agent harness so SeeAct can complete the task better.",
            "measures": "Additional repairs, abstentions, regressions, token/API cost, and which harness changes generalize.",
        },
    ]


def _recovery_rules() -> list[dict]:
    return [
        {"cause": "Environment", "signal": "Timeout, access denied, CAPTCHA", "tone": "environment", "rule": "Retry the load twice and restart a clean session. For CAPTCHA, use an approved managed browser or a person. Stop if access stays blocked."},
        {"cause": "Reasoning", "signal": "Missed requirement", "tone": "reasoning", "rule": "Turn the request into a checklist, compare every requirement with evidence, then revise the plan. Ask when required information is missing."},
        {"cause": "Grounding", "signal": "Wrong or unseen state", "tone": "grounding", "rule": "Observe after each action, target through the page structure, then undo and try once. Stop when the same state mismatch repeats."},
        {"cause": "Task or Judge", "signal": "Ambiguous or mislabeled", "tone": "judge", "rule": "Task: ask the user to clarify. Judge: score again from screenshots and history, then send disagreements to a person."},
    ]


def _research_outline() -> dict:
    return {
        "baselineCandidates": [
            {
                "name": "Custom Playwright + GPT-4o Vision", "tag": "PROTOTYPE / NOT SELECTED",
                "summary": "Playwright is the browser driver: it opens Chromium, navigates, clicks, types, scrolls, and captures screenshots. GPT-4o-mini is the decision-maker: it reads the task, screenshot, and action history, then returns the next structured browser action. ‘Vision’ means the model reasons from rendered pixels rather than relying only on HTML.",
                "strengths": "Small, transparent, inexpensive, and fully owned by this project; easiest condition for isolating the effect of healing.",
                "limits": "Screenshot-only grounding and model-generated CSS selectors are weaker than mature agents; it is not a leaderboard-strength baseline.",
                "decision": "Retain only as a smoke-test runner for the local harness. Do not use it as the primary experimental baseline.",
                "sources": [
                    {"label": "Playwright documentation", "url": "https://playwright.dev/docs/intro"},
                    {"label": "OpenAI vision/image input guide", "url": "https://platform.openai.com/docs/guides/images-vision"},
                    {"label": "Online-Mind2Web paper", "url": "https://arxiv.org/abs/2504.01382"}
                ]
            },
            {
                "name": "Browser Use", "tag": "SECONDARY EXTERNAL BASELINE",
                "summary": "An open-source web-agent framework that combines browser control, page extraction, agent loops, and multiple model providers. It represents a more mature packaged agent than our minimal control.",
                "strengths": "Actively maintained, practical, quick to integrate, and already represented in Online-Mind2Web evaluation results.",
                "limits": "Its own abstractions and recovery behavior can confound a self-healing experiment; version changes may affect reproducibility.",
                "decision": "Add as a secondary baseline after the custom control works, budget permitting. Pin the exact package version and disable built-in recovery where possible.",
                "sources": [
                    {"label": "Browser Use repository", "url": "https://github.com/browser-use/browser-use"},
                    {"label": "Browser Use documentation", "url": "https://docs.browser-use.com"},
                    {"label": "Online-Mind2Web benchmark results", "url": "https://github.com/OSU-NLP-Group/Online-Mind2Web"}
                ]
            },
            {
                "name": "SeeAct", "tag": "SELECTED PRIMARY BASELINE",
                "summary": "A generalist web agent designed around multimodal language models and visual grounding. It separates action generation from grounding the action to a concrete web element.",
                "strengths": "Research-oriented architecture, directly relevant to grounding failures, and included in Online-Mind2Web comparisons.",
                "limits": "More integration effort and potentially older model/browser assumptions than Browser Use.",
                "decision": "Integrate and pin SeeAct as the primary no-healing control. Adapt its trajectories to Online-Mind2Web v2 and freeze its configuration before the pilot.",
                "sources": [
                    {"label": "SeeAct paper (arXiv:2401.01614)", "url": "https://arxiv.org/abs/2401.01614"},
                    {"label": "SeeAct repository", "url": "https://github.com/OSU-NLP-Group/SeeAct"}
                ]
            },
            {
                "name": "Agent-E / BrowserGym", "tag": "OPTIONAL BENCHMARK REFERENCES",
                "summary": "Agent-E is an open web-navigation agent with hierarchical planning. BrowserGym provides a standardized environment and action/observation interfaces for web-agent research.",
                "strengths": "Useful architecture and evaluation references; BrowserGym can improve standardization across agents.",
                "limits": "Online-Mind2Web is standalone, so adopting BrowserGym changes infrastructure without automatically improving task compatibility.",
                "decision": "Do not block the initial experiment on either. Revisit after the three core conditions are reproducible.",
                "sources": [
                    {"label": "Agent-E repository", "url": "https://github.com/EmergenceAI/Agent-E"},
                    {"label": "BrowserGym repository", "url": "https://github.com/ServiceNow/BrowserGym"},
                    {"label": "BrowserGym paper (arXiv:2412.05467)", "url": "https://arxiv.org/abs/2412.05467"}
                ]
            }
        ],
        "healingCandidates": [
            {
                "name": "No Healing", "tag": "SELECTED CONDITION 1",
                "summary": "Run the frozen baseline once and record the original outcome. No fallback, diagnosis, prompt change, or retry beyond the baseline policy.",
                "strengths": "Required counterfactual for measuring whether healing actually helps.",
                "limits": "Does not repair anything.",
                "decision": "Always retain as condition 0.",
                "sources": [{"label": "Online-Mind2Web benchmark protocol", "url": "https://github.com/OSU-NLP-Group/Online-Mind2Web"}]
            },
            {
                "name": "Cause-Aware Deterministic Recovery", "tag": "SELECTED CONDITION 2",
                "summary": "Diagnose the blocker as Environment, Reasoning, Grounding, or Task/Judge, then apply that cause’s bounded recovery and explicit stop rule.",
                "strengths": "Fast, explainable, reproducible, and covers more than selector failure without adding a repair-model call.",
                "limits": "Rules must remain bounded and cannot bypass persistent access controls or resolve genuinely ambiguous tasks automatically.",
                "decision": "Implement as condition 2 and log the diagnosed cause, selected response, retry count, stop reason, and outcome.",
                "sources": [
                    {"label": "Playwright locator guidance", "url": "https://playwright.dev/docs/locators"},
                    {"label": "Healenium self-healing framework", "url": "https://github.com/healenium/healenium-web"},
                    {"label": "Selenium locator documentation", "url": "https://www.selenium.dev/documentation/webdriver/elements/locators/"}
                ]
            },
            {
                "name": "LLM-Assisted Repair", "tag": "COMPONENT OF CONDITION 3",
                "summary": "On a bounded failure, send the error, action, screenshot, and a reduced DOM/accessibility snapshot to a repair model. Validate the proposed selector or action in a sandboxed retry.",
                "strengths": "Can interpret semantic page changes and diagnose failures beyond exact selector matching.",
                "limits": "Adds latency and cost; may hallucinate or take unsafe actions, so validation and retry limits are mandatory.",
                "decision": "Use inside condition 3 only after deterministic recovery fails, with bounded validated retries and complete cost logs.",
                "sources": [
                    {"label": "Anthropic computer-use announcement", "url": "https://www.anthropic.com/news/3-5-models-and-computer-use"},
                    {"label": "Reflexion: language-agent feedback loops", "url": "https://arxiv.org/abs/2303.11366"},
                    {"label": "Self-Refine: iterative model feedback", "url": "https://arxiv.org/abs/2303.17651"}
                ]
            },
            {
                "name": "Meta-Harness Supervisor", "tag": "SELECTED CONDITION 3 · WIP",
                "summary": "A separate supervisor observes the agent, browser, evaluator, and repair logs. It classifies the failure, chooses whether to retry, repair, abstain, or flag the task, and stores reusable repair evidence. It does not directly replace the task agent.",
                "strengths": "Can distinguish agent, environment, grounding, task, and judge failures and coordinate multiple repair tools.",
                "limits": "Highest complexity and greatest risk of hiding failures through uncontrolled retries; there is no single canonical ‘meta-harness’ benchmark implementation.",
                "decision": "Build as condition 3 around condition 2: deterministic recovery runs first, then the meta-harness may propose and validate a harness fix. Use strict budgets and immutable raw trajectories.",
                "sources": [
                    {"label": "Anthropic: Building effective agents", "url": "https://www.anthropic.com/research/building-effective-agents"},
                    {"label": "Reflexion", "url": "https://arxiv.org/abs/2303.11366"},
                    {"label": "WebJudge in Online-Mind2Web", "url": "https://arxiv.org/abs/2504.01382"}
                ]
            },
            {
                "name": "Selected Three-Condition Study", "tag": "CURRENT DESIGN",
                "summary": "Compare: (1) frozen SeeAct with no healing, (2) SeeAct plus cause-aware deterministic recovery, and (3) condition 2 plus an LLM-assisted meta-harness. Stop on success and preserve every original trajectory.",
                "strengths": "Supports clean ablations, controls cost, and reveals which layer produced each repair.",
                "limits": "Requires careful experiment IDs, replay protection, and per-layer logging.",
                "decision": "Use this as the target study design. Implement and validate each condition separately so the incremental effect of deterministic recovery and the meta-harness remains measurable.",
                "sources": [
                    {"label": "Playwright locator guidance", "url": "https://playwright.dev/docs/locators"},
                    {"label": "Self-Refine", "url": "https://arxiv.org/abs/2303.17651"},
                    {"label": "Online-Mind2Web / WebJudge", "url": "https://arxiv.org/abs/2504.01382"}
                ]
            }
        ],
        "recommendation": "Selected design: SeeAct is the frozen no-healing baseline. Condition 2 adds bounded cause-aware deterministic recovery. Condition 3 includes condition 2 and adds an LLM-assisted meta-harness that attempts validated harness-level repairs when deterministic recovery cannot complete the task. Condition 3 remains work in progress."
    }


def build_status() -> dict:
    phases = _phase_data()
    tasks = _task_health()
    results = _results_health()
    git = _git_health()
    verification = _verification_data(tasks, results)
    phase1_checks = {item["id"]: item["passed"] for item in verification[0]["automated"]} if verification else {}
    phase2_checks = {item["id"]: item["passed"] for item in verification[1]["automated"]} if len(verification) > 1 else {}
    phase2_human = {item["id"]: item["passed"] for item in verification[1]["human"]} if len(verification) > 1 else {}
    done = sum(phase["completed"] for phase in phases)
    total = sum(phase["total"] for phase in phases)

    blockers = []
    if not phase1_checks.get("seeact-integration"):
        blockers.append({"level": "critical", "title": "Selected SeeAct baseline is not integrated", "detail": "Phase 1 cannot execute until SeeAct is pinned, wrapped, and connected to the Online-Mind2Web trajectory adapter."})
    if tasks["total"] == 0:
        blockers.append({"level": "critical", "title": "No benchmark tasks", "detail": "Create data/task_list.json before running the harness."})
    elif tasks["runnable"] == 0:
        blockers.append({"level": "critical", "title": "Task metadata is incomplete", "detail": f"All {tasks['total']} tasks are missing a description, a start URL, or both."})
    elif tasks["missingUrl"]:
        blockers.append({"level": "warning", "title": "Some tasks cannot run", "detail": f"{tasks['missingUrl']} tasks have no start URL."})
    if results["trajectories"] == 0:
        blockers.append({"level": "warning", "title": "End-to-end run not verified", "detail": "No trajectory result has been produced yet."})
    if git["available"] and git["commits"] == 0:
        blockers.append({"level": "info", "title": "No project snapshot", "detail": "The repository has no commits; create one after the first verified run."})

    next_steps = []
    if not phase1_checks.get("seeact-integration"):
        next_steps.append({"title": "Integrate the selected SeeAct baseline", "detail": "Pin SeeAct and add the project wrapper at src/baselines/seeact.py.", "command": "src/baselines/seeact.py"})
    if not phase1_checks.get("seeact-adapter"):
        next_steps.append({"title": "Build the SeeAct trajectory adapter", "detail": "Convert SeeAct steps into Online-Mind2Web v2 result.json and trajectory screenshots.", "command": "src/baselines/seeact_adapter.py"})
    if tasks["runnable"] == 0:
        next_steps.append({"title": "Repair task metadata", "detail": "Populate task descriptions and website URLs in data/task_list.json.", "command": "python3 scripts/run_single_task.py --list"})
    if phase1_checks.get("seeact-integration") and phase1_checks.get("seeact-adapter") and not phase1_checks.get("single-seeact-run"):
        next_steps.append({"title": "Verify one no-healing SeeAct task", "detail": "Run the selected baseline once and record the WebJudge pass/fail result.", "command": "python3 scripts/run_seeact_task.py --task-id <TASK_ID>"})
    if not (phase2_checks.get("evaluation-set") and phase2_checks.get("balanced-split")):
        next_steps.append({"title": "Create the balanced 90-task set", "detail": "Save 30 easy, 30 medium, and 30 hard unique tasks to data/evaluation_set.json.", "command": "data/evaluation_set.json"})
    elif not phase2_checks.get("pilot-set"):
        next_steps.append({"title": "Define the 5-task pilot", "detail": "Choose exactly 5 IDs from the fixed 90 and save them in execution order.", "command": "data/pilot_task_ids.json"})
    elif not (phase2_checks.get("pilot-trajectories") and phase2_checks.get("pilot-evaluations")):
        next_steps.append({"title": "Run the 5-task pilot", "detail": "Run and evaluate only the five selected pilot tasks.", "command": "python3 scripts/run_seeact_batch.py --task-ids-file data/pilot_task_ids.json --n 5 --resume"})
    elif not phase2_human.get("pilot-review"):
        next_steps.append({"title": "Inspect and sign off the pilot", "detail": "Review all five trajectories and judgments in Phase Verification before scaling up.", "command": "results/<pilot-task-id>/"})
    elif not (phase2_checks.get("baseline-90") and phase2_checks.get("evaluated-90")):
        next_steps.append({"title": "Run the complete 90-task baseline", "detail": "The pilot is approved; run the fixed evaluation set.", "command": "python3 scripts/run_seeact_batch.py --task-ids-file data/evaluation_set.json --n 90 --resume"})

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "overall": {"completed": done, "total": total, "percent": round(done / total * 100) if total else 0},
        "phases": phases,
        "tasks": tasks,
        "results": results,
        "git": git,
        "implementation": _implementation_health(),
        "blockers": blockers,
        "nextSteps": next_steps[:4],
        "verification": verification,
        "runControl": {"readiness": _run_readiness(), "state": dict(RUN_STATE)},
        "experimentalMethods": _experimental_methods(),
        "recoveryRules": _recovery_rules(),
        "researchOutline": _research_outline(),
    }


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DASHBOARD_DIR), **kwargs)

    def end_headers(self) -> None:
        # Dashboard HTML, CSS, and JS evolve together; stale assets break the run controls.
        if not urlparse(self.path).path.startswith("/artifacts/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(self, status: int, data: dict) -> None:
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/status":
            self._send_json(200, build_status())
            return
        if path == "/api/run-status":
            with RUN_LOCK:
                self._send_json(200, dict(RUN_STATE))
            return
        if path == "/api/runs":
            runs = _past_runs()
            self._send_json(200, {"runs": runs, "batches": _past_batches(runs)})
            return
        if path.startswith("/artifacts/results/"):
            requested = (PROJECT_ROOT / path.removeprefix("/artifacts/")).resolve()
            try:
                requested.relative_to((PROJECT_ROOT / "results").resolve())
            except ValueError:
                self.send_error(403)
                return
            if not requested.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(str(requested)))
            self.send_header("Content-Length", str(requested.stat().st_size))
            self.end_headers()
            with requested.open("rb") as handle:
                self.copyfile(handle, self.wfile)
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            body = json.loads(self.rfile.read(length))
            if path == "/api/human-check":
                phase = str(int(body["phase"]))
                check_id = str(body["checkId"])
                passed = body.get("passed") is True
                note = str(body.get("note", "")).strip()
                _save_human_review(phase, check_id, passed, note)
                self._send_json(200, {"saved": True})
                return
            if path == "/api/roadmap-check":
                _set_roadmap_item(int(body["phase"]), int(body["itemIndex"]), body.get("done") is True)
                self._send_json(200, {"saved": True})
                return
            if path == "/api/model-defaults":
                models = {key: str(body[key]) for key in ("agent", "judge", "classifier")}
                _save_model_defaults(models)
                self._send_json(200, {"saved": True, "models": models})
                return
            if path == "/api/start-run":
                self._send_json(202, _start_task_run(
                    agent=str(body.get("agent", "seeact")),
                    difficulty=str(body.get("difficulty", "all")),
                    count=body.get("count", 1),
                    resume=body.get("resume") is not False,
                    # Dashboard runs stop after Agent + WebJudge. Failure
                    # classification is an explicit, later batch action.
                    classify=False,
                    task_id=str(body["taskId"]) if body.get("taskId") else None,
                    task_ids=[str(item) for item in body["taskIds"]] if "taskIds" in body else None,
                    models={key: str(body["models"][key]) for key in ("agent", "judge", "classifier")} if "models" in body else None,
                    seed=str(body.get("seed", "42")),
                ))
                return
            if path == "/api/classify-run":
                run_id = str(body["runId"])
                task_dir = (PROJECT_ROOT / "results" / run_id).resolve()
                try:
                    task_dir.relative_to((PROJECT_ROOT / "results").resolve())
                except ValueError:
                    raise ValueError("Invalid run ID")
                from src.harness.failure_classifier import classify_failure
                readiness = _run_readiness()
                model = str(body.get("model") or _secret_value("FAILURE_CLASSIFIER_MODEL") or _secret_value("JUDGE_MODEL") or readiness["models"]["classifier"])
                if model not in {item["id"] for item in readiness["modelChoices"]}:
                    raise ValueError("Selected classification model is not supported by the configured provider")
                self._send_json(200, classify_failure(task_dir, model=model))
                return
            self._send_json(404, {"error": "Not found"})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})
        except Exception as error:
            self._send_json(500, {"error": f"{type(error).__name__}: {error}"})

    def log_message(self, fmt, *args):
        print(f"[dashboard] {self.address_string()} - {fmt % args}")


def main() -> None:
    # Browser Use requires Python 3.11+. If setup created the project virtual
    # environment, transparently use it even when macOS `python3` is still 3.9.
    venv_python = PROJECT_ROOT / ".venv" / "bin" / "python"
    if sys.version_info < (3, 11) and venv_python.exists() and os.environ.get("HARNESS_VENV_REEXEC") != "1":
        environment = os.environ.copy()
        environment["HARNESS_VENV_REEXEC"] = "1"
        os.execve(str(venv_python), [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]], environment)

    parser = argparse.ArgumentParser(description="Serve the project progress dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port to bind (default: 8080)")
    parser.add_argument("--open", action="store_true", help="Open the dashboard in your browser")
    args = parser.parse_args()

    if not DASHBOARD_DIR.exists():
        raise SystemExit(f"Dashboard assets not found: {DASHBOARD_DIR}")
    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    url = f"http://{args.host}:{args.port}"
    print(f"Project dashboard: {url}")
    print("Press Ctrl+C to stop.")
    if args.open:
        Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
