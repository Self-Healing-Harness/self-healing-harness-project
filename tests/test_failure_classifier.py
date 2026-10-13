import pytest

from src.harness.failure_classifier import _extract_json, _normalized_classification


def test_extract_and_normalize_fenced_classification():
    raw = _extract_json('```json\n{"failure_type":"grounding","confidence":1.4,"summary":"Wrong link","evidence":["Clicked Help"],"recommended_action":"Re-ground"}\n```')
    result = _normalized_classification(raw, "test-model")
    assert result["failure_type"] == "Grounding"
    assert result["confidence"] == 1.0
    assert result["evidence"] == ["Clicked Help"]


def test_normalization_rejects_unknown_type():
    with pytest.raises(ValueError, match="Unknown failure type"):
        _normalized_classification({"failure_type": "Other"}, "test-model")
