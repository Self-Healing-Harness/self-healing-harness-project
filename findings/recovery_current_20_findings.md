# Failure-Cause Recovery Batch Findings (Amended Cohort)

## 1. Scope

This document reports the completed recovery batch over **all failure-cause tasks** in
the amended 91-task cohort. The 35 human-labeled failures across the four primary causes
were rerun with the legacy cause-aware recovery methods. The goal was to measure recovery
effectiveness per cause before running the deterministic condition across the whole
cohort (including the 50 baseline passes).

An initial balanced sample ran five tasks per cause (20 tasks, 10 recovered); this batch
extends that to every failure in the four causes (35 tasks). The four **Task/Judge**
cases were then run with case-specific methods (see §4b). Only the two human-confirmed
Success cases remain pending.

- Batch id: `recovery_current_20`
- Agent: Browser Use 0.13.11, `google/gemini-3-flash-preview`
- WebJudge: `google/gemini-3.1-flash-lite`
- Workers: 5 per cause (causes run sequentially), headless
- Artifacts: `results/recovery_current_20/<task_id>/`
- Batch summary: `results/batches/recovery_current_20.json`
- Cohort definition: `data/recovery_91.json`

The amended cohort splits the former over-broad "Reasoning" label into **Reasoning**
and **Insufficient Budget**, so budget-exhaustion failures are now treated and measured
as their own cause.

## 2. Legacy cause-aware recovery methods

Each failure was rerun once with the bounded method matched to its finalized human label.

| Cause | Legacy recovery method | Stop rule |
|---|---|---|
| Insufficient Budget | Raise the action budget to 30 steps; otherwise keep the baseline policy. | Stop on success or budget exhaustion. |
| Reasoning | Convert every explicit requirement into a checklist; require visible evidence or an explicit unavailable status per item. | Stop on success, repeated omission, or budget exhaustion. |
| Grounding | Refresh page structure and retarget by accessible role / name / label / text instead of the failed index; select an alternate element if the first is wrong, then verify the state change. | Stop when the same mismatch recurs or the target is absent. |
| Environment | Reload once, inspect for access blockers, then use at most one clean-session retry. Never bypass access controls. | Stop when the blocker persists. |

## 3. Overall result

| Metric | Result |
|---|---:|
| Tasks run | 35 (all failures in the 4 causes) |
| Scoreable (valid for effectiveness) | 35 / 35 |
| Provider-excluded | 0 |
| **Recovered** | **12 / 35 (34%)** |
| Not recovered | 23 / 35 |
| `recovery_pass` vs WebJudge `pass` agreement | 35 / 35 |

Every run completed and was valid for effectiveness — no OpenRouter HTTP 402 capacity
exclusions. The 34% figure is therefore a clean effectiveness rate. All 23 non-recoveries
stopped on a clean `<cause>_recovery_exhausted` reason.

## 4. Recovery by cause

| Cause | Method | Recovered | Rate |
|---|---|---:|---:|
| Insufficient Budget | raise budget to 30 steps | 2 / 10 | 20% |
| Reasoning | requirement checklist | 3 / 9 | 33% |
| Grounding | semantic retargeting | 3 / 8 | 38% |
| Environment | reload / clean-session retry | 4 / 8 | 50% |
| **Total** | | **12 / 35** | **34%** |

### How the full set compares to the balanced 5-per-cause sample

| Cause | 5-per-cause sample | Full failure set |
|---|---|---|
| Insufficient Budget | 2 / 5 (40%) | 2 / 10 (20%) |
| Reasoning | 3 / 5 (60%) | 3 / 9 (33%) |
| Grounding | 2 / 5 (40%) | 3 / 8 (38%) |
| Environment | 3 / 5 (60%) | 4 / 8 (50%) |
| **Total** | **10 / 20 (50%)** | **12 / 35 (34%)** |

The 15 additional tasks produced only 2 further recoveries (a Grounding newsletter
sign-up and an Environment pet-adoption search). Recovery rates fell for every cause once
the easier, balanced sample was extended to the full failure set, which is the expected
direction: the balanced sample over-represented recoverable cases relative to the true
failure mix.

## 4b. Task/Judge recovery (case-specific methods)

The four Task/Judge cases were run individually with the method chosen for each (not the
default Task/Judge policy), per direction.

| Task | Method applied | Outcome |
|---|---|---|
| Apartments.com — favorite "Elevate" (Chicago) + virtual tour | Evidence-gated rerun, budget raised to 30 steps | Not recovered — Apartments.com returned HTTP 403 Access Denied + CAPTCHAs this run (environment block) |
| AccuWeather — wind flow map for Belo Horizonte | Evidence-gated rerun, budget raised to 30 steps | Not recovered — persistent AccuWeather bot detection |
| PhET — proton-emission decay, nucleus of 6 protons + 4 neutrons | Task rewritten to remove the contradiction, then evidence-gated rerun | Not recovered — reached the sim but never built the nucleus; the "Isotopes and Atomic Mass" sim does not model proton-emission decay |
| Expedia — Miami things to do, 5 stacked filters | Human-in-the-loop handoff | Excluded from effectiveness (not auto-rerun) |

**Task rewrite (PhET):** the original asked for a "Beryllium nucleus with 6 protons and
4 neutrons," but Beryllium has 4 protons, so 6 protons + 4 neutrons is Carbon-10. The
element was corrected to **Carbon** to match the stated nucleon counts (recorded in the
task's `recovery.json` as `original_task` / `rewritten_task` / `rewrite_reason`). The
rewrite removes the internal contradiction but does not address a second limitation: the
simulation the agent reaches does not simulate proton-emission decay.

**Result:** 0 / 3 scoreable Task/Judge reruns recovered; 1 routed to a human operator.
Two of the three scoreable reruns were defeated by live access controls (403 / bot
detection) that did not appear in the baseline, underscoring that Task/Judge outcomes are
sensitive to site-side variation between paired runs.

### Combined status across all run causes

| Group | Scoreable | Recovered | Excluded | Pending |
|---|---:|---:|---:|---:|
| Insufficient Budget | 10 | 2 | 0 | 0 |
| Reasoning | 9 | 3 | 0 | 0 |
| Grounding | 8 | 3 | 0 | 0 |
| Environment | 8 | 4 | 0 | 0 |
| Task/Judge | 3 | 0 | 1 | 0 |
| Success (judge-only) | 0 | 0 | 0 | 2 |
| **Total** | **38** | **12** | **1** | **2** |

## 5. Per-task outcomes

### Insufficient Budget — raise budget to 30 steps (2/10)

| Task | Outcome |
|---|---|
| Best-rated BBB accredited charity near 12023 | **Recovered** |
| Houston condo for rent ≤ 30% of stated income | **Recovered** |
| Coolmath4Kids 11–12 multiplication quiz, 10/10 | Not recovered |
| Moscow, ID part-time corporate chef job within 5 mi | Not recovered |
| Maryland houses for sale ≤ $60,000 | Not recovered |
| Antitrust Division press releases in 2022 | Not recovered |
| Cheapest certified pre-owned Porsche 911 (given model year) | Not recovered |
| Latest negative reviews from players with 100+ hours | Not recovered |
| Regular weekday jobs near 14810 startable within two weeks | Not recovered |
| Python 3.9 PyPI packages for the Web Environment classifier | Not recovered |

### Reasoning — requirement checklist (3/9)

| Task | Outcome |
|---|---|
| Current temperature for zip 10019 | **Recovered** |
| MLS current standings on Fox Sports | **Recovered** |
| First Best Paper Award talk recording, ICLR 2016 | **Recovered** |
| Lowest-priced black women's plus-size one-piece swimsuit w/ rating | Not recovered |
| Adult husky near zip 10019 | Not recovered |
| Adoptable dogs near zip 21122 | Not recovered |
| Hourly forecast for Boston | Not recovered |
| Used Mercedes-Benz 2004–2012 on KBB | Not recovered |
| Open-box Samsung Galaxy S25 Plus (excellent condition) | Not recovered |

### Grounding — semantic retargeting (3/8)

| Task | Outcome |
|---|---|
| XRP yearly chart | **Recovered** |
| UA/AA London→New York flights arriving 8–11 PM (FlightAware) | **Recovered** |
| Newsletter sign-up with supplied email | **Recovered** |
| Cboe Europe Technology Sector top-mover company code | Not recovered |
| Houses for sale in 85747 with a private pool | Not recovered |
| Single-family house for rent in Houston, 1 bed | Not recovered |
| Most-reviewed CVS Health Brand gluten-free multivitamins | Not recovered |
| Young cats in Seattle, newest additions | Not recovered |

### Environment — reload / clean-session retry (4/8)

| Task | Outcome |
|---|---|
| Play the latest NBA TV video | **Recovered** |
| Premier real estate agent in St. Augustine, FL | **Recovered** |
| Pass the first trending chess puzzle | **Recovered** |
| Cats for adoption within 10 mi of zip 94587 | **Recovered** |
| Figure comparing women's unemployment trends, IL vs. MI | Not recovered |
| Frozen vegan cheese pizza $5–10 on Target | Not recovered |
| Closest GameStop store location and hours to a ZIP | Not recovered |
| Most-viewed TED talk on robots within a duration range | Not recovered |

## 6. Findings

1. **Clean 34% recovery across all failure causes.** Bounded, cause-aware recovery
   repaired about a third of failures with no provider exclusions, so the rate is directly
   interpretable.
2. **Budget-raising alone is the weakest method** at 2/10. More steps help some long
   workflows (charity search, income-capped condo) but not tasks that fail on execution
   logic rather than step count (timed quiz, multi-filter job/listing searches,
   constrained product lookups).
3. **Grounding held up on extension** (3/8, ≈ its sample rate). The retargeting repair
   reliably fixes a wrong click but does not, by itself, drive multi-constraint "find the
   listing/code matching N conditions" tasks to a verified final state.
4. **Environment recovered best** (4/8). Successes were transient-access cases resolved by
   a fresh run; the misses were genuine site/content limitations (Target availability,
   a data-figure task, duration/location-constrained lookups).
5. **Reasoning checklists recovered the same three tasks as the sample** and no new ones,
   consistent with the earlier finding that a checklist prompt improves evidence
   discipline more than execution.
6. **Judge agreed with the harness on every task** (35/35), so no outcome depended on a
   judge-only ruling.
7. **The dominant residual failure is live site blocking.** 17 of the 27 not-recovered
   tasks (63%) failed on CAPTCHA / 403 / Cloudflare bot detection — not on agent logic
   (see §6b). These are out of scope for safe automated recovery and need a human in the
   loop or an authenticated session. Together with the two budget-exhaustion and one
   stall case, the main residual failures are environmental and human-in-the-loop, not
   reasoning or grounding defects the harness can self-heal.

## 6b. Failure analysis of the 27 not-recovered tasks

Each not-recovered task (26 scoreable failures across the four causes and Task/Judge, plus
the Miami human handoff) was inspected from its final-state screenshot and WebJudge
reasoning. The main failure was assigned to one mode.

### Failure taxonomy

| Main failure mode | Count | Needs human-in-the-loop? |
|---|---:|---|
| Live site block — CAPTCHA / 403 / Cloudflare bot detection | 17 | **Yes** — agent cannot and must not bypass |
| Budget exhaustion (ran out of steps near completion) | 2 | Partly — a larger budget may help |
| Wrong method (ignored the site's own sort/filter) | 2 | No — prompt/policy fix |
| Grounding / wrong final answer | 2 | No — agent-side correctness |
| Task impossible or site limitation | 3 | No — unwinnable as specified |
| Agent stall (repeated NO ACTION) | 1 | Yes — handed off to a human |

**17 of 27 (63%) are live access blocks.** This is the dominant residual failure mode and
is not addressable by any of the bounded recovery methods; it requires a human (or an
authenticated/allowlisted session). It is the evidence base for the project's second
headline finding.

### Per-task main failure (durable evidence frame)

Frames are the final recovery-run screenshot unless noted; interactive PageGuide evidence
collections were generated separately for visual review.

| Cause | Task | Main failure | Evidence frame |
|---|---|---|---|
| Insufficient Budget | Coolmath 11–12 quiz | Budget exhausted — answered 9/10, hit 30-step ceiling before #10 | `results/recovery_current_20/1223b07536a87e0170ff87cbbebd1d3c/trajectory/0029.png` |
| Insufficient Budget | Moscow ID chef job | Wasted navigation (Ohio boards for an Idaho search) + 404/CAPTCHA | `.../28e7574e7bd6d14f36d2988a5ef2bd23/trajectory/0029.png` |
| Insufficient Budget | Maryland houses ≤ $60k | CAPTCHA / "Press & Hold" on every real-estate site | `.../2dd41b1d0e8f389d0683f4a4627abfe6/trajectory/0027.png` |
| Insufficient Budget | Antitrust press releases 2022 | justice.gov filter returned 403; search engines blocked | `.../4f903626f632586fe4728d6664947bab/trajectory/0029.png` |
| Insufficient Budget | Cheapest CPO Porsche 911 | Filters applied but price-sort control never worked | `.../c3a333968fc3c43d7f2688f425a0d633/trajectory/0027.png` |
| Insufficient Budget | 100h+ negative reviews | Wrong filter value (`filter_playtime_min=6000`), 100h not enforced | `.../c801d1c951f59297f526bab84fa86c6e/trajectory/0027.png` |
| Insufficient Budget | Weekday jobs near 14810 | CAPTCHA / 403 across all job platforms | `.../d8e2a81fa621ce4737e5ea85671b630e/trajectory/0029.png` |
| Insufficient Budget | PyPI Python 3.9 web-env | Persistent CAPTCHA on PyPI search | `.../fe33894188d20d7469f37a9fd855e7ff/trajectory/0028.png` |
| Reasoning | Kohl's black swimsuit | Kohl's 403; used search engines instead of on-site filter/sort | `.../824eb7bb0ef1ce40bfd49c12182d9428/trajectory/0013.png` |
| Reasoning | Adult husky near 10019 | adoptapet 403 + search CAPTCHAs | `.../b69eb4de621e9e265676daac44938f3f/trajectory/0014.png` |
| Reasoning | Adoptable dogs near 21122 | CAPTCHA + 403 blocking | `.../cad62d2be0c53f08a416457486b3db23/trajectory/0011.png` |
| Reasoning | Boston hourly forecast | AccuWeather 403 every attempt | `.../f00e7accfb.../trajectory/0014.png` |
| Reasoning | KBB used Mercedes | KBB 403; all search deep-links blocked | `.../f27c0a7b8b.../trajectory/0013.png` |
| Reasoning | Open-box Galaxy S25 Plus | Task impossible — Best Buy open-box filter returns zero results | `.../fc53ddd342.../trajectory/0014.png` |
| Grounding | Cboe top mover (code) | Right company (Hexagon AB), wrong ticker code reported | `.../01abae9608f2d8752a83e08f136f720c/trajectory/0009.png` |
| Grounding | 85747 houses w/ private pool | CAPTCHA / 403 on every site | `.../2d5a7f95f951a26838289dfd629ae850/trajectory/0014.png` |
| Grounding | Houston 1-bed rental | Persistent CAPTCHA / 403 | `.../aafd1fddea1558466ac6133934d35156/trajectory/0014.png` |
| Grounding | CVS gluten-free multivitamins | CVS 403 Access Denied across all routes | `.../afcebfed28.../trajectory/0014.png` |
| Grounding | Young cats in Seattle | CloudFront 403; Petfinder down | `.../b1ce968a36.../trajectory/0011.png` |
| Environment | IL vs MI unemployment figure | Site offers no side-by-side comparison feature | `.../1b867afecf072cb877ebfa4069263746/trajectory/0014.png` |
| Environment | Target vegan pizza $5–10 | Target "Press & hold" CAPTCHA could not clear | `.../b64f938af842f6a1b4489d0e49a785a7/trajectory/0005.png` |
| Environment | Closest GameStop store | Cloudflare block; stopped after reload per protocol | `.../b7258ee05d.../trajectory/0002.png` |
| Environment | Most-viewed TED robots talk | Wrong method — manual scan instead of sort/filter | `.../bb5d90e6f2.../trajectory/0013.png` |
| Task/Judge | PhET nucleus (rewritten to Carbon) | Budget exhausted at the Decay screen; sim also can't model proton emission | `.../1ab384fb3a791edfb410213cc6b82151/trajectory/0014.png` |
| Task/Judge | Belo Horizonte wind map | CAPTCHA / 403 even at 30 steps | `.../853afd530c72f4b00ffc32ae854efaf8/trajectory/0027.png` |
| Task/Judge | Apartments.com 'Elevate' | 403 + CAPTCHA even at 30 steps | `.../d7c955b47af68e01766fa86d0bee08a7/trajectory/0026.png` |
| Task/Judge | Expedia Miami things-to-do | Agent stall (NO ACTION) on date picker; routed to human (baseline frame) | `results/browser_use/e43cbc8a0bf9e999884928d11006f894/trajectory/0013.png` |

## 7. Limitations

- Per-cause denominators are still small (8–10); rates should be read as indicative.
- Live websites and provider behavior can vary between paired baseline and recovery runs
  even at temperature 0.0.
- Human labels select the recovery method retrospectively; a deployed system would need a
  validated online cause detector.
- This batch covers the 35 failures in the four causes plus the 4 Task/Judge cases. Only
  the two human-confirmed Success cases remain to be run, and regression on the 50
  baseline passes is still pending.
- Task/Judge denominators are tiny (3 scoreable) and two runs were lost to live access
  controls, so no conclusion should be drawn about Task/Judge recoverability.

## 8. Next steps

1. Re-run the two access-blocked Task/Judge cases (Apartments.com, AccuWeather) when the
   sites are reachable, to separate the method from site-side blocking.
2. Run the remaining judge-only Success cases to close out the 41 recoverable failures.
3. Run the deterministic condition across all 91 tasks, including the 50 baseline passes,
   and inspect every regression.
4. Report recovered / not-recovered / provider-excluded / regressed separately by
   human-labeled cause.

## 9. Dashboard

The current-recovery view reads these artifacts live via `/api/recovery-91`
(`scripts/project_dashboard.py` → `_recovery_91`). It shows totals (39 completed, 12
recovered, 2 pending) and a **Recovery results by cause** panel (`causeResults`) with
recovered / scoreable per cause (and an "excluded" count for the Task/Judge human
handoff), plus the full task list. The Task/Judge runner is
`scripts/run_taskjudge_recovery.py`.
