# Deterministic Recovery Findings

## 1. Scope and research question

This document consolidates the current findings from the Browser Use deterministic recovery experiments. The project asks whether a web-agent harness can recover failed Online-Mind2Web tasks using bounded, cause-aware methods without adding a separate repair-model call.

The findings are preliminary. The balanced 20-task recovery pilot is complete, along with focused Reasoning experiments at 15- and 30-step budgets and an attempted 50-step follow-up. The planned deterministic-recovery run over all 90 tasks has not yet been completed, so regression rates on the 50 baseline passes are not available.

## 2. Baseline

| Field | Result |
|---|---|
| Harness | Browser Use 0.13.11, no healing |
| Agent model | `google/gemini-3-flash-preview` |
| WebJudge model | `google/gemini-3.1-flash-lite` |
| Evaluation set | 90 tasks: 30 easy, 30 medium, 30 hard |
| Passed | 50 |
| Failed | 40 |
| Baseline pass rate | 55.6% |
| Human-reviewed failure labels | 40/40 |

The reviewed human labels—not the historical automated classifications—are authoritative for selecting recovery methods.

### Baseline failure distribution

| Failure cause | Failures | Share of 40 failures |
|---|---:|---:|
| Grounding | 15 | 37.5% |
| Reasoning | 14 | 35.0% |
| Environment | 6 | 15.0% |
| Task/Judge | 5 | 12.5% |
| **Total** | **40** | **100%** |

### What the failure categories mean

- **Environment:** site access, CAPTCHA, login, regional restriction, unavailable content, network, browser, or provider failure.
- **Reasoning:** missed requirements, incomplete plans, loops, premature completion, or poor use of the action budget despite usable controls.
- **Grounding:** a reasonable plan fails because the agent selects the wrong element, uses stale page structure, misses a control, or fails to verify a UI state change.
- **Task/Judge:** the task is ambiguous, contradictory, stale, impossible, unsupported by the site, or likely judged incorrectly.

## 3. Deterministic recovery methods

All recovery runs preserve the original baseline trajectory and write a separate recovery artifact. Browser recovery runs record both raw screenshots and Set-of-Marks screenshots; WebJudge scores the raw screenshots.

| Cause | Recovery method | Bound and stop rule |
|---|---|---|
| Environment | Reload once, inspect for access blockers, then use at most one clean-session retry. Never bypass access controls. | Stop when the blocker persists; escalate CAPTCHA or required login. |
| Reasoning | Convert every explicit requirement into a checklist, start one fresh run, and require visible evidence or an explicit unavailable status for each item. | Stop on success, repeated omission, missing information, or action-budget exhaustion. |
| Grounding | Refresh the screenshot and DOM/accessibility state, retarget by role/name/label/text instead of the failed index, and verify the resulting state. | Allow one corrected action; stop when the same mismatch occurs twice or the target remains absent. |
| Task/Judge | Run once from a clean state with an evidence checklist and require visible evidence for every reported result. | Stop on success, invalid/ambiguous task, unsupported evidence, or budget exhaustion. |

## 4. Balanced 20-task recovery pilot

The pilot deliberately selected five human-labeled failures from each cause. It is balanced for method comparison and does **not** reproduce the prevalence of causes in the full 40-failure baseline.

### Overall result

| Metric | Result |
|---|---:|
| Selected | 20 |
| Scoreable | 20 |
| Recovered | 9 |
| Not recovered | 11 |
| Recovery rate among pilot failures | 45.0% |
| Provider-excluded | 0 |
| Judge ruling changes | 0 |

### Recovery by cause

| Cause | Recovered | Scoreable | Recovery rate |
|---|---:|---:|---:|
| Environment | 2 | 5 | 40% |
| Reasoning | 1 | 5 | 20% |
| Grounding | 3 | 5 | 60% |
| Task/Judge | 3 | 5 | 60% |
| **Total** | **9** | **20** | **45%** |

The strongest pilot results were for Grounding and Task/Judge cases. Reasoning had the lowest recovery rate under the original 15-step prompt-only method.

### Environment cases

| Case | Outcome | Recovery finding |
|---|---|---|
| Open-box Galaxy S25 Plus and trade-in price | Not recovered | The bounded environment recovery did not complete the task. |
| Beryllium proton-emission simulation | Not recovered | The recovery could not resolve the task/site limitation. |
| Miami activities with multiple constraints | Not recovered | The recovered run still failed to complete all constraints. |
| Target frozen vegan cheese pizza | **Recovered** | A fresh bounded run obtained sufficient task evidence. |
| Student.com Liverpool housing | **Recovered** | A fresh bounded run produced a WebJudge pass. |

**Finding:** Some apparent environment failures are transient and recover in a fresh run, but persistent access or content limitations remain outside safe automated recovery.

### Reasoning cases at the original 15-step budget

| Case | Outcome | Recovery finding |
|---|---|---|
| OhioMeansJobs chef search | Not recovered | The checklist-guided run still exhausted the budget before completing all filters and evidence. |
| PyPI package classifiers | **Recovered** | The prompt-only checklist run received a WebJudge pass in this condition. |
| Illinois vs. Michigan unemployment trends | Not recovered | The agent did not visibly establish the required two-state comparison. |
| Coolmath4Kids multiplication quiz | Not recovered | The task was not completed within the original budget. |
| CVS gluten-free multivitamins | Not recovered | The agent did not visibly satisfy and compare all product constraints. |

**Finding:** A checklist prompt alone occasionally helps, but it does not reliably prevent inefficient navigation, incomplete execution, or budget exhaustion.

### Grounding cases

| Case | Outcome | Recovery finding |
|---|---|---|
| LandWatch Maryland houses | **Recovered** | Refreshed targeting and state verification produced sufficient evidence. |
| GameStop nearest store | **Recovered** | Semantic retargeting completed the store task. |
| Apartments.com Houston rental | **Recovered** | The recovery reached and verified the required listing state. |
| Redfin private-pool rentals | Not recovered | Retargeting did not produce a verified final state. |
| Petfinder cats and sorting | Not recovered | The required filtering/sorting state remained unverified. |

**Finding:** Grounding recovery was the most directly successful interaction repair in the pilot, recovering three of five failures with bounded retargeting.

### Task/Judge cases

| Case | Outcome | Recovery finding |
|---|---|---|
| Cboe top mover code | Not recovered | The clean evidence-gated rerun did not produce an accepted result. |
| Costco Mac Studio | **Recovered** | The rerun supplied sufficient visible evidence for a pass. |
| FOX Sports MLS standings | **Recovered** | The rerun supplied sufficient standings evidence. |
| Weather Network ZIP 10019 temperature | **Recovered** | The rerun visibly established the requested result. |
| FlightAware London–New York flights | Not recovered | Evidence remained insufficient for WebJudge. |

**Finding:** Task/Judge recovery produced three browser recoveries out of five, but there were zero judge-only ruling changes. The gains came from new browser evidence, not merely reversing prior judgments.

## 5. Reasoning recovery experiments

### Method 1: prompt-only checklist at 15 steps

- Five Reasoning failures were rerun.
- One recovered: PyPI.
- Recovery result: **1/5 (20%)**.
- The method added checklist instructions but no mechanical completion gate.

### Method 2: mechanically enforced checklist at 15 steps

The agent had to return an evidence ledger. Every requirement marked `VERIFIED` had to reference a real screenshot step. The harness rejected success when an item was missing, unverified, or referenced a nonexistent/non-screenshot step.

| Metric | Result |
|---|---:|
| Selected and scoreable | 5 |
| WebJudge passes | 0 |
| Checklist-gate passes | 0 |
| Recovered | 0 |

The gate correctly prevented unsupported success claims, but it did not improve task execution. It functioned as a stricter validation mechanism rather than an effective repair mechanism.

### Retrospective screenshot-evidence audit

The same fixed 29-item requirement set was applied retrospectively to raw screenshots from the five Reasoning tasks.

| Condition | Requirements visibly completed | Completion rate |
|---|---:|---:|
| Original baseline | 20/29 | 69.0% |
| Method 1, prompt-only | 19/29 | 65.5% |
| Method 2, mechanical gate | 15/29 | 51.7% |

**Finding:** Neither checklist condition increased visible requirement completion in this small sample. The mechanical gate improved honesty about missing evidence but added overhead and coincided with lower task completion.

## 6. Action-budget experiments

The same prompt-only Reasoning policy was retained while the browser action budget was increased. These are separate browser reruns on live websites, so temporal site variation and provider behavior remain possible confounders.

### Per-task comparison

| Task | 15-step result | 30-step result | 50-step follow-up |
|---|---|---|---|
| OhioMeansJobs | Fail | **Pass at 20 steps** | Not rerun; already recovered at 30 steps |
| PyPI | **Pass** | Fail at 29 steps | Excluded by HTTP 402 at 28 steps |
| America's Health Rankings | Fail | Fail at 30 steps | Excluded by HTTP 402 at 28 steps |
| Coolmath4Kids | Fail | **Pass at 27 steps** | Not rerun; already recovered at 30 steps |
| CVS | Fail | Excluded by HTTP 402 at 30 steps | Not eligible for the failed-scoreable follow-up |

### Budget summary

| Budget condition | Selected | Browser runs | Scoreable | Recovered | Provider-excluded |
|---|---:|---:|---:|---:|---:|
| 15-step prompt-only | 5 | 5 | 5 | 1 | 0 |
| 30-step prompt-only | 5 | 5 | 4 | 2 | 1 |
| 50-step failed-case follow-up | 2 | 2 | 0 | 0 | 2 |

### Interpretation

- Increasing the action budget from 15 to 30 enabled OhioMeansJobs and Coolmath4Kids to pass.
- A larger budget did not guarantee improvement: PyPI passed at 15 steps but failed at 30 steps.
- The 30-step condition recovered **2/4 scoreable runs**; CVS was excluded rather than counted as a failure.
- The 50-step effect is **not measurable**. Both eligible attempts encountered OpenRouter HTTP 402 capacity blocks at step 28 and were excluded before WebJudge scoring.
- The 50-step exclusions are infrastructure outcomes, not valid evidence that a 50-step recovery method failed.

## 7. Provider and evaluation handling

Provider failures are kept separate from recovery failures.

- OpenRouter HTTP 402 capacity blocks make a browser run invalid for effectiveness analysis.
- Temporary WebJudge HTTP 429 admission-control errors are retried sequentially against saved trajectories.
- Evaluation-only retries preserve browser trajectories and do not rerun the browser.
- The completed 30-step PyPI, America's Health Rankings, and Coolmath4Kids trajectories were scored sequentially after their concurrent WebJudge calls failed.
- The 50-step PyPI and America's Health Rankings browser runs remain provider-excluded and require clean browser reruns when capacity is restored.

## 8. Main findings

1. **Bounded deterministic recovery can repair some failures.** The balanced pilot recovered 9 of 20 baseline failures.
2. **Grounding and Task/Judge cases were most recoverable in the pilot.** Each recovered 3 of 5 cases.
3. **Prompt-only Reasoning recovery was weak at the original budget.** It recovered 1 of 5 cases.
4. **More actions helped some long workflows.** OhioMeansJobs and Coolmath4Kids needed more than 15 steps and passed under the 30-step condition.
5. **More actions are not sufficient by themselves.** PyPI regressed from a 15-step pass to a 30-step failure, while America's Health Rankings still failed at 30 steps.
6. **Mechanical checklists improve evidence discipline, not necessarily execution.** The gate rejected unsupported completion but recovered 0 of 5 tasks.
7. **Provider failures must not be counted as task failures.** CVS at 30 steps and both 50-step attempts are excluded from effectiveness denominators.
8. **Task/Judge improvements came from better evidence collection.** No judge-only ruling changes occurred.
9. **The current evidence does not establish regression safety.** Recovery has not yet been run on all 90 tasks, including the 50 baseline passes.

## 9. Limitations

- The balanced 20-task pilot is small and intentionally stratified; its 45% recovery rate should not be projected directly onto all 40 failures or all 90 tasks.
- Live websites can change between paired runs.
- Even with temperature 0.0, browser state, provider behavior, and site timing can change outcomes.
- The budget experiments were not fully scoreable because of provider capacity blocks.
- Exact historical token charges were not recorded for the original baseline.
- Human labels select the recovery policy retrospectively; a deployed system would need a validated online cause detector.
- The full 90-task deterministic condition and regression analysis remain pending.

## 10. Recommended next steps

1. Restore provider capacity and cleanly rerun only the two excluded 50-step tasks: PyPI and America's Health Rankings.
2. Keep the recovery policy unchanged during those reruns; only the 50-step action budget should differ from the 30-step condition.
3. Score saved trajectories sequentially to avoid WebJudge admission-control errors.
4. Freeze the deterministic policy after the focused experiments.
5. Run the deterministic condition across all 90 tasks, not only baseline failures.
6. Inspect every regression where a baseline pass becomes a recovery-condition failure.
7. Report recovery, non-recovery, provider exclusions, and regressions separately by human-labeled cause.

## 11. Source artifacts

- Baseline report: `experiments/phase2_report.md`
- Deterministic policy: `experiments/deterministic_recovery_policy.md`
- Balanced pilot selection: `data/recovery_pilot_20.json`
- Balanced pilot results: `experiments/recovery_pilot_20_results.json`
- Reasoning Method 2 results: `experiments/recovery_reasoning_v2_results.json`
- Retrospective checklist audit: `experiments/reasoning_checklist_retrospective.json`
- 30-step results: `experiments/recovery_reasoning_30_steps_results.json`
- 50-step results: `experiments/recovery_reasoning_50_steps_results.json`
- Baseline trajectories: `results/browser_use/`
- Recovery pilot trajectories: `results/recovery_pilot/`
- Reasoning Method 2 trajectories: `results/recovery_reasoning_v2/`
- 30-step trajectories: `results/recovery_reasoning_30_steps/`
- 50-step trajectories: `results/recovery_reasoning_50_steps/`
