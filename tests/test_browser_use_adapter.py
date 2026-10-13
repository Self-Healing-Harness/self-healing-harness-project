import json
from pathlib import Path

from src.baselines.browser_use_adapter import history_to_steps, save_browser_use_result


def sample_history(screenshot: Path) -> dict:
    return {"history": [{
        "model_output": {
            "thinking": "Open the page",
            "next_goal": "Inspect plans",
            "action": [{"click": {"index": 3}}],
        },
        "result": [{"extracted_content": "Opened", "success": True}],
        "state": {
            "url": "https://example.com/plans",
            "screenshot_path": str(screenshot),
            "interacted_element": [{"tag_name": "a", "text": "Plans"}],
        },
    }]}


def test_history_to_steps_copies_screenshot_and_action(tmp_path: Path):
    screenshot = tmp_path / "source.png"
    screenshot.write_bytes(b"png")
    steps = history_to_steps(sample_history(screenshot), tmp_path / "trajectory")
    assert steps[0]["screenshot"] == "0000.png"
    assert json.loads(steps[0]["raw_action"])[0]["click"]["index"] == 3
    assert (tmp_path / "trajectory" / "0000.png").read_bytes() == b"png"


def test_save_result_tags_browser_use_and_keeps_final_answer(tmp_path: Path):
    screenshot = tmp_path / "source.png"
    screenshot.write_bytes(b"png")
    result = save_browser_use_result(
        tmp_path / "run", "task-1", "Compare plans", "https://example.com",
        sample_history(screenshot), status="done", model="openai/gpt-4o-mini",
    )
    assert result["schema_version"] == "online-mind2web-v2"
    assert result["agent"] == "browser_use"
    assert result["condition"] == "browser_use_no_healing"
    assert result["agent_final_answer"] == "Opened"
