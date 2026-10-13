import json
from pathlib import Path

from src.baselines.seeact_adapter import build_step, format_action, save_result


def test_format_action_retains_seeact_action_and_value():
    prediction = {"action": "TYPE", "value": "SeeAct", "action_generation": "Use search"}
    assert format_action(prediction, "[input] Search -> TYPE") == "[input] Search -> TYPE: SeeAct"


def test_build_step_preserves_reasoning_and_grounding():
    prediction = {"action": "CLICK", "value": "None", "action_generation": "Open it", "action_grounding": "ELEMENT: B"}
    step = build_step(1, "0001.png", "https://example.com", "[a] Link -> CLICK", "SUCCESS", prediction)
    assert step["step"] == 1
    assert step["thought"] == "Open it"
    assert step["grounding"] == "ELEMENT: B"
    assert step["raw_action"] == "CLICK"


def test_save_result_tags_no_healing_seeact_condition(tmp_path: Path):
    steps = [build_step(0, "0000.png", "https://example.com", "page -> NAVIGATE", "SUCCESS")]
    result = save_result(
        tmp_path, "task-1", "Example", "https://example.com", steps,
        status="incomplete", model="openai/gpt-4o-mini", grounding_strategy="text_choice_som",
    )
    saved = json.loads((tmp_path / "result.json").read_text())
    assert result == saved
    assert saved["schema_version"] == "online-mind2web-v2"
    assert saved["agent"] == "seeact"
    assert saved["condition"] == "baseline_no_healing"
    assert saved["healing_enabled"] is False
    assert saved["agent_version"] == "0.2.9.0"
    assert len(saved["agent_source_commit"]) == 40


def test_save_result_uses_say_value_as_final_answer(tmp_path: Path):
    steps = [
        build_step(
            1,
            "0001.png",
            "https://example.com",
            "page -> SAY -> Finished",
            "SUCCESS",
            {"action": "SAY", "value": "Finished"},
        )
    ]
    result = save_result(
        tmp_path, "task-2", "Example", "https://example.com", steps,
        status="done", model="gpt-4o-mini", grounding_strategy="text_choice_som",
    )
    assert result["agent_final_answer"] == "Finished"
