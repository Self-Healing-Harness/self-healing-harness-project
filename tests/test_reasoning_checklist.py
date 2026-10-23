from src.healing.reasoning_checklist import checklist_prompt, validate_evidence_ledger


REQUIREMENTS = [
    {"id": "R1", "text": "First requirement"},
    {"id": "R2", "text": "Second requirement"},
]


def test_prompt_contains_fixed_checklist_and_ledger_contract():
    prompt = checklist_prompt(REQUIREMENTS)
    assert "[R1] First requirement" in prompt
    assert "EVIDENCE_LEDGER" in prompt
    assert "END_EVIDENCE_LEDGER" in prompt


def test_gate_accepts_complete_screenshot_backed_ledger():
    answer = """Done.
EVIDENCE_LEDGER
[R1] VERIFIED | STEP 1 | First item is visibly selected
[R2] VERIFIED | STEP 2 | Second item is visibly selected
END_EVIDENCE_LEDGER"""
    history = [{"step": 1, "screenshot": "0001.png"}, {"step": 2, "screenshot": "0002.png"}]
    result = validate_evidence_ledger(REQUIREMENTS, answer, history)
    assert result["gate_passed"] is True
    assert result["requirements_verified"] == 2


def test_gate_rejects_missing_unverified_or_unbacked_items():
    answer = """EVIDENCE_LEDGER
[R1] VERIFIED | STEP 9 | Claimed evidence at missing step
[R2] UNVERIFIED | STEP NONE | Could not verify this item
END_EVIDENCE_LEDGER"""
    result = validate_evidence_ledger(REQUIREMENTS, answer, [{"step": 1, "screenshot": "0001.png"}])
    assert result["gate_passed"] is False
    assert result["requirements_verified"] == 0
