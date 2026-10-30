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
import shutil
import signal
import subprocess
import sys
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from uuid import uuid4
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread, Timer
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.healing.cause_recovery import RECOVERY_INSTRUCTIONS, RECOVERY_METHODS

DASHBOARD_DIR = PROJECT_ROOT / "dashboard"
README = PROJECT_ROOT / "README.md"
VERIFICATION_FILE = PROJECT_ROOT / "verification" / "phase_checks.json"
HUMAN_REVIEWS_FILE = PROJECT_ROOT / "verification" / "human_reviews.json"
RUN_LOCK = Lock()
STOP_EVENT = Event()
ACTIVE_PROCESSES: dict[str, subprocess.Popen] = {}
RUN_STATE = {
    "status": "idle", "taskId": None, "taskIds": [], "startedAt": None, "finishedAt": None,
    "returnCode": None, "output": [], "completedTasks": 0, "totalTasks": 0,
    "activeTaskIds": [], "workers": 5,
}
BATCHES_DIR = PROJECT_ROOT / "results" / "batches"
ORACLE_LABELS_FILE = PROJECT_ROOT / "data" / "oracle_labels_30.json"
ORACLE_GROUP = "experiment_30"
# Cause taxonomy a human oracle may assign (mirrors the classifier's 5 classes).
ORACLE_CAUSES = ("Environment", "Reasoning", "Grounding", "Insufficient Budget", "Task/Judge")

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


def _pi_codex_models() -> list[str]:
    """Return Codex subscription models exposed by the installed Pi CLI."""
    try:
        output = subprocess.run(["pi", "--list-models", "codex"], capture_output=True, text=True, timeout=15, check=True).stdout
        models = [line.split()[1] for line in output.splitlines() if line.startswith("openai-codex ") and len(line.split()) >= 2]
        if models:
            return models
    except (OSError, subprocess.SubprocessError):
        pass
    return ["gpt-5.6-sol"]


def _save_model_defaults(
    models: dict[str, str], classification_engine: str = "pi_jev", pi_classifier_model: str = "gpt-5.6-sol",
) -> None:
    readiness = _run_readiness()
    allowed = {item["id"] for item in readiness["modelChoices"]}
    required = {"agent", "judge", "classifier"}
    if set(models) != required or any(value not in allowed for value in models.values()):
        raise ValueError("Select a supported model for the agent, WebJudge, and classifier")
    if classification_engine not in {"pi", "jev", "pi_jev", "llm"}:
        raise ValueError("Unknown classification engine")
    if pi_classifier_model not in _pi_codex_models():
        raise ValueError("Select a Codex model available through the installed Pi CLI")
    env_path = PROJECT_ROOT / ".env"
    text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    updates = {
        "SEEACT_MODEL": models["agent"],
        "BROWSER_USE_MODEL": models["agent"],
        "AGENT_MODEL": models["agent"],
        "JUDGE_MODEL": models["judge"],
        "FAILURE_CLASSIFIER_MODEL": models["classifier"],
        "CLASSIFICATION_ENGINE": classification_engine,
        "JEV_MODEL": "typesafe/jev-1.13",
        "PI_CLASSIFIER_PROVIDER": "openai-codex",
        "PI_CLASSIFIER_MODEL": pi_classifier_model,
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
    available_task_ids = {task["taskId"] for task in tasks}
    human_failure_task_ids = [task_id for task_id in _human_failure_annotations() if task_id in available_task_ids]
    openrouter = bool(_secret_value("OPENROUTER_API_KEY")) or _secret_value("OPENAI_API_KEY").startswith("sk-or-")
    default_model = "openai/gpt-4o-mini" if openrouter else "gpt-4o-mini"
    shared_checks = [
        {"id": "credential", "label": "OpenAI-compatible API credential configured", "passed": _api_credential_compatible()},
        {"id": "browser", "label": "Playwright Chromium installed", "passed": _browser_installed()},
        {"id": "task", "label": "Fixed evaluation tasks available", "passed": bool(tasks)},
        {"id": "judge", "label": "WebJudge available", "passed": (PROJECT_ROOT / "src/harness/judge.py").exists()},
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
        "ready": harnesses["browser_use"]["ready"],
        "checks": harnesses["browser_use"]["checks"],
        "tasks": tasks,
        "humanFailureTaskIds": human_failure_task_ids,
        "harnesses": harnesses,
        "models": {
            "seeact": _secret_value("SEEACT_MODEL") or _secret_value("AGENT_MODEL") or default_model,
            "browser_use": _secret_value("BROWSER_USE_MODEL") or _secret_value("SEEACT_MODEL") or default_model,
            "judge": _secret_value("JUDGE_MODEL") or default_model,
            "classifier": _secret_value("FAILURE_CLASSIFIER_MODEL") or _secret_value("JUDGE_MODEL") or default_model,
        },
        "classificationEngine": _secret_value("CLASSIFICATION_ENGINE") or "pi_jev",
        "classificationEngines": [
            {"id": "pi", "label": "Pi coding-agent · Codex only (no JEV)", "available": bool(shutil.which("pi"))},
            {"id": "pi_jev", "label": "Pi coding-agent session + JEV 1.13", "available": bool(shutil.which("pi"))},
            {"id": "jev", "label": "TypeSafe JEV 1.13 · direct typed classifier", "available": True},
            {"id": "llm", "label": "Direct chat-model classifier", "available": True},
        ],
        "jevModel": "typesafe/jev-1.13",
        "jevInputPerMillion": 0.042,
        "piClassifierProvider": "openai-codex",
        "piClassifierModel": _secret_value("PI_CLASSIFIER_MODEL") or "gpt-5.6-sol",
        "piClassifierModels": _pi_codex_models(),
        "modelChoices": model_choices,
        "openRouterPricing": pricing,
        "tokenEstimates": TOKEN_ESTIMATES,
    }


def _model_price(pricing: dict, model: str) -> dict | None:
    models = pricing.get("models", {})
    return models.get(model) or models.get(f"openai/{model}")


def _estimate_run_cost(tasks: list[dict], models: dict[str, str], pricing: dict, *, retrospective: bool = False) -> dict | None:
    """Estimate Agent + WebJudge spend from task difficulty and a pricing snapshot."""
    components = {}
    for role, model_key in (("agent", "agent"), ("judge", "judge")):
        model = models.get(model_key, "")
        price = _model_price(pricing, model)
        if not price:
            return None
        low = high = 0.0
        for task in tasks:
            usage = TOKEN_ESTIMATES[role].get(task.get("difficulty"), TOKEN_ESTIMATES[role]["medium"])
            low += usage["input"][0] * price["promptPerToken"] + usage["output"][0] * price["completionPerToken"]
            high += usage["input"][1] * price["promptPerToken"] + usage["output"][1] * price["completionPerToken"]
        components[role] = {
            "model": model, "minimumUsd": low, "maximumUsd": high,
            "promptPerToken": price["promptPerToken"], "completionPerToken": price["completionPerToken"],
        }
    return {
        "kind": "estimated", "currency": "USD",
        "minimumUsd": components["agent"]["minimumUsd"] + components["judge"]["minimumUsd"],
        "maximumUsd": components["agent"]["maximumUsd"] + components["judge"]["maximumUsd"],
        "agent": components["agent"], "judge": components["judge"],
        "pricingSource": pricing.get("source"), "pricingFetchedAt": pricing.get("fetchedAt"),
        "estimatedAt": datetime.now(timezone.utc).isoformat(), "retrospective": retrospective,
        "note": "Estimate only; actual provider charges depend on tokens, screenshots, retries, and cache usage.",
    }


def _estimate_historical_runs_cost(runs: list[dict], pricing: dict) -> dict | None:
    estimates = []
    for run in runs:
        estimate = _estimate_run_cost(
            [{"difficulty": run.get("difficulty", "medium")}],
            {"agent": run.get("model", ""), "judge": run.get("judgeModel", "")},
            pricing, retrospective=True,
        )
        if not estimate:
            return None
        estimates.append(estimate)
    if not estimates:
        return None
    return {
        "kind": "estimated", "currency": "USD",
        "minimumUsd": sum(item["minimumUsd"] for item in estimates),
        "maximumUsd": sum(item["maximumUsd"] for item in estimates),
        "pricingSource": pricing.get("source"), "pricingFetchedAt": pricing.get("fetchedAt"),
        "estimatedAt": datetime.now(timezone.utc).isoformat(), "retrospective": True,
        "note": "Retrospective estimate only; original token usage and provider charges were not recorded.",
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


def _duration_seconds(started_at: str | None, finished_at: str | None = None) -> float | None:
    if not started_at:
        return None
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(finished_at.replace("Z", "+00:00")) if finished_at else datetime.now(timezone.utc)
        return max(0.0, (end - start).total_seconds())
    except (TypeError, ValueError):
        return None


def _save_batch(batch: dict) -> None:
    BATCHES_DIR.mkdir(parents=True, exist_ok=True)
    target = BATCHES_DIR / f"{batch['batchId']}.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(target)


def _task_checkpoint_mode(task_dir: Path, resume: bool) -> str:
    """Choose full execution, WebJudge-only recovery, or a completed checkpoint."""
    if not resume:
        return "run"
    result_exists = (task_dir / "result.json").exists()
    evaluation = _read_json(task_dir / "evaluation.json", {})
    if result_exists and str(evaluation.get("reasoning", "")).strip():
        return "skip"
    if result_exists:
        return "evaluate"
    return "run"


def _run_tasks_process(
    tasks: list[dict], agent: str = "browser_use", resume: bool = True,
    classify: bool = False, batch_id: str = "", models: dict[str, str] | None = None,
    workers: int = 5,
) -> None:
    """Run task checkpoints concurrently while keeping batch progress resumable."""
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

    def run_one(index: int, task: dict) -> tuple[int, bool]:
        if STOP_EVENT.is_set():
            return 0, True
        task_id = task["taskId"]
        task_dir = _result_dir(task_id, agent)
        evaluation_path = task_dir / "evaluation.json"
        checkpoint_mode = _task_checkpoint_mode(task_dir, resume)
        with RUN_LOCK:
            active = set(RUN_STATE.get("activeTaskIds", []))
            active.add(task_id)
            RUN_STATE["activeTaskIds"] = sorted(active)
            RUN_STATE["taskId"] = task_id
        _append_run_output(f"\n[worker · {index}/{len(tasks)}] {task['difficulty'].upper()} · {task_id}")
        if checkpoint_mode == "skip":
            _append_run_output(f"[{task_id}] Checkpoint complete; skipping Agent + WebJudge.")
            with RUN_LOCK:
                RUN_STATE["activeTaskIds"] = [item for item in RUN_STATE.get("activeTaskIds", []) if item != task_id]
            return_code = 0
        else:
            command = [
                sys.executable, "-u", str(PROJECT_ROOT / "scripts" / runner),
                "--task-id", task_id, "--task-file", str(PROJECT_ROOT / task["source"]),
            ]
            if checkpoint_mode == "evaluate":
                command.append("--eval-only")
                _append_run_output(f"[{task_id}] Agent trajectory exists but judge reasoning is missing; resuming at WebJudge checkpoint.")
            try:
                process = subprocess.Popen(
                    command, cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1, env=child_env, start_new_session=True,
                )
                with RUN_LOCK:
                    ACTIVE_PROCESSES[task_id] = process
                if STOP_EVENT.is_set():
                    os.killpg(process.pid, signal.SIGTERM)
                assert process.stdout is not None
                for line in process.stdout:
                    _append_run_output(f"[{task_id[:8]}] {line.rstrip()}")
                return_code = process.wait()
            except Exception as error:
                _append_run_output(f"[{task_id}] Dashboard runner error: {error}")
                return_code = -1
            finally:
                with RUN_LOCK:
                    ACTIVE_PROCESSES.pop(task_id, None)
                    RUN_STATE["activeTaskIds"] = [item for item in RUN_STATE.get("activeTaskIds", []) if item != task_id]
        stopped = STOP_EVENT.is_set()
        if return_code == 0 and classify and evaluation_path.exists() and not stopped:
            evaluation = _read_json(evaluation_path, {})
            classification_path = task_dir / "classification.json"
            if evaluation.get("pass") is False and not (resume and classification_path.exists()):
                classification = subprocess.run(
                    [sys.executable, "-u", str(PROJECT_ROOT / "scripts/classify_failure.py"), "--task-dir", str(task_dir)],
                    cwd=PROJECT_ROOT, capture_output=True, text=True, env=child_env,
                )
                if classification.returncode != 0:
                    _append_run_output(f"[{task_id}] Classification error: {classification.stderr.strip()}")
        return return_code, stopped

    failures = completed = 0
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="harness-worker") as executor:
        futures = [executor.submit(run_one, index, task) for index, task in enumerate(tasks, 1)]
        for future in as_completed(futures):
            try:
                return_code, stopped = future.result()
            except Exception as error:
                _append_run_output(f"Worker error: {error}")
                return_code, stopped = -1, STOP_EVENT.is_set()
            if not stopped:
                completed += 1
                failures += return_code != 0
            with RUN_LOCK:
                RUN_STATE["completedTasks"] = completed
            batch = _read_json(BATCHES_DIR / f"{batch_id}.json", {})
            if batch:
                batch["completedTasks"] = completed
                batch["updatedAt"] = datetime.now(timezone.utc).isoformat()
                _save_batch(batch)

    stopped = STOP_EVENT.is_set()
    checkpoint_completed = sum(_task_checkpoint_mode(_result_dir(task["taskId"], agent), True) == "skip" for task in tasks)
    final_status = "stopped" if stopped else "completed" if failures == 0 else "failed"
    finished_at = datetime.now(timezone.utc).isoformat()
    duration = _duration_seconds(_read_json(BATCHES_DIR / f"{batch_id}.json", {}).get("startedAt"), finished_at)
    _append_run_output(f"Batch {final_status} after {duration:.1f} seconds; {checkpoint_completed}/{len(tasks)} checkpoints complete.")
    with RUN_LOCK:
        ACTIVE_PROCESSES.clear()
        RUN_STATE.update({
            "status": final_status, "activeTaskIds": [], "completedTasks": checkpoint_completed,
            "returnCode": None if stopped else (0 if failures == 0 else 1), "finishedAt": finished_at,
        })
    batch = _read_json(BATCHES_DIR / f"{batch_id}.json", {})
    if batch:
        batch.update({
            "status": final_status, "completedTasks": checkpoint_completed,
            "finishedAt": finished_at, "updatedAt": finished_at,
            "durationSeconds": duration,
        })
        _save_batch(batch)


def _start_task_run(
    agent: str = "browser_use", difficulty: str = "all", count: int | str = 1,
    resume: bool = True, classify: bool = False, task_id: str | None = None,
    task_ids: list[str] | None = None, models: dict[str, str] | None = None,
    seed: str = "42", workers: int = 5, resumed_from: str | None = None,
) -> dict:
    # Condition 2 uses audited human labels. Dashboard runs must never create
    # or replace those labels with an LLM classification.
    classify = False
    if agent not in {"seeact", "browser_use"}:
        raise ValueError("Unknown agent; choose seeact or browser_use")
    seed = str(seed).strip()[:80] or "42"
    workers = int(workers)
    if workers < 1 or workers > 5:
        raise ValueError("Workers must be between 1 and 5")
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
    cost_estimate = _estimate_run_cost(tasks, selected_models, readiness["openRouterPricing"])
    batch = {
        "batchId": batch_id,
        "agent": agent,
        "difficulty": difficulty,
        "requestedCount": len(tasks),
        "selectionSeed": seed,
        "workers": workers,
        "resumedFrom": resumed_from,
        "taskIds": [item["taskId"] for item in tasks],
        "tasks": [{"taskId": item["taskId"], "difficulty": item["difficulty"], "description": item["description"]} for item in tasks],
        "resume": resume,
        "classifyFailures": classify,
        "models": selected_models,
        "costEstimate": cost_estimate,
        "status": "running",
        "completedTasks": 0,
        "totalTasks": len(tasks),
        "startedAt": started_at,
        "updatedAt": started_at,
        "finishedAt": None,
        "durationSeconds": 0,
    }
    with RUN_LOCK:
        if RUN_STATE["status"] in {"running", "stopping"}:
            raise ValueError("A baseline run is already in progress")
        STOP_EVENT.clear()
        _save_batch(batch)
        RUN_STATE.update({
            "status": "running", "batchId": batch_id, "taskId": tasks[0]["taskId"], "taskIds": [item["taskId"] for item in tasks], "agent": agent,
            "models": selected_models, "startedAt": started_at, "finishedAt": None,
            "returnCode": None, "completedTasks": 0, "totalTasks": len(tasks),
            "activeTaskIds": [], "workers": workers,
            "output": [
                f"Starting {agent} batch: {len(tasks)} task(s), difficulty={difficulty}, seed={seed}, resume={resume}, workers={workers}, label_source=human_review",
                f"Models: agent={selected_models['agent']} · WebJudge={selected_models['judge']} · failure label=audited human annotation",
                (
                    f"Recorded Agent + WebJudge cost estimate: ${cost_estimate['minimumUsd']:.4f}–${cost_estimate['maximumUsd']:.4f} USD"
                    if cost_estimate else "Cost estimate unavailable because live model pricing could not be resolved."
                ),
            ],
        })
    Thread(target=_run_tasks_process, args=(tasks, agent, resume, classify, batch_id, selected_models, workers), daemon=True).start()
    return dict(RUN_STATE)


def _stop_task_run() -> dict:
    with RUN_LOCK:
        if RUN_STATE["status"] != "running":
            raise ValueError("No run is currently active")
        STOP_EVENT.set()
        RUN_STATE["status"] = "stopping"
        processes = list(ACTIVE_PROCESSES.values())
    _append_run_output("Stop requested; terminating active workers and preserving completed checkpoints…")
    for process in processes:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except OSError:
            try:
                process.terminate()
            except OSError:
                pass
    return dict(RUN_STATE)


def _resume_task_batch(batch_id: str, workers: int = 5) -> dict:
    batch = _read_json(BATCHES_DIR / f"{Path(batch_id).name}.json", {})
    if not batch or batch.get("batchId") != batch_id:
        raise ValueError("Run batch not found")
    return _start_task_run(
        agent=batch.get("agent", "browser_use"), task_ids=list(batch.get("taskIds", [])),
        models=batch.get("models"), seed=str(batch.get("selectionSeed", "42")),
        resume=True, classify=False, workers=workers, resumed_from=batch_id,
    )


def _past_runs() -> list[dict]:
    runs = []
    results_root = PROJECT_ROOT / "results"
    difficulty_by_id = {task["taskId"]: task["difficulty"] for task in _runnable_tasks()}
    human_annotations = _human_failure_annotations()
    result_paths = list(results_root.glob("*/result.json")) + list(results_root.glob("*/*/result.json"))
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
            som_name = step.get("som_screenshot") if isinstance(step, dict) else None
            som_url = (
                f"/artifacts/results/{task_id}/trajectory_som/{som_name}"
                if som_name and (result_path.parent / "trajectory_som" / som_name).exists() else None
            )
            prior_name = history[index - 1].get("screenshot") if index > 0 and isinstance(history[index - 1], dict) else name
            observed_url = (
                f"/artifacts/results/{task_id}/trajectory/{prior_name}"
                if prior_name and (result_path.parent / "trajectory" / prior_name).exists() else screenshot_url
            )
            step_number = step.get("step", index) if isinstance(step, dict) else index
            calls_for_step = [call for call in model_calls if call.get("step") == step_number]
            dom_elements = list(step.get("dom_elements", [])) if isinstance(step, dict) and isinstance(step.get("dom_elements"), list) else []
            grounding_value = step.get("grounding") if isinstance(step, dict) else None
            try:
                grounding_items = json.loads(grounding_value) if isinstance(grounding_value, str) else grounding_value
            except json.JSONDecodeError:
                grounding_items = []
            for grounded in grounding_items if isinstance(grounding_items, list) else []:
                bounds = grounded.get("bounds") if isinstance(grounded, dict) else None
                if not isinstance(bounds, dict) or not all(isinstance(bounds.get(key), (int, float)) for key in ("x", "y", "width", "height")):
                    continue
                dom_elements.append({
                    "bounds": {key: bounds[key] for key in ("x", "y", "width", "height")},
                    "tag": grounded.get("node_name", ""),
                    "accessibleName": grounded.get("ax_name", ""),
                    "attributes": grounded.get("attributes", {}),
                    "backendNodeId": grounded.get("backend_node_id"),
                    "xpath": grounded.get("x_path", ""),
                })
            step_details.append({
                "step": step_number,
                "url": step.get("url", "") if isinstance(step, dict) else "",
                "observedScreenshot": observed_url,
                "resultScreenshot": screenshot_url,
                "somScreenshot": som_url,
                "somElementCount": step.get("som_element_count", 0) if isinstance(step, dict) else 0,
                "previousActions": list(previous_actions),
                "thought": step.get("thought") if isinstance(step, dict) else None,
                "grounding": step.get("grounding") if isinstance(step, dict) else None,
                "domElements": dom_elements,
                "requestedAction": step.get("raw_action") if isinstance(step, dict) else None,
                "requestedValue": step.get("raw_value") if isinstance(step, dict) else None,
                "executedAction": step.get("action", "") if isinstance(step, dict) else "",
                "actionStatus": step.get("action_status") if isinstance(step, dict) else None,
                "modelCalls": calls_for_step,
            })
            if isinstance(step, dict):
                previous_actions.append(step.get("action", ""))
        passed = evaluation.get("pass") if isinstance(evaluation.get("pass"), bool) else None
        benchmark_task_id = result.get("task_id", result_path.parent.name)
        is_recovery_run = task_id.startswith(("recovery_pilot/", "recovery_reasoning_v2/", "recovery_reasoning_30_steps/", "recovery_reasoning_50_steps/"))
        human_annotation = human_annotations.get(benchmark_task_id) if (
            (passed is False or is_recovery_run)
            and str(result.get("agent", result.get("agent_name", ""))).lower() == "browser_use"
        ) else None
        runs.append({
            "taskId": task_id, "task": result.get("task", ""), "steps": len(history),
            "benchmarkTaskId": benchmark_task_id,
            "difficulty": difficulty_by_id.get(benchmark_task_id, "unknown"),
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
            "judgeKeyPoints": evaluation.get("key_points", ""),
            "agentFinalAnswer": result.get("agent_final_answer", result.get("final_answer", "")),
            "classification": classification or None,
            "humanAnnotation": human_annotation,
        })
    return sorted(runs, key=lambda item: item["updatedAt"], reverse=True)


def _normalize_failure_label(value: object) -> str:
    label = str(value or "").strip()
    if label.lower().startswith("task/judge"):
        return "Task/Judge"
    return next((item for item in ("Environment", "Reasoning", "Grounding") if item.lower() == label.lower()), label)


def _human_failure_annotations() -> dict[str, dict]:
    """Load the reviewed Browser Use failures without modifying the workbook."""
    path = PROJECT_ROOT / "data" / "annotations" / "all_40_failures.xlsx"
    if not path.exists():
        return {}
    try:
        from openpyxl import load_workbook
        workbook = load_workbook(path, data_only=True, read_only=True)
        worksheet = workbook["40 Failure Cases"] if "40 Failure Cases" in workbook.sheetnames else workbook.active
        rows = worksheet.iter_rows(values_only=True)
        headers = [str(value or "").strip() for value in next(rows)]
        annotations = {}
        for values in rows:
            record = dict(zip(headers, values))
            task_id = str(record.get("Task ID") or "").strip()
            human_label = _normalize_failure_label(record.get("Human Label"))
            if not task_id or not human_label:
                continue
            annotations[task_id] = {
                "originalLabel": _normalize_failure_label(record.get("Original Label")),
                "originalLabelRaw": str(record.get("Original Label") or "").strip(),
                "humanLabel": human_label,
                "rootCause": str(record.get("Root Cause (Human)") or record.get("Root Cause") or "").strip(),
                "failureStep": str(record.get("Failure Step") or "").strip(),
                "evidence": str(record.get("Evidence") or "").strip(),
                "recovery": str(record.get("Recovery") or "").strip(),
                "source": "data/annotations/all_40_failures.xlsx",
            }
        workbook.close()
        return annotations
    except (ImportError, OSError, KeyError, StopIteration, ValueError):
        return {}


def _past_batches(runs: list[dict]) -> list[dict]:
    """Group task artifacts by dashboard launch while retaining legacy runs."""
    run_by_id = {run["taskId"]: run for run in runs}
    batches = []
    referenced = set()
    for path in BATCHES_DIR.glob("*.json") if BATCHES_DIR.exists() else []:
        batch = _read_json(path, {})
        if not isinstance(batch, dict) or not batch.get("batchId"):
            continue
        batch_changed = False
        if not batch.get("costEstimate") and batch.get("models") and batch.get("tasks"):
            estimate = _estimate_run_cost(batch["tasks"], batch["models"], _openrouter_pricing(), retrospective=True)
            if estimate:
                batch["costEstimate"] = estimate
                batch_changed = True
        if batch.get("durationSeconds") is None and batch.get("finishedAt"):
            batch["durationSeconds"] = _duration_seconds(batch.get("startedAt"), batch.get("finishedAt"))
            batch_changed = True
        if batch_changed:
            _save_batch(batch)
        if batch.get("status") in {"running", "stopping"}:
            batch["durationSeconds"] = _duration_seconds(batch.get("startedAt"))
        artifact_group = str(batch.get("artifactGroup") or ("browser_use" if batch.get("agent") == "browser_use" else ""))
        prefix = f"{artifact_group}/" if artifact_group else ""
        run_ids = [prefix + task_id for task_id in batch.get("taskIds", [])]
        referenced.update(run_ids)
        available = [run_by_id[run_id] for run_id in run_ids if run_id in run_by_id]
        batch["runIds"] = run_ids
        batch["orphaned"] = batch.get("status") in {"running", "stopping"} and not (
            RUN_STATE.get("status") in {"running", "stopping"} and RUN_STATE.get("batchId") == batch.get("batchId")
        )
        batch["availableTasks"] = len(available)
        batch["passedTasks"] = sum(run.get("passed") is True for run in available)
        batch["failedTasks"] = sum(run.get("passed") is False for run in available)
        batch["classifiedFailures"] = sum(bool(run.get("classification")) for run in available)
        batches.append(batch)

    selected_tasks = _read_json(PROJECT_ROOT / "data" / "evaluation_set.json", [])
    selected_ids = [
        f"browser_use/{item['task_id']}"
        for item in selected_tasks
        if isinstance(item, dict) and item.get("task_id")
    ] if isinstance(selected_tasks, list) else []
    selected_available = [run_by_id[run_id] for run_id in selected_ids if run_id in run_by_id]
    if selected_ids:
        referenced.update(selected_ids)
        dates = [run["updatedAt"] for run in selected_available]
        evaluated = sum(run.get("evaluated") is True for run in selected_available)
        batches.append({
            "batchId": "current-evaluation-set",
            "label": "Current evaluation set · 91 tasks",
            "agent": "browser_use",
            "difficulty": "30 easy · 30 medium · 31 hard",
            "status": "completed" if len(selected_available) == len(selected_ids) and evaluated == len(selected_ids) else "incomplete",
            "runIds": selected_ids,
            "totalTasks": len(selected_ids),
            "completedTasks": len(selected_available),
            "availableTasks": len(selected_available),
            "passedTasks": sum(run.get("passed") is True for run in selected_available),
            "failedTasks": sum(run.get("passed") is False for run in selected_available),
            "classifiedFailures": sum(bool(run.get("classification")) for run in selected_available),
            "costEstimate": _estimate_historical_runs_cost(selected_available, _openrouter_pricing()),
            "startedAt": min(dates) if dates else "",
            "updatedAt": max(dates) if dates else "",
            "finishedAt": max(dates) if dates else "",
            "durationSeconds": 0,
            "virtual": True,
        })

    pilot = _recovery_pilot()
    pilot_run_ids = [f"recovery_pilot/{item['taskId']}" for item in pilot.get("tasks", [])]
    pilot_available = [run_by_id[run_id] for run_id in pilot_run_ids if run_id in run_by_id]
    if pilot_run_ids:
        referenced.update(pilot_run_ids)
        dates = [run["updatedAt"] for run in pilot_available]
        records = _read_json(PROJECT_ROOT / "experiments" / "recovery_pilot_20_results.json", {}).get("records", [])
        started = min((item.get("started_at", "") for item in records), default="")
        finished = max((item.get("finished_at", "") for item in records), default="")
        batches.append({
            "batchId": "recovery-pilot-20",
            "label": "Cause-aware recovery pilot · 20 paired tasks",
            "agent": "browser_use",
            "difficulty": "four causes · five each",
            "status": "completed" if len(pilot_available) == 20 else "incomplete",
            "runIds": pilot_run_ids,
            "totalTasks": 20,
            "completedTasks": len(pilot_available),
            "availableTasks": len(pilot_available),
            "passedTasks": sum(run.get("passed") is True for run in pilot_available),
            "failedTasks": sum(run.get("passed") is False for run in pilot_available),
            "classifiedFailures": 0,
            "selectionSeed": "42",
            "workers": 5,
            "startedAt": started or (min(dates) if dates else ""),
            "updatedAt": finished or (max(dates) if dates else ""),
            "finishedAt": finished or (max(dates) if dates else ""),
            "durationSeconds": _duration_seconds(started, finished) if started and finished else 0,
            "recoveryPilot": True,
        })

    reasoning_v2_summary = _read_json(PROJECT_ROOT / "experiments" / "recovery_reasoning_v2_results.json", {})
    reasoning_v2_ids = [f"recovery_reasoning_v2/{item.get('task_id')}" for item in reasoning_v2_summary.get("records", [])]
    reasoning_v2_available = [run_by_id[run_id] for run_id in reasoning_v2_ids if run_id in run_by_id]
    if reasoning_v2_ids:
        referenced.update(reasoning_v2_ids)
        records = reasoning_v2_summary.get("records", [])
        started = min((item.get("started_at", "") for item in records), default="")
        finished = max((item.get("finished_at", "") for item in records), default="")
        batches.append({
            "batchId": "reasoning-recovery-v2",
            "label": "Reasoning recovery v2 · mechanical checklist",
            "agent": "browser_use",
            "difficulty": "paired five-task comparison",
            "status": "completed" if len(reasoning_v2_available) == 5 else "incomplete",
            "runIds": reasoning_v2_ids,
            "totalTasks": 5,
            "completedTasks": len(reasoning_v2_available),
            "availableTasks": len(reasoning_v2_available),
            "passedTasks": sum(run.get("passed") is True for run in reasoning_v2_available),
            "failedTasks": sum(run.get("passed") is False for run in reasoning_v2_available),
            "classifiedFailures": 0,
            "selectionSeed": "42",
            "workers": 5,
            "startedAt": started,
            "updatedAt": finished,
            "finishedAt": finished,
            "durationSeconds": _duration_seconds(started, finished) if started and finished else 0,
            "recoveryPilot": True,
            "recoveryVersion": "reasoning-v2-mechanical-checklist",
        })

    reasoning_30_summary = _read_json(PROJECT_ROOT / "experiments" / "recovery_reasoning_30_steps_results.json", {})
    reasoning_30_ids = [f"recovery_reasoning_30_steps/{item.get('task_id')}" for item in reasoning_30_summary.get("records", [])]
    reasoning_30_available = [run_by_id[run_id] for run_id in reasoning_30_ids if run_id in run_by_id]
    if reasoning_30_ids:
        referenced.update(reasoning_30_ids)
        records = reasoning_30_summary.get("records", [])
        started = min((item.get("started_at", "") for item in records), default="")
        finished = max((item.get("finished_at", "") for item in records), default="")
        batches.append({
            "batchId": "reasoning-recovery-30-steps",
            "label": "Reasoning Method 1 · 30-step budget",
            "agent": "browser_use",
            "difficulty": "paired five-task budget comparison",
            "status": "completed" if len(reasoning_30_available) == 5 else "incomplete",
            "runIds": reasoning_30_ids,
            "totalTasks": 5,
            "completedTasks": len(reasoning_30_available),
            "availableTasks": len(reasoning_30_available),
            "passedTasks": sum(run.get("passed") is True for run in reasoning_30_available),
            "failedTasks": sum(run.get("passed") is False for run in reasoning_30_available),
            "classifiedFailures": 0,
            "selectionSeed": "42",
            "workers": 5,
            "startedAt": started,
            "updatedAt": finished,
            "finishedAt": finished,
            "durationSeconds": _duration_seconds(started, finished) if started and finished else 0,
            "recoveryPilot": True,
            "recoveryVersion": "reasoning-v1-prompt-only-30-steps",
        })

    reasoning_50_summary = _read_json(PROJECT_ROOT / "experiments" / "recovery_reasoning_50_steps_results.json", {})
    reasoning_50_ids = [f"recovery_reasoning_50_steps/{item.get('task_id')}" for item in reasoning_50_summary.get("records", [])]
    reasoning_50_available = [run_by_id[run_id] for run_id in reasoning_50_ids if run_id in run_by_id]
    if reasoning_50_ids:
        referenced.update(reasoning_50_ids)
        records = reasoning_50_summary.get("records", [])
        started = min((item.get("started_at", "") for item in records), default="")
        finished = max((item.get("finished_at", "") for item in records), default="")
        total = reasoning_50_summary.get("selected", len(reasoning_50_ids))
        batches.append({
            "batchId": "reasoning-recovery-50-steps",
            "label": "Reasoning Method 1 · 50-step follow-up",
            "agent": "browser_use",
            "difficulty": "failed 30-step cases only",
            "status": "provider-blocked" if reasoning_50_summary.get("provider_blocked") == total else "completed",
            "runIds": reasoning_50_ids,
            "totalTasks": total,
            "completedTasks": reasoning_50_summary.get("scoreable", 0),
            "availableTasks": len(reasoning_50_available),
            "passedTasks": sum(run.get("passed") is True for run in reasoning_50_available),
            "failedTasks": sum(run.get("passed") is False for run in reasoning_50_available),
            "classifiedFailures": 0,
            "selectionSeed": "30-step failures",
            "workers": 2,
            "startedAt": started,
            "updatedAt": finished,
            "finishedAt": finished,
            "durationSeconds": _duration_seconds(started, finished) if started and finished else 0,
            "recoveryPilot": True,
            "recoveryVersion": "reasoning-v1-prompt-only-50-steps",
            "providerBlocked": reasoning_50_summary.get("provider_blocked", 0),
        })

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
            "costEstimate": _estimate_historical_runs_cost([run_by_id[run_id] for run_id in legacy_ids], _openrouter_pricing()),
            "startedAt": min(dates),
            "updatedAt": max(dates),
            "finishedAt": max(dates),
            "durationSeconds": _duration_seconds(min(dates), max(dates)),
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
    result_dirs = list((PROJECT_ROOT / "results" / "browser_use").glob("*/result.json"))
    evaluation_files = list((PROJECT_ROOT / "results" / "browser_use").glob("*/evaluation.json"))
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
    browser_use_ids = {
        path.parent.name for path in result_dirs
        if str(_read_json(path, {}).get("agent", _read_json(path, {}).get("agent_name", ""))).lower() == "browser_use"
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
            str(result_data.get("agent", "")).lower() == "browser_use",
            result_data.get("agent_version") == "0.13.11",
            result_data.get("condition") == "browser_use_no_healing",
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
    human_annotations = _human_failure_annotations()
    check_values = {
        "single-browser-use-run": bool(phase1_runs),
        "browser-use-integration": all([
            (PROJECT_ROOT / "src" / "baselines" / "browser_use.py").exists(),
            (PROJECT_ROOT / "scripts" / "run_browser_use_task.py").exists(),
            "0.13.11" in (PROJECT_ROOT / "src" / "baselines" / "browser_use_adapter.py").read_text(errors="ignore"),
        ]),
        "browser-use-adapter": all([
            (PROJECT_ROOT / "src" / "baselines" / "browser_use_adapter.py").exists(),
            (PROJECT_ROOT / "tests" / "test_browser_use_adapter.py").exists(),
            "online-mind2web-v2" in (PROJECT_ROOT / "src" / "baselines" / "browser_use_adapter.py").read_text(errors="ignore"),
        ]),
        "foundation-files": all(path.exists() and path.stat().st_size > 0 for path in core_files),
        "python-syntax": syntax_ok,
        "task-metadata": tasks["runnable"] > 0,
        "single-trajectory": trajectory_ok,
        "single-evaluation": results["evaluated"] > 0,
        "evaluation-set": len(evaluation_ids) == 91 and len(set(evaluation_ids)) == 91,
        "balanced-split": split["easy"] == 30 and split["medium"] == 30 and split["hard"] == 31,
        "pilot-set": len(pilot_ids) == 5 and len(set(pilot_ids)) == 5 and set(pilot_ids).issubset(evaluation_ids),
        "pilot-trajectories": len(pilot_ids) == 5 and set(pilot_ids).issubset(trajectory_ids & browser_use_ids),
        "pilot-evaluations": len(pilot_ids) == 5 and set(pilot_ids).issubset(evaluated_ids) and set(pilot_ids).issubset(browser_use_ids),
        "baseline-90": len(evaluation_ids) == 91 and set(evaluation_ids).issubset(trajectory_ids & browser_use_ids),
        "evaluated-90": len(evaluation_ids) == 91 and set(evaluation_ids).issubset(evaluated_ids) and set(evaluation_ids).issubset(browser_use_ids),
        "classifications": len(human_annotations) == 40 and all(item.get("humanLabel") for item in human_annotations.values()),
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
        "browser-use-integration": [
            {"label": "VERSION", "value": "Browser Use 0.13.11"},
            {"label": "WRAPPER", "value": "src/baselines/browser_use.py"},
            {"label": "RUNNER", "value": "scripts/run_browser_use_task.py"},
        ],
        "browser-use-adapter": [
            {"label": "SCHEMA", "value": "online-mind2web-v2"},
            {"label": "ADAPTER", "value": "src/baselines/browser_use_adapter.py"},
            {"label": "TESTS", "value": "tests/test_browser_use_adapter.py"},
        ],
        "single-browser-use-run": [],
    }
    if phase1_runs:
        run = phase1_runs[0]
        task_id = run["task_id"]
        phase1_evidence["single-browser-use-run"] = [
            {"label": "TASK", "value": run["task"] or task_id},
            {"label": "TASK ID", "value": task_id},
            {"label": "CONDITION", "value": "browser_use_no_healing · healing=false"},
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
                "summary": "Phase 1 verifies the execution pipeline, not whether Browser Use succeeds at the task.",
                "criteria": [
                    {"label": "Pinned Browser Use launched", "passed": bool(check_values["browser-use-integration"])},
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
                    "Run one Browser Use task and obtain a WebJudge outcome to complete this rubric."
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
            "id": "baseline", "name": "Browser Use · No Healing", "role": "CONTROL", "status": "selected",
            "model": "Pinned Browser Use 0.13.11 configuration", "automation": "Browser Use agent",
            "strategy": "Original Browser Use policy; one frozen no-healing run", "repair": "None",
            "description": "Browser Use is the selected baseline. Its version, prompts, model, browser settings, and action budget stay fixed, and the harness records the original outcome without recovery.",
            "measures": "The pass rate and failure distribution before any harness-level intervention.",
        },
        {
            "id": "heuristic", "name": "Cause-Aware Deterministic Recovery", "role": "COMPARISON A", "status": "implemented",
            "model": "Same frozen Browser Use baseline", "automation": "Browser Use + bounded recovery rules",
            "strategy": "Read audited human label → apply matching response → enforce stop rule", "repair": "Deterministic; no classifier or repair-model call",
            "description": "Uses the reviewed Human Label in data/annotations/all_40_failures.xlsx and applies the corresponding bounded response from the recovery policy. The balanced 20-task pilot is complete.",
            "measures": "Recovery success and regressions by human-labeled failure cause without classifier or repair-model cost.",
        },
        {
            "id": "llm", "name": "LLM-Assisted Meta-Harness", "role": "COMPARISON B", "status": "wip",
            "model": "Browser Use + deterministic recovery + Claude", "automation": "Separate validated meta-harness",
            "strategy": "Run deterministic recovery first → diagnose remaining failure → propose harness fix → validate → retry", "repair": "Harness-level repair; work in progress",
            "description": "Implements comparison A first. If it cannot recover, a separate meta-harness uses trajectory and failure evidence to try to repair the web-agent harness so Browser Use can complete the task better.",
            "measures": "Additional repairs, abstentions, regressions, token/API cost, and which harness changes generalize.",
        },
    ]


def _recovery_rules() -> list[dict]:
    presentation = {
        "Environment": ("Timeout, access denied, CAPTCHA", "environment"),
        "Reasoning": ("Missed requirement, loop, premature stop", "reasoning"),
        "Grounding": ("Wrong target or unverified UI state", "grounding"),
        "Insufficient Budget": ("Baseline action budget exhausted", "budget"),
        "Task/Judge": ("Ambiguous, impossible, stale, or misjudged", "judge"),
        "Success!": ("Human-confirmed success; judge disagreement", "success"),
        "Successed": ("Human-confirmed success; judge disagreement", "success"),
    }
    return [
        {
            "cause": cause,
            "signal": presentation[cause][0],
            "tone": presentation[cause][1],
            "rule": RECOVERY_INSTRUCTIONS[cause],
            "summary": method["summary"],
            "steps": list(method["steps"]),
            "stop": method["stop"],
        }
        for cause, method in RECOVERY_METHODS.items()
    ]


def _recovery_91() -> dict:
    """Return readiness and recorded outcomes for the current recovery cohort."""
    cohort = _read_json(PROJECT_ROOT / "data" / "recovery_91.json", {})
    tasks = []
    for selected in cohort.get("tasks", []):
        task_id = selected.get("task_id", "")
        candidate_directories = [
            PROJECT_ROOT / "results" / "recovery_current_20" / task_id,
            PROJECT_ROOT / "results" / "recovery_91" / task_id,
        ]
        directory = next((candidate for candidate in candidate_directories if (candidate / "recovery.json").exists()), candidate_directories[-1])
        recovery = _read_json(directory / "recovery.json", {})
        evaluation = _read_json(directory / "evaluation.json", {})
        completed = bool(recovery)
        tasks.append({
            **selected,
            "completed": completed,
            "recovered": recovery.get("recovered") if completed else None,
            "validForEffectiveness": recovery.get("valid_for_effectiveness") if completed else None,
            "recoveryVariant": recovery.get("recovery_variant") if completed else None,
            "stopReason": recovery.get("stop_reason", "pending"),
            "recoveryPass": recovery.get("recovery_pass") if completed else None,
            "reasoning": evaluation.get("reasoning", ""),
            "artifact": str(directory.relative_to(PROJECT_ROOT)) if completed else "",
            "runId": directory.relative_to(PROJECT_ROOT / "results").as_posix() if completed else "",
        })
    completed = sum(task["completed"] for task in tasks)
    recovered = sum(task["recovered"] is True for task in tasks)
    cause_results: dict[str, dict[str, int]] = {}
    for task in tasks:
        bucket = cause_results.setdefault(
            str(task.get("cause", "Unknown")),
            {"selected": 0, "completed": 0, "scoreable": 0, "recovered": 0, "excluded": 0},
        )
        bucket["selected"] += 1
        if task["completed"]:
            bucket["completed"] += 1
            if task.get("validForEffectiveness") is False:
                bucket["excluded"] += 1
            else:
                bucket["scoreable"] += 1
                if task["recovered"] is True:
                    bucket["recovered"] += 1
    return {
        "name": cohort.get("name", "Amended 91-task recovery cohort"),
        "selectedTasks": cohort.get("selected_tasks", 91),
        "baselinePasses": cohort.get("baseline_passes", 0),
        "baselineFailures": cohort.get("baseline_failures", len(tasks)),
        "recoverableTasks": len(tasks),
        "completed": completed,
        "recovered": recovered,
        "notRecovered": sum(task["completed"] and task["recovered"] is False for task in tasks),
        "pending": len(tasks) - completed,
        "causeCounts": cohort.get("cause_counts", {}),
        "causeResults": cause_results,
        "modeCounts": cohort.get("mode_counts", {}),
        "excluded": cohort.get("excluded", []),
        "rules": _recovery_rules(),
        "tasks": tasks,
    }


def _pipeline_report(ours_records: list, naive_records: list, classification: dict,
                     name: str, classifier: dict | None = None,
                     oracle_records: list | None = None) -> dict:
    """Build the baseline / naive / ours (+ optional gold-label oracle) payload.

    Counts are computed from the per-task records so this works for a single
    group or for records merged across groups (e.g. the combined 50-task set).
    """
    n = len(ours_records)
    naive_by_id = {r.get("task_id"): r for r in naive_records}
    oracle_by_id = {r.get("task_id"): r for r in (oracle_records or [])}

    def rate(passed: int) -> float:
        return round(passed / n, 3) if n else 0.0

    baseline_pass = sum(1 for r in ours_records if r.get("baseline_pass"))
    our_pass = sum(1 for r in ours_records if r.get("final_pass"))
    naive_pass = sum(1 for r in naive_records if r.get("final_pass"))
    our_recovered = sum(1 for r in ours_records if r.get("recovered") is True)
    our_attempts = sum(1 for r in ours_records if r.get("recovery_applied"))
    naive_recovered = sum(1 for r in naive_records if r.get("recovered") is True)
    naive_attempts = sum(1 for r in naive_records if r.get("recovery_applied"))

    conditions = [
        {"key": "baseline", "label": "Baseline (single run)",
         "passed": baseline_pass, "rate": rate(baseline_pass), "recovered": None, "attempts": None},
        {"key": "naive", "label": "Random retry (blind rerun)",
         "passed": naive_pass, "rate": rate(naive_pass),
         "recovered": naive_recovered, "attempts": naive_attempts},
        {"key": "ours", "label": "Our Method (classify + recovery)",
         "passed": our_pass, "rate": rate(our_pass),
         "recovered": our_recovered, "attempts": our_attempts},
    ]
    if oracle_records:
        # Oracle = same recovery, but the cause comes from gold human labels.
        oracle_pass = sum(1 for r in oracle_records if r.get("final_pass"))
        conditions.append({
            "key": "oracle", "label": "Our Method + Gold labels (oracle)",
            "passed": oracle_pass, "rate": rate(oracle_pass),
            "recovered": sum(1 for r in oracle_records if r.get("recovered") is True),
            "attempts": sum(1 for r in oracle_records if r.get("recovery_applied"))})

    ours_rec = {r["task_id"] for r in ours_records if r.get("recovered") is True}
    naive_rec = {tid for tid, r in naive_by_id.items() if r.get("recovered") is True}

    by_cause: dict[str, dict[str, int]] = {}
    for r in ours_records:
        if not r.get("recovery_applied"):
            continue
        cause = r.get("predicted_cause") or "—"
        bucket = by_cause.setdefault(cause, {"attempted": 0, "recovered": 0})
        bucket["attempted"] += 1
        bucket["recovered"] += int(r.get("recovered") is True)

    tasks = []
    for r in ours_records:
        tid = r.get("task_id")
        tasks.append({
            "taskId": tid,
            "difficulty": r.get("difficulty"),
            "task": r.get("task", ""),
            "baselinePass": r.get("baseline_pass"),
            "naivePass": naive_by_id.get(tid, {}).get("final_pass"),
            "ourPass": r.get("final_pass"),
            "oraclePass": oracle_by_id.get(tid, {}).get("final_pass") if oracle_records else None,
            "predictedCause": r.get("predicted_cause"),
            "goldCause": oracle_by_id.get(tid, {}).get("human_cause") if oracle_records else None,
            "outcome": r.get("outcome"),
        })

    return {
        "name": name,
        "nTasks": n,
        "classifier": classifier or {},
        "conditions": conditions,
        "decomposition": {
            "retryPoints": rate(naive_pass) - rate(baseline_pass),
            "guidancePoints": rate(our_pass) - rate(naive_pass),
            "totalPoints": rate(our_pass) - rate(baseline_pass),
        },
        "overlap": {
            "both": len(ours_rec & naive_rec),
            "onlyOurs": len(ours_rec - naive_rec),
            "onlyNaive": len(naive_rec - ours_rec),
        },
        "recoveryByCause": by_cause,
        "classifierAccuracy": {
            "model": classification.get("model"),
            "nScored": classification.get("n_scored"),
            "correct": classification.get("n_correct"),
            "accuracy": classification.get("accuracy"),
            "perClassRecall": classification.get("per_class_recall", {}),
        },
        "oracle": _oracle_vs_ours(ours_records, oracle_records) if oracle_records else None,
        "tasks": tasks,
    }


def _oracle_vs_ours(ours_records: list, oracle_records: list) -> dict:
    """Compare gold-label recovery to the classifier-routed recovery."""
    oracle_by_id = {r.get("task_id"): r for r in oracle_records}
    ours_rec = {r["task_id"] for r in ours_records if r.get("recovered") is True}
    oracle_rec = {tid for tid, r in oracle_by_id.items() if r.get("recovered") is True}
    n = len(ours_records)
    our_pass = sum(1 for r in ours_records if r.get("final_pass"))
    oracle_pass = sum(1 for r in oracle_records if r.get("final_pass"))
    return {
        "oraclePass": oracle_pass,
        "ourPass": our_pass,
        "costTasks": oracle_pass - our_pass,
        "costPoints": round((oracle_pass - our_pass) / n, 3) if n else 0.0,
        "recoveredBoth": len(ours_rec & oracle_rec),
        "onlyOracle": len(oracle_rec - ours_rec),
        "onlyOurs": len(ours_rec - oracle_rec),
    }


def _pipeline_experiment() -> dict:
    """Baseline vs. Random-retry vs. Our-Method on the first held-out 30 tasks."""
    group = PROJECT_ROOT / "results" / "experiment_30"
    ours = _read_json(group / "experiment_summary.json", {})
    naive = _read_json(group / "experiment_summary_naive.json", {})
    classification = _read_json(PROJECT_ROOT / "experiments" / "classification_cohort.json", {})
    return _pipeline_report(
        ours.get("records", []), naive.get("records", []), classification,
        name="Baseline vs. Our Method — held-out OMW (30 tasks)",
        classifier=ours.get("classifier", {}))


def _pipeline_experiment_50() -> dict:
    """Combined 50-task set: the first 30 (experiment_30) + 20 more (experiment_50)."""
    exp30 = PROJECT_ROOT / "results" / "experiment_30"
    exp50 = PROJECT_ROOT / "results" / "experiment_50"
    classification = _read_json(PROJECT_ROOT / "experiments" / "classification_cohort.json", {})
    ours = (_read_json(exp30 / "experiment_summary.json", {}).get("records", [])
            + _read_json(exp50 / "experiment_summary.json", {}).get("records", []))
    naive = (_read_json(exp30 / "experiment_summary_naive.json", {}).get("records", [])
             + _read_json(exp50 / "experiment_summary_naive.json", {}).get("records", []))
    oracle = (_read_json(exp30 / "experiment_summary_oracle.json", {}).get("records", [])
              + _read_json(exp50 / "experiment_summary_oracle.json", {}).get("records", []))
    report = _pipeline_report(
        ours, naive, classification,
        name=f"Baseline vs. Our Method — held-out OMW (50 tasks: 30 + {len(ours) - 30 if len(ours) >= 30 else len(ours)})",
        classifier=_read_json(exp50 / "experiment_summary.json", {}).get("classifier")
        or _read_json(exp30 / "experiment_summary.json", {}).get("classifier", {}),
        oracle_records=oracle or None)
    report["parts"] = {"first30": 30, "extra20": max(0, len(ours) - 30)}
    return report


def _oracle_labels() -> dict[str, dict]:
    """Load saved human oracle labels: {task_id: {label, note, labeledAt}}."""
    data = _read_json(ORACLE_LABELS_FILE, {})
    return data if isinstance(data, dict) else {}


def _save_oracle_label(task_id: str, label: str, note: str) -> dict:
    """Persist (or clear) one human oracle cause label atomically."""
    if label and label not in ORACLE_CAUSES:
        raise ValueError(f"Unknown cause label: {label}")
    labels = _oracle_labels()
    if label:
        labels[task_id] = {"label": label, "note": note, "labeledAt": datetime.now(timezone.utc).isoformat()}
    else:
        labels.pop(task_id, None)
    ORACLE_LABELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = ORACLE_LABELS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(labels, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(ORACLE_LABELS_FILE)
    return labels.get(task_id, {})


def _oracle_labeling() -> dict:
    """Return the held-out baseline failures for human cause labeling.

    One card per baseline failure (the only runs that need a cause), carrying the
    task, WebJudge reasoning, the baseline trajectory screenshots, the automated
    classifier's guess (hidden by default to avoid anchoring), and any saved
    human label. Saved labels drive the oracle recovery rerun.
    """
    group = PROJECT_ROOT / "results" / ORACLE_GROUP
    summary = _read_json(group / "experiment_summary.json", {})
    records = summary.get("records", [])
    saved = _oracle_labels()

    causes = [{
        "cause": cause,
        "summary": str(RECOVERY_METHODS.get(cause, {}).get("summary", "")),
        "recovery": ("Human handoff — not auto-recovered" if cause == "Task/Judge"
                     else str(RECOVERY_INSTRUCTIONS.get(cause, ""))),
        "maxSteps": RECOVERY_METHODS.get(cause, {}).get("max_steps"),
    } for cause in ORACLE_CAUSES]

    failures = []
    for record in records:
        if record.get("baseline_pass"):
            continue
        task_id = record.get("task_id", "")
        baseline_dir = group / task_id / "baseline"
        evaluation = _read_json(baseline_dir / "evaluation.json", {})
        classification = _read_json(baseline_dir / "classification.json", {})
        screenshots = [
            f"/artifacts/results/{ORACLE_GROUP}/{task_id}/baseline/trajectory/{shot.name}"
            for shot in sorted((baseline_dir / "trajectory").glob("*.png"))
        ]
        entry = saved.get(task_id, {})
        failures.append({
            "taskId": task_id,
            "difficulty": record.get("difficulty"),
            "task": record.get("task", ""),
            "website": record.get("website", ""),
            "baselineSteps": record.get("baseline_steps"),
            "baselineBlocked": record.get("baseline_blocked"),
            "judgeReasoning": evaluation.get("reasoning", ""),
            "judgeKeyPoints": evaluation.get("key_points", ""),
            "screenshots": screenshots,
            "finalScreenshot": screenshots[-1] if screenshots else None,
            "autoCause": classification.get("failure_type") or record.get("predicted_cause"),
            "autoSummary": classification.get("summary", ""),
            "humanLabel": entry.get("label"),
            "note": entry.get("note", ""),
            "labeledAt": entry.get("labeledAt"),
            "artifact": f"results/{ORACLE_GROUP}/{task_id}/baseline",
        })

    labeled = sum(1 for f in failures if f["humanLabel"])
    return {
        "name": f"Oracle human labeling — held-out OMW baseline failures ({len(failures)})",
        "group": ORACLE_GROUP,
        "causes": causes,
        "failures": failures,
        "labeledCount": labeled,
        "totalFailures": len(failures),
        "labelsFile": str(ORACLE_LABELS_FILE.relative_to(PROJECT_ROOT)),
        "allLabeled": bool(failures) and labeled == len(failures),
        "rerunCommand": "python3 scripts/run_pipeline_experiment.py --mode oracle --resume --headless",
    }


def _recovery_pilot() -> dict:
    """Return the completed balanced pilot with task names and artifact links."""
    summary = _read_json(PROJECT_ROOT / "experiments" / "recovery_pilot_20_results.json", {})
    selection = _read_json(PROJECT_ROOT / "data" / "recovery_pilot_20.json", {})
    blocked = _read_json(PROJECT_ROOT / "experiments" / "recovery_pilot_20_blocked.json", {})
    selected_by_id = {
        item.get("task_id"): item for item in selection.get("tasks", []) if item.get("task_id")
    }
    tasks = []

    def artifact_snapshot(group: str, task_id: str) -> dict:
        directory = PROJECT_ROOT / "results" / group / task_id
        result = _read_json(directory / "result.json", {})
        evaluation = _read_json(directory / "evaluation.json", {})
        screenshots = []
        history = result.get("action_history", [])
        for step_index, step in list(enumerate(history))[-4:]:
            name = step.get("screenshot") if isinstance(step, dict) else None
            if name and (directory / "trajectory" / name).exists():
                screenshots.append({
                    "step": step.get("step", len(screenshots)) if isinstance(step, dict) else len(screenshots),
                    "stepIndex": step_index,
                    "url": f"/artifacts/results/{group}/{task_id}/trajectory/{name}",
                })
        passed = evaluation.get("pass") if isinstance(evaluation.get("pass"), bool) else None
        checklist = _read_json(directory / "requirement_checklist.json", {})
        checklist_validation = _read_json(directory / "checklist_validation.json", {})
        checklist_audit = _read_json(directory / "checklist_audit.json", {})
        return {
            "available": bool(result),
            "passed": passed,
            "reasoning": evaluation.get("reasoning", ""),
            "judgeModel": evaluation.get("judge_model", evaluation.get("model", "not recorded")),
            "finalAnswer": result.get("agent_final_answer", result.get("final_answer", "")),
            "steps": len(result.get("action_history", [])),
            "screenshots": screenshots,
            "artifact": f"results/{group}/{task_id}",
            "runId": f"{group}/{task_id}",
            "checklist": checklist or None,
            "checklistValidation": checklist_validation or None,
            "checklistAudit": checklist_audit or None,
        }

    for record in summary.get("records", []):
        task_id = record.get("task_id", "")
        selected = selected_by_id.get(task_id, {})
        mode = record.get("mode", "browser_rerun")
        artifact_dir = PROJECT_ROOT / "results" / "recovery_pilot" / task_id
        som_count = len(list((artifact_dir / "trajectory_som").glob("*.png")))
        valid = record.get("valid_for_effectiveness") is True
        recovered = record.get("recovered") is True
        task_record = {
            "taskId": task_id,
            "task": selected.get("task", task_id),
            "website": selected.get("website", ""),
            "cause": record.get("human_cause", selected.get("cause", "Unknown")),
            "mode": mode,
            "method": RECOVERY_METHODS.get(record.get("human_cause"), {}).get("summary", "Deterministic recovery"),
            "policy": record.get("policy", ""),
            "recovered": recovered,
            "validForEffectiveness": valid,
            "outcome": "recovered" if recovered else ("not-recovered" if valid else "excluded"),
            "stopReason": record.get("stop_reason", "not recorded"),
            "recoveryNote": record.get("human_recovery_note", selected.get("human_recovery_note", "")),
            "somEnabled": record.get("som_overlay_enabled") is True,
            "somCount": som_count,
            "inspectorTaskId": f"recovery_pilot/{task_id}" if mode == "browser_rerun" else f"browser_use/{task_id}",
            "originalRun": artifact_snapshot("browser_use", task_id),
            "recoveryRun": artifact_snapshot("recovery_pilot", task_id),
        }
        if record.get("human_cause") == "Reasoning":
            task_record["reasoningV2Run"] = artifact_snapshot("recovery_reasoning_v2", task_id)
            task_record["reasoning30Run"] = artifact_snapshot("recovery_reasoning_30_steps", task_id)
            task_record["reasoning50Run"] = artifact_snapshot("recovery_reasoning_50_steps", task_id)
        tasks.append(task_record)
    valid_tasks = [item for item in tasks if item["validForEffectiveness"]]
    browser_tasks = [item for item in valid_tasks if item["mode"] == "browser_rerun"]
    methods = []
    legacy_causes = {str(record.get("human_cause")) for record in summary.get("records", [])}
    for cause, method in RECOVERY_METHODS.items():
        if cause not in legacy_causes:
            continue
        recorded = sorted({
            str(record.get("policy")) for record in summary.get("records", [])
            if record.get("human_cause") == cause and record.get("policy")
        })
        pilot_policy = recorded[0] if len(recorded) == 1 else " | ".join(recorded)
        methods.append({
            "cause": cause,
            "summary": method["summary"],
            "steps": list(method["steps"]),
            "stop": method["stop"],
            "currentPolicy": RECOVERY_INSTRUCTIONS[cause],
            "pilotPolicy": pilot_policy,
            "matchesRecordedPilot": len(recorded) == 1 and pilot_policy == RECOVERY_INSTRUCTIONS[cause],
        })
    reasoning_v2 = _read_json(PROJECT_ROOT / "experiments" / "recovery_reasoning_v2_results.json", {})
    reasoning_30 = _read_json(PROJECT_ROOT / "experiments" / "recovery_reasoning_30_steps_results.json", {})
    reasoning_50 = _read_json(PROJECT_ROOT / "experiments" / "recovery_reasoning_50_steps_results.json", {})
    retrospective = _read_json(PROJECT_ROOT / "experiments" / "reasoning_checklist_retrospective.json", {})
    retrospective_versions = retrospective.get("versions", {})
    return {
        "available": bool(summary),
        "selected": summary.get("selected", len(tasks)),
        "completed": summary.get("completed", len(tasks)),
        "recovered": sum(item["recovered"] for item in valid_tasks),
        "notRecovered": sum(not item["recovered"] for item in valid_tasks),
        "browserRecovered": sum(item["recovered"] for item in browser_tasks),
        "browserTotal": len(browser_tasks),
        "judgeChanges": summary.get("judge_ruling_changes", 0),
        "taskJudgeRecovered": sum(item["recovered"] for item in valid_tasks if item["cause"] == "Task/Judge"),
        "taskJudgeTotal": sum(item["cause"] == "Task/Judge" for item in valid_tasks),
        "providerBlocked": summary.get("provider_blocked", 0),
        "historicalProviderBlocked": blocked.get("attempted_browser_tasks", 0),
        "byCause": summary.get("by_cause", {}),
        "methods": methods,
        "reasoningVersions": {
            "original": {
                "label": "Original baseline",
                **retrospective_versions.get("original", {}),
            },
            "v1": {
                "label": "v1 · prompt-only checklist",
                "completed": summary.get("by_cause", {}).get("Reasoning", {}).get("completed", 0),
                "recovered": summary.get("by_cause", {}).get("Reasoning", {}).get("recovered", 0),
                **retrospective_versions.get("v1", {}),
            },
            "v2": {
                "label": "v2 · mechanically enforced checklist",
                "completed": reasoning_v2.get("completed", 0),
                "recovered": reasoning_v2.get("recovered", 0),
                "webjudgePassed": reasoning_v2.get("webjudge_passed", 0),
                "checklistGatePassed": reasoning_v2.get("checklist_gate_passed", 0),
                **retrospective_versions.get("v2", {}),
            },
            "v1_30": {
                "label": "Method 1 · prompt-only · 30 steps",
                "completed": reasoning_30.get("completed", 0),
                "recovered": reasoning_30.get("recovered", 0),
                "webjudgePassed": reasoning_30.get("webjudge_passed", 0),
                "browserRuns": reasoning_30.get("browser_runs_completed", 0),
                "scoreable": reasoning_30.get("scoreable", reasoning_30.get("completed", 0)),
                "evaluationsPending": reasoning_30.get("evaluations_pending", 0),
                "providerExcluded": reasoning_30.get("excluded_provider_capacity", reasoning_30.get("provider_blocked", 0)),
                "evaluationMode": reasoning_30.get("evaluation_mode", ""),
                "maxSteps": 30,
                **retrospective_versions.get("v1_30", {}),
            },
            "v1_50": {
                "label": "Method 1 · failed cases · 50 steps",
                "completed": reasoning_50.get("completed", 0),
                "recovered": reasoning_50.get("recovered", 0),
                "webjudgePassed": reasoning_50.get("webjudge_passed", 0),
                "browserRuns": reasoning_50.get("browser_runs_completed", 0),
                "scoreable": reasoning_50.get("scoreable", reasoning_50.get("completed", 0)),
                "evaluationsPending": reasoning_50.get("evaluations_pending", 0),
                "providerExcluded": reasoning_50.get("excluded_provider_capacity", reasoning_50.get("provider_blocked", 0)),
                "evaluationMode": reasoning_50.get("evaluation_mode", ""),
                "maxSteps": 50,
            },
        },
        "reasoningChecklistAudit": {
            "available": bool(retrospective),
            "method": retrospective.get("method", ""),
            "requirementsTotal": 29,
        },
        "recoveryMethods": [
            {
                "id": "method-1",
                "label": "Recovery Method 1",
                "name": "Cause-aware deterministic recovery",
                "scope": "Balanced 20-task pilot",
                "selected": summary.get("selected", len(tasks)),
                "completed": summary.get("completed", len(tasks)),
                "recovered": sum(item["recovered"] for item in valid_tasks),
                "causes": [
                    {
                        "cause": cause,
                        "selected": summary.get("by_cause", {}).get(cause, {}).get("selected", 0),
                        "completed": summary.get("by_cause", {}).get(cause, {}).get("completed", 0),
                        "recovered": summary.get("by_cause", {}).get(cause, {}).get("recovered", 0),
                    }
                    for cause in ("Environment", "Reasoning", "Grounding", "Task/Judge")
                ],
                "description": "One bounded cause-specific browser rerun for five audited failures in each of four causes.",
            },
            {
                "id": "method-1-30",
                "label": "Method 1 budget variant",
                "name": "Reasoning prompt-only · 30 steps",
                "scope": "Same five Reasoning failures",
                "selected": reasoning_30.get("selected", 5),
                "completed": reasoning_30.get("completed", 0),
                "recovered": reasoning_30.get("recovered", 0),
                "causes": [{
                    "cause": "Reasoning",
                    "selected": reasoning_30.get("selected", 5),
                    "completed": reasoning_30.get("completed", 0),
                    "recovered": reasoning_30.get("recovered", 0),
                }],
                "description": "Original Method 1 Reasoning policy unchanged; only the browser action budget increases from 15 to 30 steps.",
            },
            {
                "id": "method-1-50",
                "label": "Method 1 failed-case follow-up",
                "name": "Reasoning prompt-only · 50 steps",
                "scope": "Two scoreable failures from the 30-step run",
                "selected": reasoning_50.get("selected", 2),
                "completed": reasoning_50.get("completed", 0),
                "recovered": reasoning_50.get("recovered", 0),
                "causes": [{
                    "cause": "Reasoning",
                    "selected": reasoning_50.get("selected", 2),
                    "completed": reasoning_50.get("completed", 0),
                    "recovered": reasoning_50.get("recovered", 0),
                }],
                "description": "Only PyPI and America's Health Rankings advance from 30 to 50 steps. Both current attempts are excluded because OpenRouter returned HTTP 402 before either reached 30 steps.",
            },
            {
                "id": "method-2",
                "label": "Recovery Method 2",
                "name": "Reasoning mechanical checklist",
                "scope": "Paired Reasoning-only comparison",
                "selected": reasoning_v2.get("selected", 5),
                "completed": reasoning_v2.get("completed", 0),
                "recovered": reasoning_v2.get("recovered", 0),
                "causes": [{
                    "cause": "Reasoning",
                    "selected": reasoning_v2.get("selected", 5),
                    "completed": reasoning_v2.get("completed", 0),
                    "recovered": reasoning_v2.get("recovered", 0),
                }],
                "description": "The same five Reasoning tasks rerun with a fixed checklist and screenshot-backed completion gate.",
            },
        ],
        "tasks": tasks,
    }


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
                "name": "Browser Use", "tag": "SELECTED PRIMARY BASELINE",
                "summary": "An open-source web-agent framework that combines browser control, page extraction, agent loops, and multiple model providers. It represents a more mature packaged agent than our minimal control.",
                "strengths": "Actively maintained, practical, quick to integrate, and already represented in Online-Mind2Web evaluation results.",
                "limits": "Its own abstractions and recovery behavior can confound a self-healing experiment; version changes may affect reproducibility.",
                "decision": "Use pinned Browser Use 0.13.11 as the primary no-healing control. Keep its model, prompts, browser settings, action budget, and recovery settings fixed.",
                "sources": [
                    {"label": "Browser Use repository", "url": "https://github.com/browser-use/browser-use"},
                    {"label": "Browser Use documentation", "url": "https://docs.browser-use.com"},
                    {"label": "Online-Mind2Web benchmark results", "url": "https://github.com/OSU-NLP-Group/Online-Mind2Web"}
                ]
            },
            {
                "name": "SeeAct", "tag": "ARCHIVED INTEGRATION / NOT SELECTED",
                "summary": "A generalist web agent designed around multimodal language models and visual grounding. It separates action generation from grounding the action to a concrete web element.",
                "strengths": "Research-oriented architecture, directly relevant to grounding failures, and included in Online-Mind2Web comparisons.",
                "limits": "More integration effort and potentially older model/browser assumptions than Browser Use.",
                "decision": "Retain the existing integration for provenance and optional future comparisons, but do not use it in the current three-condition study.",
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
                "summary": "Compare: (1) frozen Browser Use with no healing, (2) Browser Use plus deterministic recovery selected by audited human labels, and (3) condition 2 plus an LLM-assisted meta-harness. Stop on success and preserve every original trajectory.",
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
        "recommendation": "Selected design: Browser Use 0.13.11 is the frozen no-healing baseline. Condition 2 uses audited human cause labels to select bounded deterministic recovery. Condition 3 includes condition 2 and adds an LLM-assisted meta-harness that attempts validated harness-level repairs when deterministic recovery cannot complete the task. Condition 3 remains work in progress."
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
    if not phase1_checks.get("browser-use-integration"):
        blockers.append({"level": "critical", "title": "Selected Browser Use baseline is not integrated", "detail": "Phase 1 cannot execute until Browser Use is pinned, wrapped, and connected to the Online-Mind2Web trajectory adapter."})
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
    if not phase1_checks.get("browser-use-integration"):
        next_steps.append({"title": "Integrate the selected Browser Use baseline", "detail": "Pin Browser Use and add the project wrapper at src/baselines/browser_use.py.", "command": "src/baselines/browser_use.py"})
    if not phase1_checks.get("browser-use-adapter"):
        next_steps.append({"title": "Build the Browser Use trajectory adapter", "detail": "Convert Browser Use steps into Online-Mind2Web v2 result.json and trajectory screenshots.", "command": "src/baselines/browser_use_adapter.py"})
    if tasks["runnable"] == 0:
        next_steps.append({"title": "Repair task metadata", "detail": "Populate task descriptions and website URLs in data/task_list.json.", "command": "python3 scripts/run_single_task.py --list"})
    if phase1_checks.get("browser-use-integration") and phase1_checks.get("browser-use-adapter") and not phase1_checks.get("single-browser-use-run"):
        next_steps.append({"title": "Verify one no-healing Browser Use task", "detail": "Run the selected baseline once and record the WebJudge pass/fail result.", "command": "python3 scripts/run_browser_use_task.py --task-id <TASK_ID>"})
    if not (phase2_checks.get("evaluation-set") and phase2_checks.get("balanced-split")):
        next_steps.append({"title": "Create the amended 91-task set", "detail": "Save 30 easy, 30 medium, and 31 hard unique tasks to data/evaluation_set.json.", "command": "data/evaluation_set.json"})
    elif not phase2_checks.get("pilot-set"):
        next_steps.append({"title": "Define the 5-task pilot", "detail": "Choose exactly 5 IDs from the selected 91 and save them in execution order.", "command": "data/pilot_task_ids.json"})
    elif not (phase2_checks.get("pilot-trajectories") and phase2_checks.get("pilot-evaluations")):
        next_steps.append({"title": "Run the 5-task pilot", "detail": "Run and evaluate only the five selected pilot tasks.", "command": "python3 scripts/run_browser_use_batch.py --task-ids-file data/pilot_task_ids.json --n 5 --resume"})
    elif not phase2_human.get("pilot-review"):
        next_steps.append({"title": "Inspect and sign off the pilot", "detail": "Review all five trajectories and judgments in Phase Verification before scaling up.", "command": "results/<pilot-task-id>/"})
    elif not (phase2_checks.get("baseline-90") and phase2_checks.get("evaluated-90")):
        next_steps.append({"title": "Run the complete 91-task baseline", "detail": "The pilot is approved; run the amended evaluation set.", "command": "python3 scripts/run_browser_use_batch.py --task-ids-file data/evaluation_set.json --n 91 --resume"})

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
            self._send_json(200, {
                "runs": runs,
                "batches": _past_batches(runs),
                "recoveryStrategies": _recovery_rules(),
            })
            return
        if path == "/api/recovery-91":
            self._send_json(200, _recovery_91())
            return
        if path == "/api/pipeline-experiment":
            self._send_json(200, _pipeline_experiment())
            return
        if path == "/api/pipeline-experiment-50":
            self._send_json(200, _pipeline_experiment_50())
            return
        if path == "/api/oracle-labeling":
            self._send_json(200, _oracle_labeling())
            return
        if path == "/api/recovery-pilot":
            self._send_json(200, _recovery_pilot())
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
            if path == "/api/oracle-label":
                task_id = str(body["taskId"]).strip()
                label = str(body.get("label", "")).strip()
                note = str(body.get("note", "")).strip()[:2000]
                if not task_id:
                    raise ValueError("taskId is required")
                saved = _save_oracle_label(task_id, label, note)
                self._send_json(200, {"saved": True, "taskId": task_id, "entry": saved,
                                      "labeledCount": sum(1 for v in _oracle_labels().values() if v.get("label"))})
                return
            if path == "/api/roadmap-check":
                _set_roadmap_item(int(body["phase"]), int(body["itemIndex"]), body.get("done") is True)
                self._send_json(200, {"saved": True})
                return
            if path == "/api/model-defaults":
                models = {key: str(body[key]) for key in ("agent", "judge", "classifier")}
                classification_engine = str(body.get("classificationEngine", "pi_jev"))
                pi_classifier_model = str(body.get("piClassifierModel", "gpt-5.6-sol"))
                _save_model_defaults(models, classification_engine, pi_classifier_model)
                self._send_json(200, {
                    "saved": True, "models": models, "classificationEngine": classification_engine,
                    "piClassifierModel": pi_classifier_model,
                })
                return
            if path == "/api/start-run":
                self._send_json(202, _start_task_run(
                    agent=str(body.get("agent", "browser_use")),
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
                    workers=int(body.get("workers", 5)),
                ))
                return
            if path == "/api/stop-run":
                self._send_json(202, _stop_task_run())
                return
            if path == "/api/resume-batch":
                self._send_json(202, _resume_task_batch(str(body["batchId"]), int(body.get("workers", 5))))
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
                engine = str(body.get("engine") or readiness["classificationEngine"])
                if engine not in {item["id"] for item in readiness["classificationEngines"]}:
                    raise ValueError("Unknown classification engine")
                if engine == "pi" and model not in readiness["piClassifierModels"]:
                    raise ValueError("Selected Codex model is not available through Pi")
                if engine not in {"pi", "jev"} and model not in {item["id"] for item in readiness["modelChoices"]}:
                    raise ValueError("Selected classification model is not supported by the configured provider")
                self._send_json(200, classify_failure(task_dir, model=model, engine=engine))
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
