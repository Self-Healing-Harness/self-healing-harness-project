"""WebJudge wrapper — evaluates agent trajectories using Online-Mind2Web's 3-stage pipeline.

Implements the same logic as the official webjudge_online_mind2web.py:
1. Key Point Identification — extract critical requirements from the task
2. Per-Image Scoring — score each screenshot 1-5 on relevance
3. Outcome Judgment — filtered screenshots + action history → pass/fail

Can also delegate to the official evaluator via evaluate_official().
"""
from __future__ import annotations


import asyncio
import base64
import json
import subprocess
import sys
from pathlib import Path
from typing import Optional

import backoff
import openai

from src.harness.config import (
    JUDGE_MAX_TOKENS,
    JUDGE_MODEL,
    JUDGE_SCORE_THRESHOLD,
    MIND2WEB_DIR,
    MODEL_TEMPERATURE,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
)


@backoff.on_exception(backoff.expo, openai.RateLimitError, max_tries=3)
def _call_judge(client: openai.OpenAI, messages: list[dict]) -> str:
    response = client.chat.completions.create(
        model=JUDGE_MODEL,
        messages=messages,
        temperature=MODEL_TEMPERATURE,
        max_tokens=JUDGE_MAX_TOKENS,
    )
    return response.choices[0].message.content.strip()


def _encode_image(path: Path) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _load_trajectory(task_dir: Path) -> tuple[list[Path], list[dict]]:
    """Load screenshots and structured action history from a V2 result."""
    traj_dir = task_dir / "trajectory"
    result_path = task_dir / "result.json"

    with open(result_path) as f:
        result = json.load(f)

    action_history = result.get("action_history", [])

    if result.get("schema_version") == "online-mind2web-v2":
        screenshots = []
        for step in action_history:
            if not isinstance(step, dict):
                continue
            screenshot_name = step.get("screenshot")
            if not screenshot_name:
                continue
            img = traj_dir / screenshot_name
            if img.is_file():
                screenshots.append(img)
        actions = [step.get("action", "") for step in action_history if isinstance(step, dict)]
    else:
        screenshots = sorted(
            traj_dir.glob("*.png"),
            key=lambda p: int(p.stem.split("_")[0].lstrip("0") or "0"),
        )
        actions = action_history if isinstance(action_history, list) else []

    return screenshots, actions


def _stage1_key_points(client: openai.OpenAI, task: str) -> str:
    """Identify key points that must be satisfied for the task to be complete."""
    messages = [
        {
            "role": "system",
            "content": (
                "You are an expert tasked with analyzing a given task to identify "
                "the key points explicitly stated in the task description. "
                "Words such as 'best,' 'highest,' 'cheapest,' etc. must go through "
                "the sort function (e.g., the key point should be 'Filter by highest'). "
                "List each key point on its own numbered line."
            ),
        },
        {
            "role": "user",
            "content": f"Task: {task}\n\nList the key points.",
        },
    ]
    return _call_judge(client, messages)


def _stage2_score_image(
    client: openai.OpenAI, task: str, image_path: Path, key_points: str
) -> tuple[str, int]:
    """Score a single screenshot 1-5 on relevance to task completion."""
    b64 = _encode_image(image_path)
    messages = [
        {
            "role": "system",
            "content": (
                "You are evaluating a single screenshot from a web agent's trajectory. "
                "Score it from 1 to 5 on whether it contains necessary steps or evidence "
                "crucial for completing the task.\n"
                "1 = completely irrelevant\n"
                "5 = shows critical evidence of task completion\n\n"
                "Respond with:\nReasoning: <your reasoning>\nScore: <1-5>"
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Task: {task}\n\nKey Points:\n{key_points}\n\nRate this screenshot:",
                },
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "low"},
                },
            ],
        },
    ]

    response = _call_judge(client, messages)

    score = 1
    for line in response.split("\n"):
        line = line.strip().lower()
        if line.startswith("score:"):
            try:
                score = int(line.split(":")[1].strip().rstrip("."))
                score = max(1, min(5, score))
            except ValueError:
                pass
            break

    return response, score


def _stage2_filter_screenshots(
    client: openai.OpenAI,
    task: str,
    screenshots: list[Path],
    key_points: str,
    threshold: int = JUDGE_SCORE_THRESHOLD,
    max_images: int = 50,
) -> tuple[list[Path], list[dict]]:
    """Score all screenshots and filter by threshold."""
    records = []
    filtered = []

    for path in screenshots[:max_images]:
        reasoning, score = _stage2_score_image(client, task, path, key_points)
        records.append({"path": str(path), "reasoning": reasoning, "score": score})
        if score >= threshold:
            filtered.append(path)

    if not filtered and screenshots:
        filtered = [screenshots[-1]]

    return filtered, records


def _stage3_judgment(
    client: openai.OpenAI,
    task: str,
    key_points: str,
    screenshots: list[Path],
    actions: list[str],
    image_records: list[dict],
) -> dict:
    """Final pass/fail judgment with filtered screenshots."""
    action_text = "\n".join(f"Step {i}: {a}" for i, a in enumerate(actions))

    image_contents = []
    for i, path in enumerate(screenshots):
        b64 = _encode_image(path)
        image_contents.append({"type": "text", "text": f"Screenshot {i+1}:"})
        image_contents.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "high"},
        })

    messages = [
        {
            "role": "system",
            "content": (
                "You are a strict evaluator for web agent task completion.\n\n"
                "Evaluation criteria:\n"
                "1. Filtered results must be displayed correctly\n"
                "2. Comparative terms (best, highest, cheapest) must use filter/sort functions\n"
                "3. Filter-required key points cannot be satisfied by search alone\n"
                "4. Numeric ranges must EXACTLY match the requirement\n"
                "5. Some tasks require a submission action\n"
                "6. Empty results with correct actions still count as success\n\n"
                "Output exactly:\n"
                "Thoughts: <your reasoning>\n"
                "Status: \"success\" or \"failure\""
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Task: {task}\n\n"
                        f"Key Points:\n{key_points}\n\n"
                        f"Action History:\n{action_text}\n\n"
                        "Key Screenshots:"
                    ),
                },
                *image_contents,
            ],
        },
    ]

    response = _call_judge(client, messages)

    passed = False
    if "status:" in response.lower():
        status_part = response.lower().split("status:")[1]
        passed = "success" in status_part

    return {
        "pass": passed,
        "reasoning": response,
        "raw_response": response,
    }


def evaluate(task_id: str, task_description: str, task_dir: Optional[Path] = None) -> dict:
    """Run the full 3-stage WebJudge evaluation on a completed task trajectory.

    Returns: {"pass": bool, "reasoning": str, "failure_type": str, "key_points": str}
    """
    if task_dir is None:
        from src.harness.config import RESULTS_DIR
        task_dir = RESULTS_DIR / task_id

    client_options = {"api_key": OPENAI_API_KEY}
    if OPENAI_BASE_URL:
        client_options["base_url"] = OPENAI_BASE_URL
    client = openai.OpenAI(**client_options)
    screenshots, actions = _load_trajectory(task_dir)

    if not screenshots:
        return {
            "pass": False,
            "reasoning": "No screenshots found in trajectory",
            "failure_type": "environment",
            "key_points": "",
            "image_records": [],
            "evaluator": "WebJudge",
            "judge_model": JUDGE_MODEL,
        }

    key_points = _stage1_key_points(client, task_description)
    filtered_screenshots, image_records = _stage2_filter_screenshots(
        client, task_description, screenshots, key_points
    )
    judgment = _stage3_judgment(
        client, task_description, key_points, filtered_screenshots, actions, image_records
    )

    judgment["evaluator"] = "WebJudge"
    judgment["judge_model"] = JUDGE_MODEL
    judgment["key_points"] = key_points
    judgment["image_records"] = image_records
    judgment["num_screenshots_total"] = len(screenshots)
    judgment["num_screenshots_filtered"] = len(filtered_screenshots)

    return judgment


def evaluate_official(trajectories_dir: Path, output_path: Path) -> Optional[Path]:
    """Run the official Online-Mind2Web evaluator (delegates to their run.py).

    Requires the Online-Mind2Web repo to be cloned in vendor/.
    Returns the path to the evaluation results file, or None if the evaluator is not available.
    """
    run_py = MIND2WEB_DIR / "src" / "run.py"
    if not run_py.exists():
        print(f"Official evaluator not found at {run_py}")
        return None

    output_path.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, str(run_py),
        "--mode", "WebJudge_Online_Mind2Web_eval",
        "--model", JUDGE_MODEL,
        "--trajectories_dir", str(trajectories_dir),
        "--output_path", str(output_path),
        "--num_worker", "1",
        "--score_threshold", str(JUDGE_SCORE_THRESHOLD),
    ]

    print(f"Running official evaluator: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)

    results = list(output_path.glob("*_auto_eval_results.json"))
    return results[0] if results else None
