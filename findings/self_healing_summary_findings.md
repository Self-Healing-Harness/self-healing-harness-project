# Self-Healing Web Agents — Summary of Findings

*Browser-Use baseline → automatic failure classification → cause-matched recovery.*

## 1. Motivation

Web agents fail on roughly half of realistic tasks: they hit site blocks, mis-read a
requirement, click the wrong element, or run out of steps. In a deployed system there is no
human watching each run, so the open question is:

> **When an agent fails, can the system diagnose *why* and automatically recover — without a
> human in the loop?**

This work builds a self-healing harness on top of a Browser-Use agent (judged by WebJudge) and
measures how much automatic, cause-matched recovery raises task success on the Online-Mind2Web
(OMW) benchmark.

## 2. Study 1 — 91-task cohort: what fails, and does cause-matched recovery help?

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

**Key finding — Reasoning failures overlap with budget exhaustion.** A number of failures first
labeled **Reasoning** turned out not to be bad planning at all: the agent's plan was sound and it
was making correct progress, but it simply **ran out of its 15-step budget** before completing and
verifying the task. These were recoverable not by a reasoning checklist but by **giving the agent
more steps**. This is why we split the original over-broad "Reasoning" bucket into two causes —
**Reasoning** (genuinely wrong plan despite usable controls and spare steps) and **Insufficient
Budget** (on-track but cut off by the step ceiling) — and gave Insufficient Budget its own recovery
method: rerun with the budget raised from 15 to 30 steps.

**Why this motivates the method.** Even with a *single* bounded retry, ~1 in 3 baseline failures
is recoverable when the cause is known — enough signal to justify building the full pipeline. The
study also fixed two design decisions: (a) the **five-class taxonomy** (Environment, Reasoning,
Grounding, Insufficient Budget, Task/Judge) — including the Reasoning / Insufficient Budget split
above — and (b) the **cause → method mapping** below, which became the recovery policy for the
deployable system.

**The recovery policy (deterministic, one per cause):**

| Cause | What recovery does | Budget |
|---|---|---|
| Environment | Reload once; if a CAPTCHA / 403 / login / outage persists, stop — never bypass it. | 15 |
| Reasoning | Turn every task requirement into a checklist; finish only with visible evidence per item. | 15 |
| Grounding | Verify page-state after each action; retarget by role / name / label / text, not a stale index. | 15 |
| Insufficient Budget | Rerun with the step ceiling raised to 30. | 30 |
| Task/Judge | Hand off to a human (no automatic rerun). | — |

## 3. The deployable pipeline

Study 1 used *human* labels. A real system has none, so the deployable pipeline replaces the
human with an automatic classifier:

> **Browser-Use baseline → WebJudge → (on fail) 5-class LLM classifier → cause-matched recovery →
> re-judge.**

On a failure the classifier reads the trajectory (actions, execution results, step budget) + the
WebJudge reasoning + the final screenshot and predicts one cause; the matched bounded method is
applied and the result re-judged. Task/Judge predictions go to a human handoff.

## 4. Study 2 — 50 held-out tasks, three conditions

We evaluated on **50 held-out OMW tasks** (30 first, then 20 more; none used in the 91 cohort),
all at temperature 0.0 / seed 0, under three conditions:

- **Baseline** — one agent run.
- **Random retry** — on a failure, rerun once with no diagnosis or guidance (controls for the
  "second attempt" effect).
- **Our Method** — classify the failure and apply the matched recovery.

**Headline result:**

| Condition | Passed | Success rate | Lift vs. baseline |
|---|---:|---:|---:|
| Baseline (single run) | 21 / 50 | **42%** | — |
| Random retry (blind rerun) | 28 / 50 | **56%** | +14 pts |
| **Our Method** (classify + recovery) | **36 / 50** | **72%** | **+30 pts** |

**Decomposition of the +30-point lift:** **+14 pts** from simply retrying (transient failures
clear on a second attempt) and **+16 pts** from *guided* recovery on top of retry. Head-to-head on
the 29 baseline failures, guided recovery recovered **15** vs. random retry's **7** (recovered by
both 6, only guided 9, only retry 1) — the method adds real value beyond a second attempt.

**Where the lift lands (by difficulty):** easy 9→11, **medium 9→19**, hard 3→6 — the gain
concentrates in medium tasks; easy are near-saturated and hard stay hard.

**Recovery by predicted cause (Our Method):** Environment 9/17 · Grounding 3/5 · Insufficient
Budget 2/3 · Reasoning 1/4. Environment dominates the fresh failure mix (17/29) and recovers well
via a single reload; Reasoning is hardest to recover.

**Robust to a weak classifier, and it replicates.** The classifier agrees with human labels only
~36% of the time, yet the end-to-end lift holds — a mis-routed method is still a guided rerun that
can succeed. The effect reproduced on the fresh 20 tasks alone (45% → 75%, the same +30), so it is
not an artifact of the first sample.

## 5. Conclusions

1. **Automatic self-healing nearly doubles held-out success: 42% → 72% (+30 pts)**, and replicates
   on unseen tasks.
2. **Guided recovery beats blind retry by +16 points** — classification + matched methods add
   value beyond a second attempt.
3. **The cause → method policy (from Study 1) transfers** from the labeled cohort to fresh tasks.
4. **The method tolerates an imperfect classifier**, so it works without human labels — but
   diagnosis accuracy (~36%) is the main remaining lever on how targeted recovery can be.

## 6. Next — human-label (oracle) condition *(to be added)*

The three conditions above use the **automatic** classifier. A fourth condition — recovery with
**human labels** on the same 50 tasks — will quantify exactly what the imperfect classifier costs
(the Oracle − Our Method gap). Human labeling tooling is ready (the trajectory-judging container
and the classification workbook). Results to be filled in once the 29 held-out failures are
labeled.

| Condition | Success rate |
|---|---:|
| Baseline | 42% |
| Random retry | 56% |
| Our Method (automatic labels) | 72% |
| **Our Method + human labels (oracle)** | *to be added* |

---

*Artifacts: `findings/pipeline_experiment_50_findings.md` (full Study-2 detail),
`results/experiment_30` + `results/experiment_50` (per-task runs),
`data/annotations/heldout_50_classification.xlsx` and the trajectory gallery (human labeling).*
