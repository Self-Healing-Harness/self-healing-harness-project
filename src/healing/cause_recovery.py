"""Deterministic recovery instructions selected from audited human labels."""
from __future__ import annotations

from typing import Final


RECOVERY_METHODS: Final[dict[str, dict[str, object]]] = {
    "Environment": {
        "summary": "One reload with a persistent-access-block stop rule",
        "steps": (
            "Reload the page once when it does not load.",
            "Check for an access control, CAPTCHA, login wall, regional restriction, or unavailable-content notice.",
            "Continue only when the blocker clears and verify the requested result before finishing.",
        ),
        "stop": "Stop immediately when the environment or access blocker remains; never bypass it.",
        "instruction": (
            "If the page does not load, reload it once. If an access control, CAPTCHA, login wall, "
            "regional restriction, or unavailable-content notice remains, do not bypass it and stop. "
            "Otherwise continue normally and verify the requested result before finishing."
        ),
    },
    "Reasoning": {
        "summary": "Requirement checklist with visible-evidence completion gate",
        "steps": (
            "Convert every explicit task requirement into a checklist.",
            "Plan and execute within the normal action budget.",
            "Require visible evidence for every item or explicitly mark it unavailable.",
            "Do not introduce assumptions or facts absent from the task.",
        ),
        "stop": "Do not finish while a checklist item lacks evidence; stop when the normal action budget is exhausted.",
        "instruction": (
            "First convert every explicit task requirement into a checklist. Plan around the normal "
            "action budget. Do not finish until each checklist item has visible evidence or is explicitly "
            "marked unavailable. Do not add assumptions or task-specific facts not present in the task."
        ),
    },
    "Grounding": {
        "summary": "Verify page state, refresh structure, and semantically retarget once",
        "steps": (
            "Verify the expected page-state change after every action.",
            "Refresh the page structure after a failed interaction.",
            "Retarget by accessible role, name, label, or visible text instead of a stale numeric index.",
            "Make at most one corrected attempt for the blocked action.",
        ),
        "stop": "Stop when the same page-state mismatch occurs twice.",
        "instruction": (
            "After every action, verify the expected page-state change. If an interaction fails, refresh "
            "the page structure and retarget by accessible role, name, label, or visible text; never repeat "
            "the same stale numeric index. Make at most one corrected attempt for the blocked action and "
            "stop if the same state mismatch occurs twice."
        ),
    },
    "Insufficient Budget": {
        "summary": "Requirement checklist with a bounded 30-step budget",
        "steps": (
            "Convert every explicit task requirement into a checklist.",
            "Resume with a 30-step ceiling instead of the baseline 15-step ceiling.",
            "Prioritize unmet constraints and reserve the final steps for verification.",
            "Require visible evidence for every completed checklist item.",
        ),
        "stop": "Stop at 30 steps or when every requirement has verified evidence.",
        "instruction": (
            "First convert every explicit task requirement into a checklist. You have a maximum of 30 "
            "steps. Prioritize unmet constraints, reserve enough steps to verify the final result, and do "
            "not finish until every checklist item has visible evidence or is explicitly unavailable."
        ),
        "mode": "browser_rerun",
        "max_steps": 30,
    },
    "Task/Judge": {
        "summary": "Clean evidence-gated browser rerun",
        "steps": (
            "Rerun the browser task once from a clean state.",
            "Turn every requested constraint into an evidence checklist.",
            "Require visible screenshot or recorded page-state evidence for every reported result.",
            "Do not infer items absent from the recorded evidence.",
        ),
        "stop": "Stop and report the limitation when the task remains ambiguous, impossible, or unsupported.",
        "instruction": (
            "Rerun the browser task once from a clean state. Turn every requested constraint into an "
            "evidence checklist and require visible page evidence for every reported result. Do not infer "
            "items that are absent from the recorded screenshots or page state. If the task is ambiguous, "
            "impossible, or still unsupported after the bounded rerun, stop and report that limitation."
        ),
    },
    "Success!": {
        "summary": "Judge-only re-evaluation of a human-confirmed success",
        "steps": (
            "Preserve the original browser trajectory.",
            "Re-run WebJudge against the recorded evidence.",
            "Compare the new ruling with the finalized human label.",
        ),
        "stop": "Do not rerun the browser agent; retain human adjudication if WebJudge still disagrees.",
        "instruction": "Re-evaluate the original recorded trajectory without rerunning the browser agent.",
        "mode": "judge_only",
        "max_steps": None,
    },
    "Successed": {
        "summary": "Judge-only re-evaluation of a human-confirmed success",
        "steps": (
            "Preserve the original browser trajectory.",
            "Re-run WebJudge against the recorded evidence.",
            "Compare the new ruling with the finalized human label.",
        ),
        "stop": "Do not rerun the browser agent; retain human adjudication if WebJudge still disagrees.",
        "instruction": "Re-evaluate the original recorded trajectory without rerunning the browser agent.",
        "mode": "judge_only",
        "max_steps": None,
    },
}

RECOVERY_INSTRUCTIONS: Final[dict[str, str]] = {
    cause: str(method["instruction"]) for cause, method in RECOVERY_METHODS.items()
}


def recovery_instructions(cause: str) -> str:
    """Return the fixed recovery instruction for an audited cause label."""
    try:
        return RECOVERY_INSTRUCTIONS[cause]
    except KeyError as error:
        raise ValueError(f"Unknown human failure label: {cause!r}") from error


def recovery_mode(cause: str) -> str:
    """Return the allowed recovery mode for a cause label."""
    recovery_instructions(cause)
    return str(RECOVERY_METHODS[cause].get("mode", "browser_rerun"))


def recovery_max_steps(cause: str) -> int | None:
    """Return a cause-specific action ceiling, or the baseline default."""
    recovery_instructions(cause)
    value = RECOVERY_METHODS[cause].get("max_steps")
    return int(value) if value is not None else None
