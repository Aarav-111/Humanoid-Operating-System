"""LIBERO-PRO score from an evaluation log: success rate per suite x perturbation cell, Total = mean of the 20 cells."""
import json, sys, collections
SUITES = ["libero_goal", "libero_spatial", "libero_10", "libero_object"]
SETS = [("Obj", "_object"), ("Pos", "_swap"), ("Sem", "_lan"), ("Task", "_task"), ("Env", "_env")]
rows = [json.loads(l) for l in open(sys.argv[1])]
c = collections.defaultdict(lambda: [0, 0])
tasks = collections.defaultdict(lambda: [0, 0])
for r in rows:
    c[r["suite"]][0] += r["success"]; c[r["suite"]][1] += 1
    tasks[(r["suite"], r["task"])][0] += r["success"]; tasks[(r["suite"], r["task"])][1] += 1
print(f"{'suite':16s}" + "".join(f"{n:>8s}" for n, _ in SETS))
cells = []
for su in SUITES:
    line = f"{su:16s}"
    for n, sfx in SETS:
        s, t = c[su + sfx]
        line += f"{(s / t if t else float('nan')):8.2f}" if t else f"{'-':>8s}"
        if t:
            cells.append(s / t)
    print(line)
n_ep = sum(v[1] for v in c.values())
print(f"episodes {n_ep}, cells with data {len(cells)}/20, mean of cells {sum(cells) / max(1, len(cells)):.4f}")
if len(sys.argv) > 2:
    for k, (s, t) in sorted(tasks.items()):
        if s < t:
            print(k, f"{s}/{t}")
