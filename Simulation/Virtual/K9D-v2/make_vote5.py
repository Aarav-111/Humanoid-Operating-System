"""Majority vote over five plans per cell: v2, two samples of prompt v3 and two of prompt v4. Two plans agree when they
have the same steps with the same kinds and every argument pair shares a segment. The biggest group of agreeing
plans wins; a tie goes to the group with the newest prompt in it. The plan used is that group's newest member."""
import json, glob
from make_vote import load, equiv
v2 = json.load(open("plans_final_all.json"))
srcs = [("v4a", load("plans_v4a")), ("v4b", load("plans_v4b")), ("v3a", load("plans_v3a")), ("v3b", load("plans_v3b")), ("v2", v2)]
rank = {"v4a": 3, "v4b": 3, "v3a": 2, "v3b": 2, "v2": 1}
out, changed = {}, []
old = json.load(open("plans_vote.json"))
for k in sorted(v2):
    cands = [(n, P[k]) for n, P in srcs if k in P and P[k] and not P[k].get("errors")]
    groups = []
    for n, p in cands:
        for g in groups:
            if equiv(g[0][1], p):
                g.append((n, p))
                break
        else:
            groups.append([(n, p)])
    if not groups:
        out[k] = dict(v2[k], source="v2")
        continue
    best = max(groups, key=lambda g: (len(g), max(rank[n] for n, _ in g)))
    n, p = max(best, key=lambda x: rank[x[0]])
    out[k] = dict(p, source=n, votes=len(best))
    if not equiv(old.get(k), p):
        changed.append(f"{k}({n},{len(best)}/5)")
json.dump(out, open("plans_vote5.json", "w"), indent=1)
print(len(out), "cells;", len(changed), "change from plans_vote.json:")
print("\n".join(changed))
