import json
from pathlib import Path

from scripts.run_reasoning_recovery_50_task import MAX_STEPS, VERSION
from src.healing.cause_recovery import recovery_instructions

PROJECT_ROOT = Path(__file__).parent.parent


def test_reasoning_50_condition_changes_only_budget_from_30_step_failures():
    assert MAX_STEPS == 50
    assert VERSION == "reasoning-v1-prompt-only-50-steps"
    assert recovery_instructions("Reasoning") == (
        "First convert every explicit task requirement into a checklist. Plan around the normal action budget. "
        "Do not finish until each checklist item has visible evidence or is explicitly marked unavailable. "
        "Do not add assumptions or task-specific facts not present in the task."
    )


def test_reasoning_50_selection_is_exactly_scoreable_30_step_failures():
    summary = json.loads((PROJECT_ROOT / "experiments/recovery_reasoning_30_steps_results.json").read_text())
    eligible = {
        item["task_id"] for item in summary["records"]
        if item.get("valid_for_effectiveness") is True and item.get("recovered") is False
    }

    assert eligible == {
        "fe33894188d20d7469f37a9fd855e7ff",
        "1b867afecf072cb877ebfa4069263746",
    }
