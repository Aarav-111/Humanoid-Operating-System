#!/usr/bin/env python3
"""Check that the official LIBERO-PRO log gives 9,380 of 10,000 (93.80%)."""
import json
rows = [json.loads(l) for l in open("Benchmarks/LIBERO-PRO/K9D-v2/results/official_eval.jsonl")]
ok = sum(r["success"] for r in rows)
good = len(rows) == 10000 and ok == 9380
print("PASS" if good else f"FAIL: {ok}/{len(rows)}")
raise SystemExit(0 if good else 1)
