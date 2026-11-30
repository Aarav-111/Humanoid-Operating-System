"""Progress of the official run: tasks and episodes done, success so far per cell, rough time left."""
import json, os, time, collections
p = "/home/claude/libero/k9v/results_official/official_eval.jsonl"
rows = [json.loads(l) for l in open(p)] if os.path.exists(p) else []
cells = collections.defaultdict(lambda: [0, 0])
for r in rows:
    cells[r["suite"]][0] += r["success"]; cells[r["suite"]][1] += 1
n = len(rows)
tasks = len({(r["suite"], r["task"]) for r in rows})
print(f"episodes {n}/10000, tasks {tasks}/200, success so far {sum(c[0] for c in cells.values())}/{n}"
      + (f" = {100 * sum(c[0] for c in cells.values()) / n:.1f}%" if n else ""))
if cells:
    print("cell means so far:", " ".join(f"{k.replace('libero_', '')}={100 * v[0] / v[1]:.0f}%" for k, v in sorted(cells.items())))
st = "/home/claude/libero/k9v/results_official/run.log"
if os.path.exists(st):
    for l in open(st).read().splitlines()[-2:]:
        print("log:", l[:160])
