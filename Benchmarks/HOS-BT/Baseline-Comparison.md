# HOS-BT Baseline Comparison

Scores for external vision-language-action (VLA) models on the HOS-BT task set, broken down by the difficulty tiers defined in the main README (section 4). These are included as reference baselines, not as HOS-BT results in the sense of section 9 — the models were not run under the full HOS-BT trial protocol.

Hard tasks are given more priority in the scoring list, so the composite score weights the Hard tier above Near-impossible and Super hard.

## Scores

| Model | Composite score | Near-impossible | Hard (avg) | Super hard |
|---|---|---|---|---|
| pi0.6 | 3-5% | ~0-1% | ~10-20% | ~7-12% |
| GR00T VLA | 2-3% | ~0-1% | ~5-10% | ~2-3% |
| OpenVLA | 0.5-1% | ~0-0.1% | ~3-4% | ~1-2% |
| HOS 1.5 | 25.4% | 4.7% | 33.6% | 21.7% |

## Notes

- Difficulty tiers follow the HOS-BT tiers: Hard, Super hard, Near-impossible (see README section 4).
- Composite score is the overall make-up score across all tiers, weighted toward Hard tasks.
- These numbers are reference baselines for comparison against HOS model results in section 9 of the main README.
- All scores in this table, HOS 1.5 included, are L2 Tabletop results (see README section 7).
- HOS 1.5's tier scores (Hard 33.6%, Super hard 21.7%, Near-impossible 4.7%) are the averages of its task scores in each tier (T1, T2 and T6 re-scored on 17 December 2026). Its composite score (25.4%) is a task-count-weighted average across the 10 HOS-BT tasks (6 Hard : 2 Super hard : 2 Near-impossible): (6x33.6 + 2x21.7 + 2x4.7) / 10. This differs from the Composite score given for the external VLA models, which was reported directly rather than derived with this formula.
- HOS 1.5 scores well above all three external VLA baselines on every tier and on the composite.
