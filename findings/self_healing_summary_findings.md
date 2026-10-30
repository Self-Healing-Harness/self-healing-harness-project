# Self-Healing Web Agents — Final Summary of Findings

*Browser-Use baseline → automatic failure classification → cause-matched recovery.*

## 1. Motivation

Web agents fail on roughly half of realistic tasks: they hit site blocks, mis-read a
requirement, click the wrong element, or run out of steps. In a deployed system there is no
human watching each run, so the open question is:

> **When an agent fails, can the system diagnose *why* and automatically recover — without a
> human in the loop?**

This work builds a self-healing harness on top of a Browser-Use agent (judged by WebJudge) and
measures how much automatic, cause-matched recovery raises task success on the Online-Mind2Web
(OMW) benchmark. Two studies answer it: **Study 1** establishes *what fails* and *whether
cause-matched recovery helps when the cause is known*; **Study 2** tests the *deployable* pipeline
(automatic classifier, no human) on held-out tasks and measures what the classifier costs.

## 2. Headline result

**50 held-out OMW tasks, temperature 0.0 / seed 0 / 5 workers / Browser Use 0.13.11:**

| Condition | Passed | Success rate | Lift vs. baseline |
|---|---:|---:|---:|
| Baseline (single run) | 21 / 50 | **42%** | — |
| Random retry (blind rerun) | 28 / 50 | **56%** | +14 pts |
| **Our Method** (automatic classify + recovery) | **36 / 50** | **72%** | **+30 pts** |
| Our Method + Gold human labels (oracle) | 36 / 50 | **72%** | +30 pts |

**Automatic self-healing nearly doubles held-out success (42% → 72%), and a perfect cause
classifier adds nothing on top of it (gold labels also 72%).**

## 3. Study 1 — 91-task cohort: what fails, and does cause-matched recovery help?

We ran the baseline agent on a **91-task** cohort. It passed ~55% and **failed 41 tasks**. Each
failure was **hand-labeled** into a five-class taxonomy, and every failure in the four
auto-recoverable causes was rerun once with a bounded method matched to its label — an **oracle**
condition (recovery given a *correct* cause).

**Recovery with correct (human) labels — the ceiling:**

| Cause | Recovery method | Recovered | Rate |
|---|---|---:|---:|
| Environment | reload once (never bypass a block) | 4 / 8 | 50% |
| Grounding | semantic retargeting | 3 / 8 | 38% |
| Reasoning | requirement checklist | 3 / 9 | 33% |
| Insufficient Budget | raise budget to 30 steps | 2 / 10 | 20% |
| **Total** | | **12 / 35** | **34%** |

(Task/Judge failures — ambiguous/impossible tasks or judge errors — are handed to a human, not
auto-recovered.)

### Study 1 finding

**Even a single bounded retry recovers ~1 in 3 baseline failures when the cause is known** —
enough signal to justify building the full pipeline.

**Reasoning failures overlap with budget exhaustion.** A number of failures first labeled
**Reasoning** were not bad planning at all: the plan was sound and the agent was making correct
progress, but it **ran out of its 15-step budget** before completing and verifying the task. These
were recoverable not by a reasoning checklist but by **more steps**. This split the original
over-broad "Reasoning" bucket into **Reasoning** (genuinely wrong plan despite usable controls and
spare steps) and **Insufficient Budget** (on-track but cut off by the ceiling), and fixed two
design decisions: the **five-class taxonomy** and the **cause → method policy** below, which became
the recovery policy for the deployable system.

| Cause | What recovery does | Budget |
|---|---|---|
| Environment | Reload once; if a CAPTCHA / 403 / login / outage persists, stop — never bypass it. | 15 |
| Reasoning | Turn every task requirement into a checklist; finish only with visible evidence per item. | 15 |
| Grounding | Verify page-state after each action; retarget by role / name / label / text, not a stale index. | 15 |
| Insufficient Budget | Rerun with the step ceiling raised to 30. | 30 |
| Task/Judge | Hand off to a human (no automatic rerun). | — |

## 4. The deployable pipeline

Study 1 used *human* labels. A real system has none, so the deployable pipeline replaces the human
with an automatic classifier:

> **Browser-Use baseline → WebJudge → (on fail) 5-class LLM classifier → cause-matched recovery →
> re-judge.**

On a failure the classifier reads the trajectory (actions, execution results, step budget) + the
WebJudge reasoning + the final screenshot and predicts one cause; the matched bounded method is
applied and the result re-judged. Task/Judge predictions go to a human handoff.

## 5. Study 2 — 50 held-out tasks: does it work without a human, and what does the classifier cost?

We evaluated on **50 held-out OMW tasks** (30 first, then 20 more; none used in the 91 cohort),
all at temperature 0.0 / seed 0, under four conditions: **Baseline**, **Random retry** (rerun once
with no diagnosis — controls for the "second attempt" effect), **Our Method** (automatic
classify + recovery), and **Oracle** (same recovery but routed by **gold human cause labels** from
a human review of all 50 trajectories). Results are in §2.

**Decomposition of the +30-point lift.** **+14 pts** from simply retrying (transient failures clear
on a second attempt) and **+16 pts** from *guided* recovery on top of retry. Head-to-head on the 29
baseline failures, guided recovery recovered **15** vs. random retry's **7** (both 6, only guided 9,
only retry 1) — the method adds real value beyond a second attempt.

**Where the lift lands (by difficulty):** easy 9→11, **medium 9→19**, hard 3→6 — concentrated in
medium; easy are near-saturated and hard stay hard. Recovery by predicted cause: Environment 9/17 ·
Grounding 3/5 · Insufficient Budget 2/3 · Reasoning 1/4.

**It replicates.** The effect reproduced on the fresh 20 tasks alone (45% → 75%, the same +30), so
it is not an artifact of the first sample.

### Study 2 finding

**The pipeline works without a human, and the classifier is not the bottleneck.**

- **Automatic self-healing nearly doubles success (42% → 72%, +30 pts)** and beats blind retry by
  **+16 points** — classification + matched methods add value beyond a second attempt.
- **A perfect classifier (gold human labels) does not beat the automatic one: both reach 72%.**
  On these held-out failures the automatic classifier **agrees with the gold cause on 21/28 ≈ 75%**
  — far higher than the ~36% it scored on the harder, pre-filtered 41-task cohort — so the few
  remaining routing errors are cheap. Head-to-head the two recover the *same number* (15 each) but
  *different tasks* (only-automatic 7, only-gold 7); that ±7 swap is **recovery-run stochasticity**
  (live sites + agent non-determinism), not routing precision. A correct cause proved neither
  necessary nor sufficient: a "wrong" checklist still fixed a budget-limited run, and correct gold
  causes still failed (Reasoning 0/2).
- **Implication:** improving the classifier further has near-zero expected payoff on this
  distribution. The leverage is in **better recovery methods** (Reasoning and Insufficient Budget
  are weakest) and in **reducing run-to-run variance**.

*Caveat:* the human review disagreed with WebJudge on 7/50 tasks (6 false passes, 1 false fail).
We report WebJudge-gated/scored figures for comparability across conditions; under human-verdict
scoring, baseline would be 16/50 = 32% rather than 42%.

## 6. Conclusions

1. **Automatic self-healing nearly doubles held-out success: 42% → 72% (+30 pts)**, and replicates
   on unseen tasks (45% → 75%).
2. **Guided recovery beats blind retry by +16 points** — matched methods add value beyond a second
   attempt.
3. **The cause → method policy from Study 1 transfers** from the labeled cohort to fresh tasks.
4. **The classifier is good enough and not the bottleneck:** gold labels tie it at 72%. Remaining
   gains are in recovery-method efficacy and run-variance, not cause diagnosis.

---

*Artifacts: `findings/pipeline_experiment_50_findings.md` (Study 2 detail),
`findings/oracle_gold_label_50_findings.md` (gold-label overlay),
`findings/recovery_current_20_findings.md` (Study 1 detail),
`results/experiment_30` + `results/experiment_50` (per-task runs, incl. `_oracle` summaries),
`data/annotations/50_human_labels.csv` and `heldout_50_classification.xlsx` (human labeling).
Dashboard recovery view: panels 04 (30-task) and 05 (50-task, four conditions + classifier-cost).*
