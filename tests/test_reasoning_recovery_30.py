from scripts.run_reasoning_recovery_30_task import MAX_STEPS, VERSION
from src.healing.cause_recovery import recovery_instructions


def test_reasoning_30_condition_changes_budget_not_policy():
    assert MAX_STEPS == 30
    assert VERSION == "reasoning-v1-prompt-only-30-steps"
    assert recovery_instructions("Reasoning") == (
        "First convert every explicit task requirement into a checklist. Plan around the normal action budget. "
        "Do not finish until each checklist item has visible evidence or is explicitly marked unavailable. "
        "Do not add assumptions or task-specific facts not present in the task."
    )
