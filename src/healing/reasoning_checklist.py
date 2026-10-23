"""Mechanical evidence gate for the version-2 Reasoning recovery method."""
from __future__ import annotations

import re
from typing import Any

LEDGER_START = "EVIDENCE_LEDGER"
LEDGER_END = "END_EVIDENCE_LEDGER"
LEDGER_LINE = re.compile(
    r"^\[(R\d+)\]\s+(VERIFIED|UNVERIFIED)\s*\|\s*STEP\s+(\d+|NONE)\s*\|\s*(.+)$",
    re.IGNORECASE,
)


def checklist_prompt(requirements: list[dict[str, str]]) -> str:
    """Build the exact prompt contract used by Reasoning recovery v2."""
    checklist = "\n".join(f"- [{item['id']}] {item['text']}" for item in requirements)
    ledger = "\n".join(
        f"[{item['id']}] VERIFIED|UNVERIFIED | STEP <number|NONE> | <visible evidence or limitation>"
        for item in requirements
    )
    return (
        "MECHANICALLY ENFORCED REQUIREMENT CHECKLIST:\n"
        f"{checklist}\n\n"
        "Before calling done, inspect every requirement. Your final answer MUST end with the exact ledger "
        "format below. VERIFIED requires a screenshot step where the evidence is visible. Use UNVERIFIED "
        "and do not claim success when evidence is missing. The harness rejects success if an item is "
        "missing, unverified, references a nonexistent step, or references a step without a screenshot.\n\n"
        f"{LEDGER_START}\n{ledger}\n{LEDGER_END}"
    )


def validate_evidence_ledger(
    requirements: list[dict[str, str]], final_answer: str | None, action_history: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validate completeness and screenshot-backed step references without model judgment."""
    answer = str(final_answer or "")
    body = answer.split(LEDGER_START, 1)[1].split(LEDGER_END, 1)[0] if (
        LEDGER_START in answer and LEDGER_END in answer
    ) else ""
    parsed: dict[str, dict[str, Any]] = {}
    duplicate_ids: set[str] = set()
    for raw_line in body.splitlines():
        match = LEDGER_LINE.match(raw_line.strip())
        if not match:
            continue
        requirement_id, status, step_value, evidence = match.groups()
        requirement_id = requirement_id.upper()
        if requirement_id in parsed:
            duplicate_ids.add(requirement_id)
        parsed[requirement_id] = {
            "status": status.upper(),
            "step": None if step_value.upper() == "NONE" else int(step_value),
            "evidence": evidence.strip(),
        }

    steps = {int(step.get("step", index)): step for index, step in enumerate(action_history)}
    results = []
    for requirement in requirements:
        requirement_id = requirement["id"]
        entry = parsed.get(requirement_id)
        reasons = []
        if entry is None:
            reasons.append("missing ledger entry")
        else:
            if entry["status"] != "VERIFIED":
                reasons.append("not verified")
            if entry["step"] not in steps:
                reasons.append("referenced step does not exist")
            elif not steps[entry["step"]].get("screenshot"):
                reasons.append("referenced step has no screenshot")
            if len(entry["evidence"]) < 8:
                reasons.append("evidence description is empty or too short")
            if requirement_id in duplicate_ids:
                reasons.append("duplicate ledger entry")
        results.append({
            **requirement,
            "status": entry["status"] if entry else "MISSING",
            "step": entry["step"] if entry else None,
            "evidence": entry["evidence"] if entry else "",
            "passed": not reasons,
            "reasons": reasons,
        })

    expected_ids = {item["id"] for item in requirements}
    unexpected_ids = sorted(set(parsed) - expected_ids)
    gate_passed = bool(results) and all(item["passed"] for item in results) and not unexpected_ids
    return {
        "version": "reasoning-v2-mechanical-checklist",
        "gate_passed": gate_passed,
        "ledger_present": bool(body),
        "requirements_total": len(results),
        "requirements_verified": sum(item["passed"] for item in results),
        "unexpected_ids": unexpected_ids,
        "items": results,
    }
