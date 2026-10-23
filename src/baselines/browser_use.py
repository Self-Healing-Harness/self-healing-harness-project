"""Browser Use comparison harness for Online-Mind2Web tasks."""
from __future__ import annotations

from importlib import metadata
from pathlib import Path
from typing import Any, Optional

from src.baselines.browser_use_adapter import BROWSER_USE_VERSION, save_browser_use_result
from src.harness.config import (
    BROWSER_USE_HEADLESS,
    BROWSER_USE_MODEL,
    MAX_STEPS,
    MODEL_TEMPERATURE,
    OPENROUTER_API_KEY,
    RESULTS_DIR,
    SCREENSHOT_HEIGHT,
    SCREENSHOT_WIDTH,
)


def browser_use_available() -> tuple[bool, str]:
    """Report whether the pinned Browser Use package is importable."""
    try:
        import browser_use  # noqa: F401
        version = metadata.version("browser-use")
        return version == BROWSER_USE_VERSION, version
    except Exception as error:
        return False, str(error)


async def run_browser_use_task(
    task_id: str,
    task_description: str,
    start_url: str,
    *,
    reference_length: Optional[int] = None,
    max_steps: int = MAX_STEPS,
    headless: bool = BROWSER_USE_HEADLESS,
    model: str = BROWSER_USE_MODEL,
    task_dir: Optional[Path] = None,
    recovery_instructions: Optional[str] = None,
    condition: str = "browser_use_no_healing",
    recovery_metadata: Optional[dict[str, Any]] = None,
    som_overlay: bool = False,
) -> dict[str, Any]:
    """Run Browser Use locally with OpenRouter and save an isolated v2 trajectory."""
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OpenRouter API key missing; set OPENROUTER_API_KEY or use an sk-or-* OPENAI_API_KEY")
    try:
        from browser_use import Agent, Browser, ChatOpenRouter
    except ImportError as error:
        raise RuntimeError("Browser Use is not installed. Use Python 3.11+ and run 'bash scripts/setup.sh'.") from error

    task_dir = task_dir or RESULTS_DIR / "browser_use" / task_id
    browser_options = dict(
        headless=headless,
        window_size={"width": SCREENSHOT_WIDTH, "height": SCREENSHOT_HEIGHT},
        keep_alive=False,
    )
    if som_overlay:
        browser_options.update(highlight_elements=True, filter_highlight_ids=False, dom_highlight_elements=False)
    browser = Browser(**browser_options)
    llm = ChatOpenRouter(
        model=model,
        api_key=OPENROUTER_API_KEY,
        temperature=MODEL_TEMPERATURE,
        seed=0,
        max_retries=3,
    )
    prompt = (
        f"Start at {start_url} and complete this task: {task_description}\n"
        "Do not complete purchases, send messages, create accounts, or make irreversible submissions. "
        "Stop immediately before any such final action."
    )
    if recovery_instructions:
        prompt += f"\n\nDETERMINISTIC RECOVERY INSTRUCTIONS:\n{recovery_instructions}"
    dom_snapshots: dict[int, list[dict[str, Any]]] = {}

    def capture_dom_snapshot(browser_state, _model_output, step_number: int) -> None:
        """Retain bounded interactive DOM candidates for screenshot review."""
        selector_map = getattr(getattr(browser_state, "dom_state", None), "selector_map", {}) or {}
        elements = []
        keep_attributes = {"id", "class", "name", "role", "aria-label", "placeholder", "title", "type", "href"}
        for selector_index, node in list(selector_map.items())[:1000]:
            position = getattr(node, "absolute_position", None)
            if position is None:
                continue
            attributes = {
                key: str(value)[:500]
                for key, value in (getattr(node, "attributes", {}) or {}).items()
                if key in keep_attributes
            }
            ax_node = getattr(node, "ax_node", None)
            elements.append({
                "selectorIndex": selector_index,
                "bounds": {
                    "x": position.x, "y": position.y,
                    "width": position.width, "height": position.height,
                },
                "tag": getattr(node, "node_name", ""),
                "accessibleName": getattr(ax_node, "name", "") if ax_node else "",
                "attributes": attributes,
                "backendNodeId": getattr(node, "backend_node_id", None),
                "xpath": getattr(node, "xpath", ""),
            })
        dom_snapshots[int(step_number)] = elements

    agent = Agent(
        task=prompt,
        task_id=task_id,
        llm=llm,
        browser=browser,
        use_vision=True,
        use_judge=False,
        max_actions_per_step=1,
        calculate_cost=True,
        source="self-healing-harness",
        register_new_step_callback=capture_dom_snapshot,
    )
    history = None
    run_error = None
    try:
        history = await agent.run(max_steps=max_steps)
        status = "done" if history.is_done() else "incomplete"
    except Exception as error:
        run_error = f"{type(error).__name__}: {error}"
        history = getattr(agent, "history", None)
        status = "error"
        print(f"Browser Use run error: {run_error}", flush=True)
    finally:
        try:
            await browser.stop()
        except Exception:
            pass

    result = save_browser_use_result(
        task_dir,
        task_id,
        task_description,
        start_url,
        history,
        status=status,
        model=model,
        error=run_error,
        reference_length=reference_length,
        run_config={
            "max_steps": max_steps,
            "headless": headless,
            "temperature": MODEL_TEMPERATURE,
            "max_actions_per_step": 1,
            "provider": "openrouter",
            "dom_snapshot_capture": "bounded_interactive_selector_map",
            "som_overlay_enabled": som_overlay,
            "som_overlay_agent_view": "browser_use_python_highlights" if som_overlay else None,
            "som_overlay_recording": "trajectory_som" if som_overlay else None,
        },
        dom_snapshots=dom_snapshots,
        condition=condition,
        healing_enabled=condition != "browser_use_no_healing",
        recovery_metadata=recovery_metadata,
        som_overlay=som_overlay,
    )
    return {"task_id": task_id, "status": status, "steps": result["action_history"], "result": result}
