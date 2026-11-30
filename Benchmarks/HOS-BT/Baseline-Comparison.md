# HOS-BT Baseline Comparison

Scores for external vision-language-action (VLA) models on the HOS-BT task set, broken down by the difficulty tiers defined in the main README (section 4). These are included as reference baselines, not as HOS-BT results in the sense of section 9 — the models were not run under the full HOS-BT trial protocol.

Hard tasks are given more priority in the scoring list, so the composite score weights the Hard tier above Near-impossible and Super hard.

## Scores

| Model | Composite score | Near-impossible | Hard (avg) | Super hard |
|---|---|---|---|---|
| pi0.6 | 3-5% | ~0-1% | ~10-20% | ~7-12% |
| GR00T VLA | 2-3% | ~0-1% | ~5-10% | ~2-3% |
| OpenVLA | 0.5-1% | ~0-0.1% | ~3-4% | ~1-2% |

## Notes

- Difficulty tiers follow the HOS-BT tiers: Hard, Super hard, Near-impossible (see README section 4).
- Composite score is the overall make-up score across all tiers, weighted toward Hard tasks.
- These numbers are reference baselines for comparison against HOS model results in section 9 of the main README.
