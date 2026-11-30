"""Majority vote over three plans per cell: the v2 plans and two samples of the v3 planner. Two plans agree when
they have the same steps with the same kinds and every argument pair shares a segment. If the two v3 samples agree
with each other but not with v2, the v3 plan is used; otherwise the v2 plan stays (it also wins ties)."""
import json, glob, sys
def load(d):
    P = {}
    for f in glob.glob(d + "/*.json"):
        P.update(json.load(open(f)))
    return P
def steps(p):
    ents = p["entities"]; out = []
    for st in p["steps"]:
        out.append((st[0], [(ents[x]["kind"], set(ents[x]["marks"])) if x in ents else x for x in st[1:]]))
    return out
def equiv(p, q):
    if not p or not q or p.get("errors") or q.get("errors"):
        return False
    s, t = steps(p), steps(q)
    if len(s) != len(t):
        return False
    for (o1, a1), (o2, a2) in zip(s, t):
        if o1 != o2 or len(a1) != len(a2):
            return False
        for x, y in zip(a1, a2):
            if isinstance(x, tuple) != isinstance(y, tuple):
                return False
            if isinstance(x, tuple) and not (x[1] & y[1]):
                return False
            if not isinstance(x, tuple) and x != y:
                return False
    return True
def _main():
    v2 = json.load(open("plans_final_all.json"))
    a, b = load("plans_v3a"), load("plans_v3b")
    out, changed = {}, []
    for k in sorted(v2):
        if equiv(v2[k], a.get(k)) or equiv(v2[k], b.get(k)) or not equiv(a.get(k), b.get(k)):
            out[k] = dict(v2[k], source="v2")
        else:
            out[k] = dict(a[k], source="v3")
            changed.append(k)
    json.dump(out, open("plans_vote.json", "w"), indent=1)
    print(len(out), "cells;", len(changed), "take the v3 plan:", " ".join(changed))


if __name__ == "__main__":
    _main()
