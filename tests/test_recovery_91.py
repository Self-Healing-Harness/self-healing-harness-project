import json
from collections import Counter
from pathlib import Path


PROJECT_ROOT = Path(__file__).parent.parent


def test_recovery_91_covers_every_current_webjudge_failure():
    cohort = json.loads((PROJECT_ROOT / "data" / "recovery_91.json").read_text())

    assert cohort["selected_tasks"] == 91
    assert cohort["baseline_passes"] == 50
    assert cohort["baseline_failures"] == 41
    assert cohort["recoverable_tasks"] == 41
    assert cohort["excluded"] == []
    assert len({task["task_id"] for task in cohort["tasks"]}) == 41
    assert Counter(task["cause"] for task in cohort["tasks"]) == {
        "Insufficient Budget": 10,
        "Reasoning": 9,
        "Environment": 8,
        "Grounding": 8,
        "Task/Judge": 4,
        "Success!": 1,
        "Successed": 1,
    }


def test_budget_and_human_success_cases_are_routed_separately():
    cohort = json.loads((PROJECT_ROOT / "data" / "recovery_91.json").read_text())
    budget = [task for task in cohort["tasks"] if task["cause"] == "Insufficient Budget"]
    adjudicated = [task for task in cohort["tasks"] if task["cause"] in {"Success!", "Successed"}]

    assert len(budget) == 10
    assert all(task["mode"] == "browser_rerun" and task["max_steps"] == 30 for task in budget)
    assert len(adjudicated) == 2
    assert all(task["mode"] == "judge_only" and task["max_steps"] is None for task in adjudicated)
