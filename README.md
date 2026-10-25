# Self-Healing Harness for Web Agents

A research project exploring whether web agents can detect and repair failures in their own evaluation harness. We use Online-Mind2Web as our benchmark, categorize agent failures into four types, and iteratively test repair strategies — starting with the simplest methods first.

## Problem

Web agent harnesses — the Playwright scripts, selectors, and validation logic that drive and evaluate agents — are brittle. When sites change, harnesses break. Maintaining them is expensive and limits how fast web agent research can iterate.

**Core question:** Can the web agent fix its own harness when it breaks?

## Failure Taxonomy

From OpenWebRL's analysis of 100 failed Online-Mind2Web trajectories, failures fall into 4 categories:

| Failure Type | % | Description |
|---|---|---|
| **Environment** (Access & Environment) | 51% | Page loading, access denial, or CAPTCHA blocks progress (43 network, 8 CAPTCHA out of 100) |
| **Reasoning** (Reasoning & Knowledge) | 27% | Agent misses a requirement (price, color, size), lacks needed knowledge, or repeats a failed plan |
| **Grounding** (Grounding & Interaction) | 13% | Agent clicks a nearby control, misses a dropdown or pagination, or doesn't notice a filter failed |
| **Task/Judge** (Task Definition or Judge) | 9% | Instruction is ambiguous, or the judge marks a completed task as incomplete |

This distribution tells us where self-healing can have the most impact — and which failures are out of scope (e.g., CAPTCHA, ambiguous instructions).

## Stack

| Component | Tool | Purpose |
|---|---|---|
| **Benchmark** | [Online-Mind2Web](https://github.com/OSU-NLP-Group/Online-Mind2Web) | 300 tasks across 136 real-world websites |
| **Browser automation** | Playwright (Python) | Drive the browser, capture screenshots |
| **Evaluation** | WebJudge (o4-mini) | 3-stage LLM-as-judge, 85.7% human agreement |
| **Baseline agent** | Browser Use 0.13.11 | Selected no-healing control, pinned and run through OpenRouter |
| **Archived integration** | SeeAct | Retained for provenance, but not used in the current experiment |
| **Prototype runner** | Playwright + GPT-4o-mini | Existing smoke-test agent; not the final experimental baseline |
| **Repair agent** | Claude via Anthropic API | LLM-assisted meta-harness repair (Phase 4) |

Online-Mind2Web is a standalone benchmark (not part of BrowserGym). Agents submit trajectories (screenshots + action history), and WebJudge evaluates pass/fail using a 3-stage pipeline: key point identification → key screenshot selection → outcome judgment.

## Experimental Conditions

We compare three conditions on the amended 91-task set (30 easy / 30 medium / 31 hard), using **Browser Use 0.13.11 as the selected baseline agent**. The cause assigned to each baseline failure is the reviewed **Human Label** in `data/annotations/all_40_failures.xlsx`; GPT-generated labels are retained only as historical provenance and are not used to select a recovery:

1. **Browser Use with no healing (control):** Run Browser Use once with its configuration frozen. Record the original trajectory and WebJudge result without harness-level recovery.
2. **Browser Use with deterministic cause-aware recovery (comparison A):** Look up the audited human cause label, apply the corresponding bounded recovery, and enforce its stop rule. No model classifies the failure and no repair-model call is added.
3. **Browser Use with deterministic recovery + LLM-assisted meta-harness (comparison B, work in progress):** Apply condition 2 first. If it cannot recover, a separate meta-harness uses the failure evidence to propose and validate a harness-level repair intended to help the agent complete the task.

The Browser Use version, task set, model configuration, human labels, and evaluation remain fixed so pass-rate changes can be attributed to the healing layer. We compare pass rate, repairs, regressions, failure-type performance, and—where applicable—token/API cost. The SeeAct integration and custom Playwright agent remain available for provenance and smoke tests, but are not experimental conditions.

### Deterministic Recovery Policy

| Diagnosed cause | Recovery and stop rule |
|---|---|
| **Environment** — timeout, access denied, CAPTCHA | Reload once; if still blocked, start one clean browser session and retry once. Preserve the same task and agent configuration. Never bypass a CAPTCHA or access control. Stop as `persistent_environment_block` after the clean-session retry fails. |
| **Reasoning** — missed requirement, loop, premature stop | Before retrying, convert the task into an explicit requirement checklist and inject the fixed instruction to verify every item before completion. Allow one fresh run with the normal action budget. Stop on success, a repeated omitted requirement, or budget exhaustion. |
| **Grounding** — wrong target or unverified UI state | Refresh the DOM/accessibility state, resolve the target by role/name/text rather than a stale index, execute one corrective action, and verify the expected state change. Allow one retarget attempt per blocked action; stop when the same state mismatch occurs twice. |
| **Insufficient Budget** — baseline ended before all constraints were completed | Rerun with the requirement checklist and a bounded 30-step ceiling. Prioritize unmet constraints and reserve steps for final verification. |
| **Task/Judge** — ambiguous, impossible, stale, or misjudged | Rerun once from a clean state with an explicit evidence checklist. Require visible page evidence for every reported item; stop without claiming success if the task remains ambiguous, impossible, or unsupported. |
| **Success! / Successed** — human-confirmed success despite WebJudge failure | Preserve the original browser trajectory and perform judge-only re-evaluation. Do not rerun the browser agent. |

Build and run the current recovery cohort with:

```bash
python3 scripts/build_recovery_91.py
python3 scripts/run_recovery_91.py --resume --headless
```

The current cohort contains all 41 WebJudge failures from the amended 91-task set: 39 bounded browser reruns and 2 judge-only re-evaluations. The completed original 20-task pilot remains available in the dashboard as **Legacy Recovery**.

A new five-per-cause batch ran the legacy methods with five parallel workers across Insufficient Budget, Reasoning, Grounding, and Environment. It recovered 10 of 20 tasks: 2/5 Insufficient Budget, 3/5 Reasoning, 2/5 Grounding, and 3/5 Environment. The auditable summary is stored in `experiments/recovery_current_20_results.json`; raw trajectories are under `results/recovery_current_20/`.

## Experimental Design

### Task Selection
1. Use the amended evaluation set of **91 tasks** from Online-Mind2Web:
   - 30 **easy**
   - 30 **medium**
   - 31 **hard**
2. Select **5 tasks from that fixed set** for a pilot run
3. Run the baseline agent and WebJudge on the 5 pilot tasks and inspect their trajectories
4. After the pilot passes verification, run the full task set as the baseline
5. Use the same amended 91-task set for every later experiment

Online-Mind2Web defines difficulty by step count: Easy (1-5 steps, 83 tasks), Medium (6-10 steps, 143 tasks), Hard (11+ steps, 74 tasks).

### Why This Split
- **Easy tasks** test that self-healing doesn't break what already works (regression)
- **Medium tasks** are where self-healing has the best chance to flip failures to successes
- **Hard tasks** reveal the limits of each repair strategy

### Phase 2 Selection Files

Save the balanced set as `data/evaluation_set.json`, using the normal task objects with `task_id`, `task`, `website`, and `difficulty`. Save the five pilot IDs as:

The original fixed set was selected reproducibly with random seed `20261009`. Its selection metadata, audited task replacements, and current checksum are stored in `data/evaluation_set_manifest.json`. Running `python3 scripts/select_evaluation_tasks.py` restores the original seeded selection; reapply recorded amendments to reproduce the current set.

```json
{
  "task_ids": ["task-id-1", "task-id-2", "task-id-3", "task-id-4", "task-id-5"]
}
```

Run the pilot before the full baseline:

```bash
python3 scripts/run_browser_use_batch.py --task-ids-file data/pilot_task_ids.json --n 5 --resume
# After inspecting and signing off all five tasks in the dashboard:
python3 scripts/run_browser_use_batch.py --task-ids-file data/evaluation_set.json --n 90 --resume
```

## Project Phases

### Phase 1: Setup & Browser Use Baseline
Set up the project, integrate the pinned Browser Use baseline, adapt its output to Online-Mind2Web v2 trajectories, and verify one no-healing task end-to-end with WebJudge.

- [x] Project skeleton (pyproject.toml, directory structure)
- [x] Pin and integrate the selected Browser Use baseline
- [x] Adapt Browser Use output to Online-Mind2Web v2 trajectory format
- [x] WebJudge wrapper (3-stage evaluation pipeline)
- [x] Update setup and execution scripts for Browser Use
- [x] Verify: run 1 Browser Use task end-to-end with no healing

Phase 1 verification is complete when one task has been run with Browser Use, without a harness recovery layer, and WebJudge records a pass or fail. The task itself does not need to pass; this verifies the complete baseline execution and evaluation workflow.

### Phase 2: Baseline Run & Task Selection ✓ COMPLETE
Maintain 91 Online-Mind2Web tasks (30 easy / 30 medium / 31 hard), verify the workflow with a 5-task pilot drawn from that set, run the full baseline, and have a person label each failure as one of the 4 types.

- [x] Amend the evaluation set to 91 tasks (30 easy / 30 medium / 31 hard)
- [x] Define a 5-task pilot drawn from the fixed evaluation set
- [x] Run and evaluate all 5 pilot tasks
- [x] Inspect the pilot trajectories and resolve workflow issues
- [x] Run and evaluate all 91 selected tasks with the baseline agent
- [x] Human-review and label all failures (Environment / Reasoning / Grounding / Task-Judge)
- [x] **Deliverable:** Pilot verification + failure distribution report + selected task list (`experiments/phase2_report.md`)

### Phase 3: Deterministic Cause-Aware Healing ← CURRENT
Implement bounded recovery and stop rules for each diagnosed failure cause, with no additional repair-model call.

The initial effectiveness pilot uses the fixed seed-42 selection in `data/recovery_pilot_20.json`: five audited human-labeled failures per cause. All four causes receive one bounded Browser Use recovery run with a recorded Set-of-Marks overlay. Task/Judge reruns additionally require visible page evidence for every reported result. Each overlay-enabled browser step preserves both the raw screenshot (`trajectory/`) and its numbered SoM rendering (`trajectory_som/`).

Reasoning recovery has two preserved versions for paired comparison. **v1** is the original prompt-only checklist instruction under `results/recovery_pilot/`. **v2** uses the fixed task-specific requirements in `data/reasoning_recovery_v2.json`, persists `requirement_checklist.json`, and applies a mechanical evidence gate: every requirement must be marked verified, cite an existing trajectory step with a screenshot, and include an evidence description. Recovery requires both that gate and WebJudge to pass. V2 artifacts are stored separately under `results/recovery_reasoning_v2/`.

```bash
python3 scripts/select_recovery_pilot.py --seed 42 --per-cause 5
.venv/bin/python scripts/run_recovery_pilot.py --resume
.venv/bin/python scripts/run_reasoning_recovery_30.py --workers 5 --resume
.venv/bin/python scripts/run_reasoning_recovery_v2.py --workers 5 --resume
.venv/bin/python scripts/audit_reasoning_checklists.py --workers 5
```

- [ ] Implement Environment recovery and stop rules
- [ ] Implement Reasoning recovery and stop rules
- [ ] Implement Grounding recovery and stop rules
- [ ] Implement Task/Judge recovery and escalation rules
- [ ] Log the diagnosed cause, recovery action, retry count, and outcome
- [ ] Replay the human-labeled failures, then run all 91 tasks to measure both recoveries and regressions against the no-healing Browser Use baseline
- [ ] **Deliverable:** Pass-rate delta and recovery success by failure cause

### Phase 4: LLM-Assisted Meta-Harness (WIP)
Apply deterministic recovery first. When it cannot recover, use a separate Claude-powered meta-harness to diagnose and validate a harness-level repair.

- [ ] Define the meta-harness boundary, allowed repairs, and safety constraints
- [ ] Design the repair prompt (failure cause + trajectory + DOM + error → proposed harness fix)
- [ ] Build validate-and-retry loop with immutable original trajectories
- [ ] Run on all 91 tasks, compare to baseline and deterministic recovery
- [ ] Track repair source, tokens, API calls, cost, regressions, and abstentions
- [ ] **Deliverable:** Meta-harness repair success rate and cost-benefit analysis

### Phase 5: Analysis & Write-Up
Compare all conditions across the 4 failure types.

- [ ] Compare baseline vs. heuristic vs. LLM across failure types
- [ ] Identify which failure types are most amenable to self-healing
- [ ] Document limitations and failure cases no strategy could fix
- [ ] **Deliverable:** Final report with findings and future directions

## Project Structure

```
self-healing-harness-project/
├── README.md
├── pyproject.toml
├── .gitignore
├── scripts/
│   ├── setup.sh               # One-time setup (clone deps, install)
│   ├── project_dashboard.py   # Local live progress dashboard server
│   └── run_single_task.py     # Existing custom-agent smoke test (prototype)
├── dashboard/                  # Progress dashboard web UI
├── src/
│   ├── __init__.py
│   ├── harness/                # Core harness
│   │   ├── __init__.py
│   │   ├── config.py          # Paths, env vars, constants
│   │   ├── agent.py           # Prototype agent (Playwright + GPT-4o-mini)
│   │   ├── judge.py           # WebJudge wrapper (3-stage pipeline)
│   │   └── tasks.py           # Task loader for Online-Mind2Web
│   ├── healing/                # Self-healing strategies (Phase 3-4)
│   │   └── __init__.py
│   └── analysis/               # Failure analysis (Phase 2)
│       └── __init__.py
├── experiments/                # Experiment configs and results
├── notebooks/                  # Analysis notebooks
├── results/                    # Trajectory output (gitignored)
└── vendor/                     # Online-Mind2Web clone (gitignored)
```

## Getting Started

```bash
# 1. Clone this project
git clone <repo-url>
cd self-healing-harness-project

# 2. Set environment variables
export OPENAI_API_KEY=your-openai-key    # Required for WebJudge and the prototype runner
export ANTHROPIC_API_KEY=your-key        # Needed later for Phase 4

# 3. Run setup (clones Online-Mind2Web, installs deps, installs Playwright)
bash scripts/setup.sh

# 4. Optional: smoke-test the existing custom prototype
python scripts/run_single_task.py

# Run one frozen Browser Use task and evaluate its trajectory with WebJudge
python3 scripts/run_browser_use_task.py --task-id <TASK_ID>

# Run the five-task Browser Use pilot
python3 scripts/run_browser_use_batch.py --task-ids-file data/pilot_task_ids.json --n 5 --resume

# Launch the dashboard to select a harness, seeded task batch, models, costs,
# and 1–5 parallel workers (5 by default). Runs can be stopped and resumed:
# complete checkpoints are skipped, while saved trajectories missing judge
# reasoning resume directly at WebJudge. Batch elapsed time is recorded.
# Agent + WebJudge run first. Failure causes come from human review, not GPT classification.
python3 scripts/project_dashboard.py --open

# If WebJudge is interrupted after the browser run, evaluate the saved trajectory only
python3 scripts/run_browser_use_task.py --task-id <TASK_ID> --eval-only

# Optional: list available tasks
python scripts/run_single_task.py --list

# Optional: run a specific task
python scripts/run_single_task.py --task-id 42
```

`JUDGE_MAX_TOKENS` defaults to 800 and can be overridden for providers that
need a different WebJudge response budget. Direct Agent and WebJudge calls use
the shared fixed `MODEL_TEMPERATURE = 0.0` setting. Historical GPT classification
artifacts remain in the repository but are not inputs to the recovery experiment.

## Progress Dashboard

Run the local dashboard to see phase progress, blockers, implementation coverage, results, and recommended next actions:

```bash
python3 scripts/project_dashboard.py --open
```

Then visit [http://127.0.0.1:8080](http://127.0.0.1:8080). The dashboard reads the README checklist and project files live and refreshes overview data every 30 minutes.

Export all selected tasks, WebJudge verdicts/reasoning, post-WebJudge GPT failure classifications, and authoritative human labels to Excel:

```bash
python3 scripts/export_evaluation_results.py
```

The workbook is written to `results/evaluation_results.xlsx` with **Summary** and **All Tasks** sheets. WebJudge produces the PASS/FAIL verdict and reasoning; failure cause is generated separately after failed judgments and is clearly labeled as such in the workbook.

The **Research & design options** section explains the selected Browser Use baseline, distinguishes the archived SeeAct and Playwright integrations, compares other alternatives, and outlines deterministic and LLM-assisted healing designs. Each option includes tradeoffs, a project decision, and primary sources; individual options or the complete outline can be copied as plain text.

Roadmap requirements can be checked or unchecked directly on each phase card; changes are saved back to the matching README checklist. Requirement text is selectable for normal copy/paste, and each row also exposes a **COPY** button on hover.

Each phase has a **Phase verification** panel containing:

- Automated evidence checks that turn green when the expected code, tests, and result artifacts exist.
- Human inspection steps, where required, with explicit instructions, a sign-off checkbox, and an optional review note.
- A per-phase verified count so implementation progress and validation progress remain separate.

Human sign-offs are saved locally in `verification/human_reviews.json`. Verification definitions and expected artifact names are documented in `verification/phase_checks.json`.

Open the **Runs** view from the dashboard navigation to:

- Check whether Phase 1 is ready to execute.
- Select and launch one baseline Online-Mind2Web task.
- Follow agent and WebJudge output live.
- Inspect past trajectories, screenshots, actions, and judgments.

Open the **Recovery** view for the completed balanced pilot. It shows recovered versus not-recovered totals by deterministic method, provides outcome and human-cause filters for all 20 test cases, links each case to its evidence, and keeps historical provider-capacity failures outside the effectiveness denominator.

The run button makes real API calls and therefore asks for confirmation before starting. Overview data refreshes every 30 minutes; while the Runs view is open, only the lightweight live-run status is polled for output updates.

## Key References

- [Online-Mind2Web](https://osu-nlp-group.github.io/Mind2Web/) — Benchmark: 300 real-world web tasks with automatic evaluation
- [Online-Mind2Web GitHub](https://github.com/OSU-NLP-Group/Online-Mind2Web) — Task list, submission format, WebJudge code
- [OpenWebRL](https://arxiv.org/) — Source of the 4 failure types taxonomy (100 failed trajectory analysis)
- [Why Do LLM-based Web Agents Fail?](https://arxiv.org/html/2603.14248) — Failure analysis from hierarchical planning perspective
- [Beyond LLM-Based Test Automation: Zero-Cost Self-Healing](https://arxiv.org/pdf/2603.20358) — DOM accessibility tree approach
- [WebSuite: Why Web Agents Fail](https://arxiv.org/pdf/2406.01623) — Systematic failure evaluation
- [Browser Use](https://github.com/browser-use/browser-use) — High-performing open-source web agent framework
- [BrowserGym](https://arxiv.org/abs/2412.05467) — Unified web agent benchmark ecosystem (reference)
