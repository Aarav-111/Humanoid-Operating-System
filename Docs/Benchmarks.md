# Benchmarks

| Benchmark | Tests | HOS result | Details |
| --- | --- | --- | --- |
| LIBERO-PRO | Manipulation when positions, objects, scene, wording or task change | **93.8%** (K9D-v2, official, 10,000 episodes) | [Write-up](../Benchmarks/LIBERO-PRO/K9D-v2/README.md) |
| MMRO | Robot reasoning | **99%** (K5D, self-administered) | [Dataset](../Benchmarks/MMRO) |
| HOS-BT | 10 real household tasks on hardware | **59%** (HOS X), 29.8% (HOS 1.5) | [HOS-BT](../Benchmarks/HOS-BT) |

## LIBERO-PRO breakdown

| Measure | Score |
| --- | --- |
| All 200 tasks (headline) | 93.80% |
| Without the 3 defective tasks | 95.23% |
| Without all 5 zero-score tasks | 96.21% |
| Environment / Language / Object / Swap / Task | 93.5 / 97.1 / 90.3 / 94.5 / 93.6% |

Check it yourself with the [step-by-step guide](../Benchmarks/LIBERO-PRO/K9D-v2/README.md#14-how-to-check-it). All data is also on [Hugging Face](https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results).
