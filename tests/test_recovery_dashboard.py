from scripts.project_dashboard import _past_batches, _past_runs, _recovery_pilot, _recovery_rules
from src.healing.cause_recovery import RECOVERY_INSTRUCTIONS


def test_recovery_dashboard_matches_completed_pilot():
    pilot = _recovery_pilot()

    assert pilot["available"] is True
    assert pilot["selected"] == 20
    assert pilot["completed"] == 20
    assert pilot["recovered"] + pilot["notRecovered"] == 20
    assert pilot["browserRecovered"] == pilot["recovered"]
    assert pilot["browserTotal"] == 20
    assert pilot["taskJudgeRecovered"] == 3
    assert pilot["taskJudgeTotal"] == 5
    assert pilot["providerBlocked"] == 0
    assert len(pilot["tasks"]) == 20


def test_recovery_dashboard_exposes_task_outcomes_and_som_counts():
    pilot = _recovery_pilot()
    browser_tasks = [task for task in pilot["tasks"] if task["mode"] == "browser_rerun"]

    assert {task["outcome"] for task in pilot["tasks"]} == {"recovered", "not-recovered"}
    assert all(task["somEnabled"] for task in browser_tasks)
    assert all(task["somCount"] > 0 for task in browser_tasks)
    assert len(browser_tasks) == 20
    assert {task["cause"] for task in pilot["tasks"]} == {
        "Environment", "Reasoning", "Grounding", "Task/Judge"
    }


def test_recovery_dashboard_pairs_original_and_recovery_runs():
    pilot = _recovery_pilot()

    assert all(task["originalRun"]["available"] for task in pilot["tasks"])
    assert all(task["originalRun"]["passed"] is False for task in pilot["tasks"])
    assert all(task["recoveryRun"]["available"] for task in pilot["tasks"])
    assert all(task["originalRun"]["reasoning"] for task in pilot["tasks"])
    assert all(task["recoveryRun"]["reasoning"] for task in pilot["tasks"])
    assert all(task["originalRun"]["runId"].startswith("browser_use/") for task in pilot["tasks"])
    assert all(task["recoveryRun"]["runId"].startswith("recovery_pilot/") for task in pilot["tasks"])
    assert all(
        all("stepIndex" in screenshot for screenshot in task["originalRun"]["screenshots"])
        for task in pilot["tasks"]
    )


def test_runs_view_has_a_twenty_task_recovery_batch():
    runs = _past_runs()
    batch = next(item for item in _past_batches(runs) if item["batchId"] == "recovery-pilot-20")

    assert batch["totalTasks"] == 20
    assert batch["completedTasks"] == 20
    assert len(batch["runIds"]) == 20
    assert all(run_id.startswith("recovery_pilot/") for run_id in batch["runIds"])


def test_dashboard_uses_the_canonical_recorded_recovery_policy():
    pilot = _recovery_pilot()
    methods = {method["cause"]: method for method in pilot["methods"]}
    rules = {rule["cause"]: rule for rule in _recovery_rules()}

    assert set(methods) == {"Environment", "Reasoning", "Grounding", "Task/Judge"}
    assert all(method["matchesRecordedPilot"] for method in methods.values())
    assert all(methods[cause]["pilotPolicy"] == RECOVERY_INSTRUCTIONS[cause] for cause in methods)
    assert all(rules[cause]["rule"] == RECOVERY_INSTRUCTIONS[cause] for cause in rules)


def test_reasoning_recovery_versions_are_paired_in_dashboard():
    pilot = _recovery_pilot()
    reasoning_tasks = [task for task in pilot["tasks"] if task["cause"] == "Reasoning"]

    assert pilot["reasoningVersions"]["v1"]["recovered"] == 1
    assert pilot["reasoningVersions"]["v2"]["completed"] == 5
    assert pilot["reasoningVersions"]["v2"]["recovered"] == 0
    assert pilot["reasoningVersions"]["v1_30"]["browserRuns"] == 5
    assert pilot["reasoningVersions"]["v1_30"]["scoreable"] == 4
    assert pilot["reasoningVersions"]["v1_30"]["recovered"] == 2
    assert pilot["reasoningVersions"]["v1_30"]["evaluationsPending"] == 0
    assert pilot["reasoningVersions"]["v1_30"]["providerExcluded"] == 1
    assert pilot["reasoningVersions"]["v1_30"]["evaluationMode"] == "sequential_saved_trajectory"
    assert all(task["reasoningV2Run"]["available"] for task in reasoning_tasks)
    assert all(task["reasoningV2Run"]["checklistValidation"] for task in reasoning_tasks)


def test_same_reasoning_checklist_is_audited_across_all_three_runs():
    pilot = _recovery_pilot()
    versions = pilot["reasoningVersions"]
    reasoning_tasks = [task for task in pilot["tasks"] if task["cause"] == "Reasoning"]

    assert pilot["reasoningChecklistAudit"]["available"] is True
    assert versions["original"]["requirements_complete"] == 20
    assert versions["v1"]["requirements_complete"] == 19
    assert versions["v2"]["requirements_complete"] == 15
    assert all(versions[key]["requirements_total"] == 29 for key in ("original", "v1", "v2"))
    assert all(task["originalRun"]["checklistAudit"] for task in reasoning_tasks)
    assert all(task["recoveryRun"]["checklistAudit"] for task in reasoning_tasks)
    assert all(task["reasoningV2Run"]["checklistAudit"] for task in reasoning_tasks)


def test_recovery_showcase_separates_twenty_task_method_and_reasoning_method():
    methods = _recovery_pilot()["recoveryMethods"]

    assert [(method["id"], method["selected"]) for method in methods] == [
        ("method-1", 20), ("method-1-30", 5), ("method-1-50", 2), ("method-2", 5)
    ]
    assert [item["selected"] for item in methods[0]["causes"]] == [5, 5, 5, 5]
    assert [item["cause"] for item in methods[1]["causes"]] == ["Reasoning"]
    assert [item["cause"] for item in methods[2]["causes"]] == ["Reasoning"]
    assert [item["cause"] for item in methods[3]["causes"]] == ["Reasoning"]


def test_dashboard_monitors_reasoning_50_step_provider_exclusions():
    version = _recovery_pilot()["reasoningVersions"]["v1_50"]

    assert version["browserRuns"] == 2
    assert version["scoreable"] == 0
    assert version["providerExcluded"] == 2
    assert version["maxSteps"] == 50


def test_runs_view_has_reasoning_v2_batch():
    batch = next(item for item in _past_batches(_past_runs()) if item["batchId"] == "reasoning-recovery-v2")

    assert batch["totalTasks"] == 5
    assert batch["completedTasks"] == 5
    assert batch["passedTasks"] == 0
    assert batch["failedTasks"] == 5


def test_runs_view_monitors_reasoning_30_step_budget_batch():
    batch = next(item for item in _past_batches(_past_runs()) if item["batchId"] == "reasoning-recovery-30-steps")

    assert batch["totalTasks"] == 5
    assert batch["availableTasks"] == 5
    assert batch["passedTasks"] == 2
    assert batch["recoveryVersion"] == "reasoning-v1-prompt-only-30-steps"


def test_runs_view_monitors_reasoning_50_step_follow_up():
    batch = next(item for item in _past_batches(_past_runs()) if item["batchId"] == "reasoning-recovery-50-steps")

    assert batch["totalTasks"] == 2
    assert batch["availableTasks"] == 2
    assert batch["completedTasks"] == 0
    assert batch["providerBlocked"] == 2
    assert batch["status"] == "provider-blocked"
