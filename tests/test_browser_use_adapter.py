import json
from pathlib import Path

from PIL import Image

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


def test_save_result_tags_recovery_without_changing_baseline_defaults(tmp_path: Path):
    screenshot = tmp_path / "source.png"
    screenshot.write_bytes(b"png")
    result = save_browser_use_result(
        tmp_path / "run", "task-1", "Compare plans", "https://example.com",
        sample_history(screenshot), status="done", model="openai/gpt-4o-mini",
        condition="browser_use_deterministic_recovery", healing_enabled=True,
        recovery_metadata={"human_cause": "Grounding", "retry_count": 1},
    )
    assert result["condition"] == "browser_use_deterministic_recovery"
    assert result["healing_enabled"] is True
    assert result["recovery"] == {"human_cause": "Grounding", "retry_count": 1}


def test_save_result_records_som_overlay_separately(tmp_path: Path):
    screenshot = tmp_path / "source.png"
    Image.new("RGB", (100, 80), "white").save(screenshot)
    result = save_browser_use_result(
        tmp_path / "run", "task-1", "Compare plans", "https://example.com",
        sample_history(screenshot), status="done", model="openai/gpt-4o-mini",
        dom_snapshots={0: [{
            "selectorIndex": 3,
            "bounds": {"x": 10, "y": 12, "width": 30, "height": 20},
            "tag": "BUTTON",
        }]},
        condition="browser_use_deterministic_recovery", healing_enabled=True,
        som_overlay=True,
    )
    assert result["som_overlay_enabled"] is True
    assert result["action_history"][0]["som_screenshot"] == "0000.png"
    assert result["action_history"][0]["som_element_count"] == 1
    assert (tmp_path / "run/trajectory_som/0000.png").is_file()
