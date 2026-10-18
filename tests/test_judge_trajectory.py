import json

from src.harness.judge import _load_trajectory


def test_load_v2_trajectory_skips_steps_without_screenshots(tmp_path):
    task_dir = tmp_path / "task"
    trajectory = task_dir / "trajectory"
    trajectory.mkdir(parents=True)
    (trajectory / "0001.png").write_bytes(b"png")
    (task_dir / "result.json").write_text(json.dumps({
        "schema_version": "online-mind2web-v2",
        "action_history": [
            {"action": "initial state", "screenshot": None},
            {"action": "click", "screenshot": "0001.png"},
            {"action": "missing image", "screenshot": "missing.png"},
        ],
    }))

    screenshots, actions = _load_trajectory(task_dir)

    assert screenshots == [trajectory / "0001.png"]
    assert actions == ["initial state", "click", "missing image"]
