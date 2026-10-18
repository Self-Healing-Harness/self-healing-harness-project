import json
from types import SimpleNamespace

import pytest

import src.harness.failure_classifier as classifier
from src.harness.failure_classifier import _extract_json, _jev_answer, _normalized_classification


def test_extract_and_normalize_fenced_classification():
    raw = _extract_json('```json\n{"failure_type":"grounding","confidence":1.4,"summary":"Wrong link","evidence":["Clicked Help"],"recommended_action":"Re-ground"}\n```')
    result = _normalized_classification(raw, "test-model")
    assert result["failure_type"] == "Grounding"
    assert result["confidence"] == 1.0
    assert result["evidence"] == ["Clicked Help"]


def test_normalization_rejects_unknown_type():
    with pytest.raises(ValueError, match="Unknown failure type"):
        _normalized_classification({"failure_type": "Other"}, "test-model")


def test_jev_uses_system_one_choice_question(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return json.dumps({
                "answers": {"failure_type": {
                    "type": "choice", "choice": "Grounding", "confidence": 0.8,
                    "probabilities": {"Environment": 0.1, "Reasoning": 0.1, "Grounding": 0.8, "Task/Judge": 0},
                }},
                "usage": {"input_tokens": 10, "output_tokens": 2},
            }).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data)
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(classifier, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(classifier.urllib.request, "urlopen", fake_urlopen)
    result = _jev_answer({"task": "click the correct button"})

    assert captured["url"].endswith("/api/v1/systemone")
    assert captured["payload"]["model"] == "typesafe/jev-1.13"
    assert set(captured["payload"]["questions"]["failure_type"]["criteria"]) == set(classifier.FAILURE_TYPES)
    assert result["failure_type"] == "Grounding"
    assert result["confidence"] == 0.8


def test_pi_only_classifier_does_not_call_jev(monkeypatch, tmp_path):
    task_dir = tmp_path / "task"
    task_dir.mkdir()
    (task_dir / "result.json").write_text(json.dumps({
        "task_id": "task", "task": "Complete the form", "status": "failed", "action_history": [],
    }))
    (task_dir / "evaluation.json").write_text(json.dumps({"pass": False, "reasoning": "The form was incomplete"}))
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({
            "failure_type": "Reasoning", "confidence": 0.9, "summary": "Stopped early",
            "evidence": ["The form was incomplete"], "recommended_action": "Verify every field",
        }))

    monkeypatch.setattr(classifier, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(classifier, "rebuild_classification_index", lambda: tmp_path / "index.json")
    monkeypatch.setattr(classifier.subprocess, "run", fake_run)
    monkeypatch.setattr(classifier, "_jev_answer", lambda *_args, **_kwargs: pytest.fail("JEV must not be called"))

    result = classifier.classify_failure_pi(task_dir, coding_model="gpt-5.6-sol")

    assert captured["command"][captured["command"].index("--provider") + 1] == "openai-codex"
    assert result["classification_engine"] == "pi"
    assert result["classifier"] == "Pi coding-agent session"
