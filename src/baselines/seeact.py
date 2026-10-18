"""Pinned SeeAct baseline integration for Online-Mind2Web.

This wrapper preserves SeeAct's prediction/grounding/execution loop while:
- routing its model calls through this project's OpenAI-compatible endpoint,
- enforcing a fixed action budget and reproducible settings,
- capturing Online-Mind2Web v2 trajectories, and
- adding no harness-level healing or retries.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Optional

import openai

from src.baselines.seeact_adapter import build_step, format_action, save_result
from src.harness.config import (
    MAX_STEPS,
    MODEL_TEMPERATURE,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    RESULTS_DIR,
    SCREENSHOT_HEIGHT,
    SCREENSHOT_WIDTH,
    SEEACT_GROUNDING_STRATEGY,
    SEEACT_HEADLESS,
    SEEACT_MODEL,
)


class OpenAICompatibleSeeActEngine:
    """Minimal SeeAct engine bridge supporting OpenAI and OpenRouter endpoints."""

    def __init__(self, model: str, temperature: float = MODEL_TEMPERATURE):
        options: dict[str, Any] = {"api_key": OPENAI_API_KEY}
        if OPENAI_BASE_URL:
            options["base_url"] = OPENAI_BASE_URL
        self.client = openai.OpenAI(**options)
        self.model = model
        self.temperature = temperature
        self.current_step = 0
        self.calls: list[dict[str, Any]] = []

    @staticmethod
    def _image_data(path: str) -> str:
        data = base64.b64encode(Path(path).read_bytes()).decode("utf-8")
        return f"data:image/png;base64,{data}"

    def generate(
        self,
        prompt: list[str],
        image_path: str,
        turn_number: int = 0,
        ouput_0: Optional[str] = None,
        max_new_tokens: int = 2048,
        **_: Any,
    ) -> str:
        system, question, grounding = prompt
        call_record = {
            "step": self.current_step,
            "stage": "grounding" if turn_number == 1 else "action_generation",
            "system_prompt": system,
            "user_prompt": grounding if turn_number == 1 else question,
            "task_prompt": question,
            "prior_model_output": ouput_0 if turn_number == 1 else None,
            "screenshot": Path(image_path).name,
            "max_tokens": max_new_tokens,
            "response": None,
            "error": None,
        }
        self.calls.append(call_record)
        image = {"type": "image_url", "image_url": {"url": self._image_data(image_path), "detail": "high"}}
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": [{"type": "text", "text": question}, image]},
        ]
        if turn_number == 1:
            messages.extend([
                {"role": "assistant", "content": ouput_0 or ""},
                {"role": "user", "content": grounding},
            ])
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=max_new_tokens,
            )
            output = (response.choices[0].message.content or "").strip()
            call_record["response"] = output
            return output
        except Exception as error:
            call_record["error"] = f"{type(error).__name__}: {error}"
            raise


def seeact_available() -> tuple[bool, str]:
    """Report whether the pinned package can be imported."""
    try:
        import importlib.metadata
        import seeact  # noqa: F401
        version = importlib.metadata.version("seeact")
        return version == "0.2.9.0", version
    except Exception as error:
        return False, str(error)


async def run_seeact_task(
    task_id: str,
    task_description: str,
    start_url: str,
    *,
    max_steps: int = MAX_STEPS,
    headless: bool = SEEACT_HEADLESS,
    model: str = SEEACT_MODEL,
    grounding_strategy: str = SEEACT_GROUNDING_STRATEGY,
) -> dict[str, Any]:
    """Run one frozen, no-healing SeeAct task and save a v2 trajectory."""
    try:
        import seeact.agent as seeact_agent_module
        from seeact.agent import SeeActAgent
    except ImportError as error:
        raise RuntimeError("SeeAct is not installed. Run 'bash scripts/setup.sh'.") from error

    task_dir = RESULTS_DIR / task_id
    trajectory_dir = task_dir / "trajectory"
    trajectory_dir.mkdir(parents=True, exist_ok=True)
    for previous_screenshot in trajectory_dir.glob("*.png"):
        previous_screenshot.unlink()
    raw_dir = task_dir / "seeact_raw"
    steps: list[dict[str, Any]] = []
    agent = None
    run_error = None

    # SeeAct 0.2.9 hard-codes headed Chromium in its helper. Keep its browser
    # behavior but honor this experiment's pinned headless setting.
    async def launch_browser(playwright, headless=False, args=None):
        return await playwright.chromium.launch(headless=headless, args=args or [])

    seeact_agent_module.normal_launch_async = launch_browser

    constructor_model = "gpt-4o-mini"  # accepted by SeeAct's factory; replaced below by our endpoint bridge
    agent = SeeActAgent(
        save_file_dir=str(raw_dir),
        default_task=task_description,
        default_website=start_url,
        grounding_strategy=grounding_strategy,
        max_auto_op=max_steps,
        headless=headless,
        viewport={"width": SCREENSHOT_WIDTH, "height": SCREENSHOT_HEIGHT},
        model=constructor_model,
        temperature=MODEL_TEMPERATURE,
    )
    agent.engine = OpenAICompatibleSeeActEngine(model=model, temperature=MODEL_TEMPERATURE)

    try:
        await agent.start(headless=headless, website=start_url)
        initial_name = "0000.png"
        await agent.page.screenshot(path=str(trajectory_dir / initial_name))
        steps.append(build_step(
            0, initial_name, agent.page.url,
            f"page -> NAVIGATE -> Initial navigation to {start_url}", "SUCCESS",
            {"action_generation": "Navigate to the starting website."},
        ))

        for step_number in range(1, max_steps + 1):
            agent.engine.current_step = step_number
            prediction = await agent.predict()
            if prediction is None:
                break
            execution_status = await agent.execute(prediction)
            try:
                await agent.page.wait_for_timeout(500)
            except Exception:
                pass
            screenshot_name = f"{step_number:04d}.png"
            await agent.page.screenshot(path=str(trajectory_dir / screenshot_name))
            executed = agent.taken_actions[-1] if agent.taken_actions else str(prediction.get("action", "NONE"))
            steps.append(build_step(
                step_number,
                screenshot_name,
                agent.page.url,
                format_action(prediction, executed, error=execution_status != 0),
                "FAILED" if execution_status else "SUCCESS",
                prediction,
            ))
            print(f"SeeAct step {step_number}/{max_steps}: {executed}", flush=True)
            if agent.complete_flag or str(prediction.get("action", "")).upper() == "TERMINATE":
                break

        status = "done" if agent.complete_flag else "incomplete"
    except Exception as error:
        run_error = f"{type(error).__name__}: {error}"
        print(f"SeeAct run error: {run_error}", flush=True)
        status = "error"
    finally:
        if agent is not None:
            try:
                await agent.stop()
            except Exception as stop_error:
                if run_error is None:
                    run_error = f"Cleanup error: {stop_error}"
            try:
                browser = agent.session_control.get("browser")
                if browser:
                    await browser.close()
                if getattr(agent, "playwright", None):
                    await agent.playwright.stop()
            except Exception:
                pass

    result = save_result(
        task_dir, task_id, task_description, start_url, steps,
        status=status, model=model, grounding_strategy=grounding_strategy, error=run_error,
        model_calls=agent.engine.calls if agent is not None else [],
        run_config={"max_steps": max_steps, "headless": headless, "temperature": MODEL_TEMPERATURE},
    )
    return {"task_id": task_id, "task": task_description, "steps": steps, "status": status, "result": result}
