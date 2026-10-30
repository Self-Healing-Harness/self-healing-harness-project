# Oracle Overlay — Gold Human Cause Labels vs. the Classifier (Held-out OMW, n=50)

## 1. Question

The deployable pipeline routes recovery with an **automated classifier**. How much does that
classifier cost us? If we replace it with **gold human cause labels** (a perfect classifier),
does end-to-end success improve? This runs the fourth condition on the same 50 held-out tasks.

Gold labels come from a human review of all 50 trajectories
(`data/annotations/50_human_labels.csv`): a human verdict and a cause label per task.

## 2. Method

**Oracle condition.** Identical to Our Method, with one change: on each baseline failure the
recovery method is matched to the **gold human cause** instead of the classifier's prediction.
Everything else is held constant — same WebJudge baseline gate, same bounded recovery methods,
same WebJudge re-scoring, **temperature 0.0, seed 0, 5 workers, google/gemini-3-flash-preview,
Browser Use 0.13.11**. The 50 baselines are reused (not re-run); only the recoverable failures
get a fresh guided rerun. Task/Judge gold label → human handoff (not auto-recovered).

**Gated on WebJudge, scored by WebJudge** so the oracle is directly comparable to the other
three conditions. The 29 WebJudge baseline failures carry gold causes: Environment 15,
Grounding 6, Insufficient Budget 4, Reasoning 2, Task/Judge 2 (one of which is a WebJudge
false-negative the human marked as actually-success → routed to handoff).

## 3. Headline result — the classifier costs nothing on final success

| Condition | Passed | Success rate |
|---|---:|---:|
| Baseline (single run) | 21 / 50 | 42% |
| Random retry (blind rerun) | 28 / 50 | 56% |
| Our Method (classifier + recovery) | 36 / 50 | **72%** |
| **Our Method + Gold labels (oracle)** | 36 / 50 | **72%** |

**Gold labels did not beat the classifier: both land at 36/50 = 72%. Classifier cost = 0 points.**

## 4. Why — the classifier is already accurate enough, and recovery is stochastic

**The classifier agreed with the gold cause on 21/28 = 75%** of the labeled failures — far above
the ~36% measured on the older, pre-filtered 41-cohort. On this fresh held-out set the classifier
is good, so correct routing changes few decisions.

**Head-to-head on the 29 failures:** each recovered exactly **15**. Overlap is a perfect wash —
recovered by both 8, **only Our Method 7, only Gold 7**. They recover *different* tasks but the
*same number*.

**By subset the two swap, within noise:**

| Subset | Our Method | Gold oracle |
|---|---:|---:|
| First 30 | 21/30 = 70% | 19/30 = 63% |
| Fresh 20 | 15/20 = 75% | 17/20 = 85% |
| Combined 50 | 36/50 = 72% | 36/50 = 72% |

Gold is 2 worse on the first 30 and 2 better on the fresh 20 — the ±7 task swap is dominated by
**recovery-run stochasticity** (live sites and agent non-determinism flip a guided rerun
independently of whether the cause was "right"), not by cause-routing precision.

**A correct cause is neither necessary nor sufficient for recovery.** Of the 8 failures where the
classifier and gold disagreed on the cause, routing changed the outcome on only 3 — gold won 1,
lost 2:
- `515f2e58…` classifier Reasoning (recovered) vs. gold Insufficient Budget (failed) — the
  "wrong" checklist method actually fixed a budget-limited run.
- `29b7372d…` classifier Environment (failed) vs. gold Grounding (recovered) — gold's method won.
- `3ae28b3c…` classifier Grounding (recovered) vs. gold Task/Judge (handoff) — see §5.

Gold recovery by cause: Environment 10/15, Grounding 3/6, Insufficient Budget 2/4, Reasoning 0/2
— the same cause ranking as the classifier run, confirming recovery efficacy (not routing) is the
limiter.

## 5. Measurement caveat — human verdict vs. WebJudge

The human review disagreed with WebJudge on **7 of 50 tasks**: 6 WebJudge-passes the human marked
as failures, and 1 WebJudge-failure the human marked as a success (`3ae28b3c…`). Because the
pipeline is WebJudge-gated and WebJudge-scored (it has to be — there is no human in the loop at
deploy time), those cases are handled by WebJudge, and `3ae28b3c…` scores as "not recovered" for
the oracle (correctly routed to human handoff) even though the agent had actually succeeded. Under
a human-verdict scoring, baseline success would be 16/50 = 32% rather than 42%; we report the
WebJudge figures for comparability and flag the gap here.

## 6. Findings

1. **A perfect cause classifier does not improve end-to-end success on this held-out set
   (72% → 72%).** The classifier is not the bottleneck.
2. **The classifier is already strong here (~75% cause agreement with gold)** — much better than
   the old 41-cohort (~36%) — so the remaining routing errors are cheap.
3. **Recovery success is dominated by run stochasticity and method efficacy, not routing
   precision.** Mis-routed methods still succeed as guided reruns; correct routing still fails when
   the method can't fix the task (Reasoning 0/2).
4. **Implication for where to invest:** improving the classifier further has near-zero expected
   payoff on this distribution. The leverage is in **better recovery methods** (especially
   Reasoning and Insufficient Budget) and in **reducing run-to-run variance**, not in cause
   classification.

## 7. Limitations

- n = 50; the ±7 swap and per-cause denominators are small — the "wash" is an equality within
  noise, not a proof of exact equivalence.
- WebJudge-gated/scored; the human-verdict gap (§5) means absolute rates depend on the judge.
- Oracle reuses the baselines but each recovery is a fresh live run, so stochasticity is real.

## 8. Artifacts

- Gold labels: `data/annotations/50_human_labels.csv` → `data/oracle_labels_50.json`.
- Rollups: `results/experiment_30/experiment_summary_oracle.json` and
  `results/experiment_50/experiment_summary_oracle.json`.
- Dashboard recovery view panel 05: the 4th condition **"Our Method + Gold labels (oracle)"** and
  a **"Classifier cost (gold vs. ours)"** card; per-task badges B / N / O / G, with
  `predicted → gold: <cause>` shown where they disagree.
- Rerun: `scripts/run_pipeline_experiment.py --mode oracle --oracle-labels data/oracle_labels_50.json`
  (per group, `--resume`).
