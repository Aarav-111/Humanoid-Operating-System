"""Compare your rerun with the published run, episode by episode, and show how much of it your rerun covers.

  python compare_results.py MY_RUN_OUT_DIR
  python compare_results.py MY_RUN_OUT_DIR --suites libero_goal --sets sem --episodes 0-9
  python compare_results.py MY_RUN_OUT_DIR --keys libero_goal_lan-3,libero_goal_lan-4

MY_RUN_OUT_DIR holds tasks/SUITE-TASK.jsonl files, one line per episode with suite, task, episode and success.
Only the episodes that are in both runs are compared.

Give the scope you meant to run (--suites, --sets, --keys, --episodes) and the script says whether any of it is
missing. Without --suites, --sets or --keys, only the cells your run touches are expected, each with all 10 tasks.
Without --episodes, all 50 setups of each task are expected.
The last lines give the coverage of the full grid: 20 cells, 200 tasks, 10,000 episodes.
"""
import argparse, collections, glob, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
OFFICIAL = os.path.join(os.path.dirname(HERE), "results", "official_eval.jsonl")
SETS = {"obj": "object", "pos": "swap", "sem": "lan", "task": "task", "env": "env"}
SUITES = ["libero_goal", "libero_spatial", "libero_10", "libero_object"]


def setups(text):
    """'0-9,20' -> {0, ..., 9, 20}"""
    out = set()
    for part in text.split(","):
        a, _, b = part.strip().partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def names(text, allowed, what, ap):
    got = [x.strip() for x in text.split(",") if x.strip()]
    bad = [x for x in got if x not in allowed]
    if bad or not got:
        ap.error(f"unknown {what}: {', '.join(bad) or '(empty)'}")
    return got


ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("run", help="your run's output folder")
ap.add_argument("--suites", help="scope: comma separated, from " + ", ".join(SUITES))
ap.add_argument("--sets", help="scope: comma separated, from " + ", ".join(SETS))
ap.add_argument("--keys", help="scope: only these tasks (suite-task, comma separated)")
ap.add_argument("--episodes", help="scope: setups per task, e.g. 0-9 (default: 0-49)")
a = ap.parse_args()

off = {}
for line in open(OFFICIAL):
    r = json.loads(line)
    off[(r["suite"], r["task"], r["episode"])] = bool(r["success"])
mine, bad, twice, changed, unknown = {}, 0, 0, 0, set()
for f in sorted(glob.glob(os.path.join(a.run, "tasks", "*.jsonl"))):
    for line in open(f):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            k, s = (r["suite"], r["task"], r["episode"]), bool(r["success"])
        except Exception:
            bad += 1
            continue
        if k not in off:
            unknown.add(k)
            continue
        if k in mine:
            twice += 1
            changed += mine[k] != s
        mine[k] = s        # the last line of an episode counts

# the scope: which published episodes this rerun should hold
try:
    eps = setups(a.episodes) if a.episodes else set(range(50))
except ValueError:
    ap.error(f"cannot read --episodes {a.episodes}")
if not eps or not eps <= set(range(50)):
    ap.error("--episodes must be within 0-49")
all_tasks = {(su, t) for su, t, _ in off}
if a.keys:
    if a.suites or a.sets:
        ap.error("give --keys, or --suites and --sets, not both")
    byname = {f"{su}-{t}": (su, t) for su, t in all_tasks}
    tasks = {byname[k] for k in names(a.keys, byname, "task", ap)}
elif a.suites or a.sets:
    su = names(a.suites, SUITES, "suite", ap) if a.suites else SUITES
    st = names(a.sets, SETS, "set", ap) if a.sets else list(SETS)
    cells_in = {f"{x}_{SETS[y]}" for x in su for y in st}
    tasks = {k for k in all_tasks if k[0] in cells_in}
else:
    touched = {k[0] for k in mine}
    tasks = {k for k in all_tasks if k[0] in touched}
given = any((a.keys, a.suites, a.sets, a.episodes))
want = {k for k in off if k[:2] in tasks and k[2] in eps}
both = {k: s for k, s in mine.items() if k in want}
outside = len(mine) - len(both)

if not both:
    print("no episodes in common with the published run" + (" in this scope" if given else ""))

cells = collections.defaultdict(lambda: [0, 0, 0, 0])   # mine ok, published ok, agree, n
for k, s in both.items():
    c = cells[k[0]]
    c[0] += s; c[1] += off[k]; c[2] += (s == off[k]); c[3] += 1
for su, (x, y, g, n) in sorted(cells.items()):
    print(f"{su:24s} episodes {n:4d}  yours {100*x/n:5.1f}%  official {100*y/n:5.1f}%  same outcome {g}/{n}")
if both:
    x, y, g, n = [sum(c[i] for c in cells.values()) for i in range(4)]
    print(f"{'all':24s} episodes {n:4d}  yours {100*x/n:5.1f}%  official {100*y/n:5.1f}%  same outcome {g}/{n}")


def cover(name, have, full):
    def part(i):
        return f"{len({k[:i] for k in have})}/{len({k[:i] for k in full})}"
    print(f"{name:24s} episodes {part(3)}  tasks {part(2)}  cells {part(1)}")


print("\nCoverage (a task or cell counts once any of its episodes is matched)")
if want:
    cover("scope you gave" if given else "cells you ran", both, want)
    miss = want - set(both)
    if miss:
        print(f"PARTIAL: {len(miss)} of the {len(want)} expected episodes are missing. The rates above cover only the matched ones.")
        per = collections.Counter(k[:2] for k in miss)
        for (su, t), n in sorted(per.items())[:20]:
            print(f"  {su}-{t}: {n} missing")
        if len(per) > 20:
            print(f"  and {len(per) - 20} more tasks")
        if not given:
            print("  If you meant to run less, give the scope, e.g. --episodes 0-9.")
    else:
        print("COMPLETE: every expected episode of this scope is there.")
cover("full grid", both, off)
print("This is a full rerun." if len(both) == len(off) else
      "This is not a full rerun: do not read the rates above as a LIBERO-PRO Total.")
if twice:
    print(f"Note: repeated lines: {twice}, with a different outcome: {changed}. The last line of an episode counts.")
if outside:
    print(f"Note: episodes left out because they are outside the scope: {outside}.")
if unknown:
    print(f"Note: episodes left out because they are not in the published run: {len(unknown)}.")
if bad:
    print(f"Note: lines that could not be read: {bad}.")
