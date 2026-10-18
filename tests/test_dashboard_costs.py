import json

from scripts.project_dashboard import _duration_seconds, _estimate_run_cost, _task_checkpoint_mode


def test_batch_cost_estimate_combines_agent_and_judge_ranges():
    pricing = {
        "source": "test",
        "fetchedAt": "2026-01-01T00:00:00Z",
        "models": {
            "agent/model": {"promptPerToken": 0.001, "completionPerToken": 0.002},
            "judge/model": {"promptPerToken": 0.003, "completionPerToken": 0.004},
        },
    }
    estimate = _estimate_run_cost(
        [{"difficulty": "easy"}],
        {"agent": "agent/model", "judge": "judge/model"},
        pricing,
    )

    assert estimate is not None
    assert estimate["agent"]["minimumUsd"] == 12.0
    assert estimate["agent"]["maximumUsd"] == 53.0
    assert estimate["judge"]["minimumUsd"] == 40.0
    assert estimate["judge"]["maximumUsd"] == 170.0
    assert estimate["minimumUsd"] == 52.0
    assert estimate["maximumUsd"] == 223.0
    assert estimate["kind"] == "estimated"


def test_batch_cost_estimate_requires_prices_for_both_models():
    assert _estimate_run_cost(
        [{"difficulty": "easy"}],
        {"agent": "missing", "judge": "also-missing"},
        {"models": {}},
    ) is None


def test_checkpoint_resumes_at_missing_judge_reasoning(tmp_path):
    assert _task_checkpoint_mode(tmp_path, resume=True) == "run"
    (tmp_path / "result.json").write_text("{}")
    assert _task_checkpoint_mode(tmp_path, resume=True) == "evaluate"
    (tmp_path / "evaluation.json").write_text(json.dumps({"pass": False, "reasoning": "Not completed"}))
    assert _task_checkpoint_mode(tmp_path, resume=True) == "skip"
    assert _task_checkpoint_mode(tmp_path, resume=False) == "run"


def test_duration_seconds_is_recorded_from_batch_timestamps():
    assert _duration_seconds("2026-01-01T00:00:00+00:00", "2026-01-01T00:02:03+00:00") == 123.0
