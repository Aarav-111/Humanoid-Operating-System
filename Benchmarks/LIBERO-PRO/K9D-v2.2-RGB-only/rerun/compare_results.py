"""Compare your rerun with the published run, episode by episode.

  python compare_results.py MY_RUN_OUT_DIR

MY_RUN_OUT_DIR holds tasks/SUITE-TASK.jsonl files, one line per episode with suite, task, episode and success.
Only the episodes you ran are compared.
"""
import glob, json, os, sys, collections

HERE = os.path.dirname(os.path.abspath(__file__))
OFFICIAL = os.path.join(os.path.dirname(HERE), "results", "official_eval.jsonl")
off = {}
for line in open(OFFICIAL):
    r = json.loads(line)
    off[(r["suite"], r["task"], r["episode"])] = r["success"]
mine = {}
for f in glob.glob(os.path.join(sys.argv[1], "tasks", "*.jsonl")):
    for line in open(f):
        try:
            r = json.loads(line)
        except Exception:
            continue
        mine[(r["suite"], r["task"], r["episode"])] = r["success"]
cells = collections.defaultdict(lambda: [0, 0, 0, 0])   # mine ok, official ok, agree, n
for k, s in mine.items():
    if k not in off:
        continue
    c = cells[k[0]]
    c[0] += s; c[1] += off[k]; c[2] += (s == off[k]); c[3] += 1
tot = [sum(c[i] for c in cells.values()) for i in range(4)]
for su, (a, b, g, n) in sorted(cells.items()):
    print(f"{su:24s} episodes {n:4d}  yours {100*a/n:5.1f}%  official {100*b/n:5.1f}%  same outcome {g}/{n}")
if tot[3]:
    a, b, g, n = tot
    print(f"{'all':24s} episodes {n:4d}  yours {100*a/n:5.1f}%  official {100*b/n:5.1f}%  same outcome {g}/{n}")
else:
    print("no episodes in common with the published run")
