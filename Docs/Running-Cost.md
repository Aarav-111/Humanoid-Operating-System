# Running cost

HOS runs its AI model through the OpenAI API, so the laptop needs no GPU.

| Item | Cost (est.) |
| --- | --- |
| Typical task (4 calls) | about $0.006 (Rs 0.59) |
| 100 typical tasks | about $0.60 (Rs 59) |
| 100 worst-case tasks (2 replans each) | about $1.47 (Rs 143) |
| Planning all 200 LIBERO-PRO tasks (K9D-v2) | $0.61 (69 calls) |

Model: `gpt-6-luna`, standard tier ($0.10 per 1M input tokens, $0.50 per 1M output). These are estimates; S1.5-SRC prints real token counts in its `[timing]` lines.
