# Phase 2 Baseline Report

Phase 2 is complete. The fixed task selection is stored in `data/evaluation_set.json`, with reproducibility metadata in `data/evaluation_set_manifest.json`.

## Pilot verification

The deterministic seed-42 pilot exercised two tasks from each difficulty level with both SeeAct and Browser Use. Trajectory inspection exposed and resolved missing-screenshot handling in WebJudge and established the separate failure-classification workflow.

## Full 90-task baseline

| Field | Result |
|---|---|
| Batch | `20261017T151053Z-a1cf28` |
| Harness | Browser Use 0.13.11, no healing |
| Agent model | `google/gemini-3-flash-preview` |
| WebJudge model | `google/gemini-3.1-flash-lite` |
| Tasks | 90: 30 easy, 30 medium, 30 hard |
| Evaluated | 90 / 90 |
| Passed | 50 |
| Failed | 40 |
| Pass rate | 55.6% |
| Classified failures | 40 / 40 |
| Runtime | 2h 0m 40.7s |
| Estimated Agent + WebJudge cost | $2.06–$8.56 USD |

The cost is a retrospective range based on the pricing snapshot and estimated token usage. Historical exact provider charges were not recorded.

## Failure distribution

| Primary cause | Count | Share of failures |
|---|---:|---:|
| Reasoning | 21 | 52.5% |
| Grounding | 10 | 25.0% |
| Task/Judge | 7 | 17.5% |
| Environment | 2 | 5.0% |
| **Total** | **40** | **100%** |

## Reproducibility and artifacts

- Direct Agent, WebJudge, and chat-classifier calls use temperature `0.0`.
- JEV and Pi Codex do not expose a temperature parameter through their selected interfaces.
- The complete 90-task Browser Use trajectories, screenshots, evaluations, and classifications are versioned under `results/browser_use/` using Git LFS.
- Batch metadata is stored at `results/batches/20261017T151053Z-a1cf28.json`.
