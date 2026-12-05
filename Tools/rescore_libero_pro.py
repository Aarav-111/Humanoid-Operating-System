#!/usr/bin/env python3
"""Re-score the official K9D-v2 LIBERO-PRO run from its episode log.

Usage: python3 Tools/rescore_libero_pro.py [path/to/official_eval.jsonl]
Prints the total, the score per suite family and per perturbation type,
and the scores without the defective or zero-score tasks.
"""
import json, sys, collections
path = sys.argv[1] if len(sys.argv) > 1 else "Benchmarks/LIBERO-PRO/K9D-v2/results/official_eval.jsonl"
rows = [json.loads(l) for l in open(path)]
def pct(s): return 100 * sum(s) / len(s)
by_fam, by_pert, by_task = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list)
for r in rows:
    fam, pert = r["suite"].rsplit("_", 1)
    by_fam[fam].append(r["success"]); by_pert[pert].append(r["success"])
    by_task[f'{r["suite"]}-{r["task"]}'].append(r["success"])
ok = sum(r["success"] for r in rows)
print(f"Episodes: {len(rows)}  Successes: {ok}  Total: {100*ok/len(rows):.2f}%")
print("By suite family:", {k: round(pct(v), 1) for k, v in sorted(by_fam.items())})
print("By perturbation:", {k: round(pct(v), 1) for k, v in sorted(by_pert.items())})
zero = sorted(t for t, v in by_task.items() if not any(v))
print("Zero-score tasks:", zero)
defective = {"libero_object_env-2", "libero_10_task-8", "libero_10_object-9"}
for name, drop in (("Without the 3 defective tasks", defective), ("Without all zero-score tasks", set(zero))):
    keep = [s for t, v in by_task.items() if t not in drop for s in v]
    print(f"{name}: {sum(keep)}/{len(keep)} = {pct(keep):.2f}%")
