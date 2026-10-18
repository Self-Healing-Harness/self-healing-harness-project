"""Simple baseline web agent using Playwright + OpenAI vision model.

Outputs trajectories in Online-Mind2Web V2 format:
- result.json with schema_version, task, task_id, action_history (structured steps)
- trajectory/ with screenshots named 0000.png, 0001.png, ...

Uses Grammar A for actions: <TARGET> -> <VERB> -> <description>
"""
from __future__ import annotations


import base64
import json
from pathlib import Path

import backoff
import openai
from playwright.sync_api import sync_playwright, Page, Browser

from src.harness.config import (
    AGENT_MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    MAX_STEPS,
    MODEL_TEMPERATURE,
    RESULTS_DIR,
    SCREENSHOT_WIDTH,
    SCREENSHOT_HEIGHT,
    ACTION_TIMEOUT_MS,
    NAVIGATION_TIMEOUT_MS,
)

SYSTEM_PROMPT = """You are a web navigation agent. You are given a task and a screenshot of the current webpage.

Your job is to complete the task by interacting with the webpage. At each step, analyze the screenshot and decide on ONE action.

Respond with a JSON object containing:
- "thought": brief reasoning about what you see and what to do next
- "action": one of "CLICK", "TYPE", "SCROLL", "NAVIGATE", "GO_BACK", "TASK_COMPLETE", "TASK_IMPOSSIBLE"
- "target": description of the target element (for CLICK/TYPE)
- "selector": CSS selector for the target element (for CLICK/TYPE)
- "value": text to type (for TYPE) or URL (for NAVIGATE)

Examples:
{"thought": "I see a search box", "action": "TYPE", "target": "search input field", "selector": "input[name='q']", "value": "laptop"}
{"thought": "I see the submit button", "action": "CLICK", "target": "Submit button", "selector": "button[type='submit']"}
{"thought": "I need to scroll down to see more results", "action": "SCROLL", "value": "down"}
{"thought": "Task is complete", "action": "TASK_COMPLETE", "value": "The requested page is now displayed."}
{"thought": "Cannot proceed, page is blocked", "action": "TASK_IMPOSSIBLE", "value": "Access denied by the website."}

Only output the JSON object, nothing else."""


def _encode_screenshot(path: Path) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


@backoff.on_exception(backoff.expo, openai.RateLimitError, max_tries=3)
def _call_agent(client: openai.OpenAI, task: str, screenshot_b64: str, history_text: str) -> dict:
    response = client.chat.completions.create(
        model=AGENT_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Task: {task}\n\nPrevious actions:\n{history_text}\n\nWhat is your next action?"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{screenshot_b64}", "detail": "high"}},
                ],
            },
        ],
        temperature=MODEL_TEMPERATURE,
        max_tokens=500,
    )

    text = response.choices[0].message.content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    return json.loads(text)


def _execute_action(page: Page, response: dict) -> tuple[str, str]:
    """Execute an action and return (action_string, status) in Grammar A format."""
    act = response["action"]
    target = response.get("target", "page")
    thought = response.get("thought", "")

    if act == "CLICK":
        selector = response["selector"]
        try:
            page.click(selector, timeout=ACTION_TIMEOUT_MS)
            return f"{target} -> CLICK -> {thought}", "SUCCESS"
        except Exception as e:
            return f"{target} -> CLICK -> {thought} | FAILED: {e}", "FAILED"

    elif act == "TYPE":
        selector = response["selector"]
        value = response["value"]
        try:
            page.fill(selector, value, timeout=ACTION_TIMEOUT_MS)
            return f"{target} -> TYPE -> {value}", "SUCCESS"
        except Exception as e:
            return f"{target} -> TYPE -> {value} | FAILED: {e}", "FAILED"

    elif act == "NAVIGATE":
        url = response["value"]
        try:
            page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
            return f"page -> NAVIGATE -> {url}", "SUCCESS"
        except Exception as e:
            return f"page -> NAVIGATE -> {url} | FAILED: {e}", "FAILED"

    elif act == "SCROLL":
        direction = response.get("value", "down")
        delta = -500 if direction == "up" else 500
        page.mouse.wheel(0, delta)
        page.wait_for_timeout(500)
        return f"page -> SCROLL -> {direction}", "SUCCESS"

    elif act == "GO_BACK":
        page.go_back(timeout=NAVIGATION_TIMEOUT_MS)
        return "page -> GO_BACK -> Navigate to previous page", "SUCCESS"

    elif act == "TASK_COMPLETE":
        answer = response.get("value", "")
        return f"TASK_COMPLETE -> ANSWER: {answer}", None

    elif act == "TASK_IMPOSSIBLE":
        reason = response.get("value", "")
        return f"TASK_IMPOSSIBLE -> {reason}", None

    else:
        return f"UNKNOWN -> {act}", "FAILED"


def run_task(task_id: str, task_description: str, start_url: str) -> dict:
    """Run a single task and return the result in Online-Mind2Web V2 format."""

    task_dir = RESULTS_DIR / task_id
    traj_dir = task_dir / "trajectory"
    traj_dir.mkdir(parents=True, exist_ok=True)

    client_options = {"api_key": OPENAI_API_KEY}
    if OPENAI_BASE_URL:
        client_options["base_url"] = OPENAI_BASE_URL
    client = openai.OpenAI(**client_options)
    steps: list[dict] = []

    with sync_playwright() as p:
        browser: Browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": SCREENSHOT_WIDTH, "height": SCREENSHOT_HEIGHT},
        )
        page = context.new_page()
        page.set_default_timeout(NAVIGATION_TIMEOUT_MS)

        screenshot_name = f"{0:04d}.png"
        screenshot_path = traj_dir / screenshot_name

        try:
            page.goto(start_url, timeout=NAVIGATION_TIMEOUT_MS)
            page.screenshot(path=str(screenshot_path))
            steps.append({
                "step": 0,
                "screenshot": screenshot_name,
                "url": start_url,
                "action": f"page -> NAVIGATE -> Initial navigation to {start_url}",
                "action_status": "SUCCESS",
                "thought": "Navigating to the starting URL.",
            })
        except Exception as e:
            page.screenshot(path=str(screenshot_path))
            steps.append({
                "step": 0,
                "screenshot": screenshot_name,
                "url": start_url,
                "action": f"page -> NAVIGATE -> {start_url} | FAILED: {e}",
                "action_status": "FAILED",
                "thought": "Navigating to the starting URL.",
            })
            _save_v2_result(task_dir, task_id, task_description, steps)
            browser.close()
            return _build_return(task_id, task_description, steps, "error")

        for step_num in range(1, MAX_STEPS + 1):
            history_text = "\n".join(
                f"Step {s['step']}: {s['action']}" for s in steps
            ) if steps else "No actions taken yet."

            screenshot_b64 = _encode_screenshot(screenshot_path)

            try:
                agent_response = _call_agent(client, task_description, screenshot_b64, history_text)
            except Exception as e:
                steps.append({
                    "step": step_num,
                    "screenshot": screenshot_name,
                    "url": page.url,
                    "action": f"agent_error -> {e}",
                    "action_status": "FAILED",
                    "thought": None,
                })
                break

            action_str, status = _execute_action(page, agent_response)

            screenshot_name = f"{step_num:04d}.png"
            screenshot_path = traj_dir / screenshot_name
            try:
                page.screenshot(path=str(screenshot_path))
            except Exception:
                pass

            steps.append({
                "step": step_num,
                "screenshot": screenshot_name,
                "url": page.url,
                "action": action_str,
                "action_status": status,
                "thought": agent_response.get("thought"),
            })

            if agent_response["action"] in ("TASK_COMPLETE", "TASK_IMPOSSIBLE"):
                break

            page.wait_for_timeout(1000)

        browser.close()

    _save_v2_result(task_dir, task_id, task_description, steps)

    final_action = steps[-1]["action"] if steps else ""
    if "TASK_COMPLETE" in final_action:
        status = "done"
    elif "TASK_IMPOSSIBLE" in final_action:
        status = "impossible"
    else:
        status = "incomplete"

    return _build_return(task_id, task_description, steps, status)


def _build_return(task_id: str, task_description: str, steps: list[dict], status: str) -> dict:
    return {
        "task_id": task_id,
        "task": task_description,
        "steps": steps,
        "status": status,
    }


def _save_v2_result(task_dir: Path, task_id: str, task_description: str, steps: list[dict]):
    """Save result in Online-Mind2Web V2 format."""
    final_answer = None
    for step in reversed(steps):
        if "TASK_COMPLETE" in step.get("action", ""):
            answer_part = step["action"].split("ANSWER:")
            if len(answer_part) > 1:
                final_answer = answer_part[1].strip()
            break

    result = {
        "schema_version": "online-mind2web-v2",
        "task": task_description,
        "task_id": task_id,
        "action_history": steps,
        "reference_length": len(steps),
        "agent_final_answer": final_answer,
    }
    with open(task_dir / "result.json", "w") as f:
        json.dump(result, f, indent=2)
