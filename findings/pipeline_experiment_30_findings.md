# Self-Healing Pipeline — Baseline vs. Our Method (Held-out OMW, n=30)

## 1. Motivation

The earlier recovery batches measured the **oracle** condition: recovery when a human had
already labeled each failure's cause (ceiling ≈ 34%). That is not deployable — a real system
has no human in the loop at failure time. This experiment tests the **deployable** pipeline:

> **Browser-Use → Classify → Recovery**

The agent attempts the task; on failure, an automated classifier diagnoses the cause; a bounded,
cause-matched recovery method is applied; the result is re-judged. The question is whether this
closed loop actually raises task success on fresh, unseen tasks — and whether the gain is more
than "just try again."

## 2. Method

**Pipeline per task:**
1. **Baseline** — Browser Use (15 steps) → WebJudge pass/fail.
2. On failure → **Classify** (5-class LLM classifier) → one of Environment, Reasoning, Grounding,
   Insufficient Budget, Task/Judge.
3. **Recover** with the matched bounded method, then re-judge:
   - Insufficient Budget → rerun at 30 steps
   - Reasoning → requirement checklist
   - Grounding → semantic retargeting
   - Environment → reload (one clean retry, never bypass a block)
   - **Task/Judge → human handoff** (not auto-rerun; reported separately)

**Classifier.** Extended from the prior 4-class taxonomy to **5 classes** (adding Insufficient
Budget). Evidence = task, trajectory actions (with truncated `execution_result`, where HTTP/CAPTCHA
signals live), `num_steps`/`max_steps`/`budget_exhausted`, and the WebJudge reasoning, plus the final
screenshot. Two priority rules: (1) a visible block (CAPTCHA/403/Cloudflare/login) is Environment
even if the agent also behaved suboptimally; (2) Insufficient Budget is a residual — chosen only when
no other cause fits and correct progress was cut off by the step ceiling. Model:
`google/gemini-3-flash-preview`, engine `llm`.

**Control condition — Naive restart.** To separate "guided recovery" from "a second attempt," each
baseline failure is also rerun once with **no** classification and **no** recovery instructions
(identical settings). The gap between Naive restart and Our Method is the value added by
classification + matched recovery.

**Setup.**
- Test set: `data/heldout_30.json` — 30 tasks sampled from the 209 unused OMW tasks (the 300-task
  pool minus the 91 already used), difficulty-stratified (8 easy / 15 medium / 7 hard), **seed 0**.
- Agent: Browser Use 0.13.11; **temperature 0.0, seed 0** for baseline and recovery alike.
- Execution: **5 workers**, headless.
- Scripts: `scripts/sample_heldout_30.py`, `scripts/run_pipeline_task.py`,
  `scripts/run_pipeline_experiment.py` (`--mode our_method|naive_restart`).

## 3. Classifier accuracy (diagnostic)

Over the 39 labeled failures in `data/recovery_91.json` (classify-only, no browser cost):

| Metric | Value |
|---|---:|
| Overall accuracy vs. human labels | **14 / 39 ≈ 36%** |
| Insufficient Budget recall | 6 / 10 (60%) |
| Grounding recall | 3 / 8 (38%) |
| Reasoning recall | 3 / 9 (33%) |
| Environment recall | 2 / 8 (25%) |
| Task/Judge recall | 0 / 4 (0%) |

Single-shot automated cause classification is hard — ~36% is above the ~20% five-way chance level
but well below the human oracle. The dominant confusion is everything → Reasoning (the catch-all).
**This is a diagnostic number, not the headline:** a mis-routed method is still a guided rerun that
can succeed, so the end-to-end result survives imperfect classification (see §4).
Artifact: `experiments/classification_cohort.json`.

## 4. Results — Baseline vs. Naive restart vs. Our Method

All three conditions on the same 30 held-out tasks:

| Condition | Passed | Success rate | Recovered | Lift vs. baseline |
|---|---:|---:|---:|---:|
| Baseline (single run) | 12 / 30 | **40%** | — | — |
| Naive restart (blind rerun) | 17 / 30 | **57%** | 5 / 18 | +5 tasks (+17 pts) |
| **Our Method** (classify + recovery) | **21 / 30** | **70%** | **9 / 18** | **+9 tasks (+30 pts)** |

**Decomposition of the +30-point lift:**
- **+17 pts** come from simply retrying — many web failures are transient (reload / second attempt clears them).
- **+13 pts** come from *guided* recovery on top of retry — classification + matched methods beat a blind rerun.

**Per-task overlap** (which condition recovered which failure):

| | Count |
|---|---:|
| Recovered by **both** Naive and Ours | 4 |
| **Only** Our Method | 5 |
| **Only** Naive restart | 1 |

Guided recovery nets **+4 tasks** over blind retry (9 vs. 5 recovered). The single "only naive" case
is retry stochasticity. This is the control that answers the obvious objection — the method adds real
value beyond a second attempt.

**By difficulty** (where the lift lands):

| Difficulty | n | Baseline | Our Method |
|---|---:|---:|---:|
| easy | 8 | 5 | 5 |
| medium | 15 | 6 | 13 |
| hard | 7 | 1 | 3 |

The gain concentrates in medium tasks (+7). Easy tasks were already near-saturated; hard tasks remain
hard.

**Recovery by predicted cause (recovered / attempted):** Environment 5/8 · Grounding 2/4 ·
Reasoning 1/4 · Insufficient Budget 1/2 · Task/Judge 0 (none predicted; 0 human handoffs on this sample).

## 5. Findings

1. **The pipeline nearly doubles success on held-out tasks: 40% → 70% (+30 pts).**
2. **Guided recovery beats blind retry by +13 points** (57% → 70%), isolating the value of
   classification + matched methods from the "second attempt" effect.
3. **Retrying alone is a strong, cheap baseline** (+17 pts) — a meaningful share of web-agent
   failures are transient.
4. **The method is robust to a weak classifier.** At ~36% classification accuracy the end-to-end
   lift still holds, because mis-routed methods are guided reruns that can succeed.
5. **Task/Judge → human** fired zero times on a fresh random sample (those are rare outside the
   pre-filtered cohort), so the automated loop handled every failure here.

## 6. Limitations

- n = 30; per-cause recovery denominators are small. Numbers are indicative.
- The recovery rerun is not identical to baseline (the recovery prompt changes behavior), so part of
  the lift is a better-guided *second attempt* — which is exactly why the Naive-restart control is
  reported alongside.
- Classifier accuracy (~36%) is the current ceiling on how "targeted" recovery can be; a stronger
  classifier is the most direct lever for further gains.
- Live sites and provider behavior vary between paired runs even at temperature 0.

## 7. Next steps

1. Hold at n=30 for now (per direction); scale to 50 later for tighter intervals.
2. Improve the classifier (stronger model, few-shot exemplars, or a two-stage Environment detector)
   and re-measure how much of the oracle gap closes.
3. Add an **oracle vs. automated** overlay on the same 30 (recovery with human labels) to quantify
   exactly what the classifier costs.

## 8. Dashboard

The recovery view shows an **End-to-end pipeline · Baseline vs. Our Method** panel
(`/api/pipeline-experiment` → `_pipeline_experiment` in `scripts/project_dashboard.py`): the three
conditions, the lift decomposition, classifier accuracy, and a per-task B/N/O pass grid. Rollups:
`results/experiment_30/experiment_summary.json` (our method) and `experiment_summary_naive.json`
(naive restart).
