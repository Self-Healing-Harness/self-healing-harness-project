# Deterministic Recovery Policy

## Inputs and labeling

- Baseline agent: Browser Use 0.13.11.
- Authoritative cause: the audited `Human Label` in `data/annotations/all_40_failures.xlsx`.
- Historical GPT labels may be retained for provenance, but must not select or alter the recovery.
- The baseline trajectory is immutable. Every recovery attempt is stored as a separate condition-2 run.
- The policy may be tuned before the experiment starts, but not per task after outcomes are observed.
- Recovery browser runs enable Browser Use's Set-of-Marks element highlighting with unfiltered selector IDs. The exact numbered overlay for each recorded step is saved separately under `trajectory_som/`; raw screenshots remain under `trajectory/` and are used by WebJudge.

## Environment

**Applies to:** load timeout, transient network or browser error, access-denied page, CAPTCHA, login wall, or unavailable content.

1. Reload the current page once and wait for the normal page-ready condition.
2. If the blocker remains, close the browser context, start one clean context, navigate to the original start URL, and retry once.
3. Keep the task, model, prompt, action budget, and all other settings unchanged.
4. Never bypass a CAPTCHA, authentication requirement, paywall, rate limit, or other access control.

**Budget:** one reload plus one clean-session retry.

**Stop:** success; or `persistent_environment_block` after the clean-session retry fails. A CAPTCHA or required login is escalated to a person rather than solved automatically.

## Reasoning

**Applies to:** missed requirement, incomplete plan, repeated plan with no progress, premature completion, or action-budget misuse when usable controls were available.

1. Parse the task into a fixed checklist containing every explicit constraint and requested output.
2. Start one fresh run with the checklist and the fixed instruction: “Do not finish until each checklist item has visible evidence or is explicitly marked unavailable.”
3. Before the agent declares completion, compare its evidence with every checklist item once.
4. Do not add task-specific hints beyond information already present in the task.

**Budget:** one fresh checklist-guided run with the normal action limit.

**Stop:** success; a repeated missing requirement; missing information that requires user clarification; or normal action-budget exhaustion.

## Grounding

**Applies to:** wrong element, stale element index, failed click/type/drag, hidden control, or an intended UI state change that was not observed.

1. Capture a new screenshot and refresh the DOM/accessibility representation after the failed action.
2. Resolve the intended target by accessible role, name, label, or visible text; do not reuse the failed numeric index or unchanged locator.
3. If the prior action partially changed state, undo it when safe.
4. Execute one corrected action and verify the expected state change from the new page state before continuing.

**Budget:** one retarget attempt for a blocked action; no repeated use of the same failed target.

**Stop:** success; the same state mismatch occurs twice; the target is absent from the refreshed state; or correction would require an unsafe/destructive action.

## Task/Judge

**Applies to:** ambiguous, contradictory, impossible, or stale task; unsupported website capability; or a likely WebJudge error.

1. Rerun Browser Use once from a clean state with an explicit evidence checklist covering every requested constraint.
2. Require visible screenshot or page-state evidence for every reported item; never treat the agent's final text as evidence by itself.
3. If the task is ambiguous, impossible, or remains unsupported, stop and record the limitation rather than claiming success.

**Budget:** one bounded browser rerun followed by normal WebJudge scoring on raw screenshots.

**Stop:** success, `task_invalid`, `task_needs_clarification`, unsupported evidence, or browser/action budget exhaustion.

## Required log fields

Every condition-2 record must contain:

- task ID and baseline artifact path;
- human cause label and annotation source;
- recovery action(s) selected;
- reload, clean-session, retarget, and judge-retry counts;
- stop reason;
- original and recovery WebJudge outcomes;
- whether the task was recovered, unchanged, stopped, escalated, or regressed;
- model, Browser Use version, prompt/configuration checksum, and timestamps.

## Execution order

1. Replay the 40 human-labeled baseline failures to validate the implementation.
2. Freeze the recovery code and policy.
3. Run all 90 tasks under condition 2 so the 50 baseline passes can reveal regressions.
