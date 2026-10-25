import pytest

from src.healing.cause_recovery import (
    RECOVERY_INSTRUCTIONS, RECOVERY_METHODS, recovery_instructions, recovery_max_steps, recovery_mode,
)


def test_every_human_cause_has_a_bounded_recovery():
    assert set(RECOVERY_INSTRUCTIONS) == {
        "Environment", "Reasoning", "Grounding", "Insufficient Budget", "Task/Judge", "Success!", "Successed",
    }
    assert all(RECOVERY_INSTRUCTIONS.values())
    assert set(RECOVERY_METHODS) == set(RECOVERY_INSTRUCTIONS)
    assert all(RECOVERY_METHODS[cause]["steps"] for cause in RECOVERY_METHODS)
    assert all(RECOVERY_METHODS[cause]["stop"] for cause in RECOVERY_METHODS)


def test_recovery_modes_follow_the_finalized_human_taxonomy():
    assert recovery_mode("Task/Judge") == "browser_rerun"
    assert recovery_mode("Grounding") == "browser_rerun"
    assert recovery_mode("Insufficient Budget") == "browser_rerun"
    assert recovery_max_steps("Insufficient Budget") == 30
    assert recovery_mode("Success!") == "judge_only"
    assert recovery_mode("Successed") == "judge_only"


def test_unknown_cause_is_rejected():
    with pytest.raises(ValueError):
        recovery_instructions("Other")
