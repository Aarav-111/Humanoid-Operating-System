"""DEVELOPMENT ONLY (dev seeds): score first-frame plans against the simulator's truth saved at capture time
(key.devtruth.json, K9D_DEV_FF_TRUTH). Never used by the planner or the policy.

For each goal predicate, the thing it is about (and the thing it puts it in / on, or the fixture it opens) must be an
entity of the plan whose marks lie on that thing (nearest true object to the marks' 3D middle, within 8 cm).

  python dev_score_plans.py FFDIR PLANS.json [--show]
"""
import os, sys, json, glob, re
import numpy as np

ffdir, plans_file = sys.argv[1], sys.argv[2]
show = "--show" in sys.argv
plans = json.load(open(plans_file))


def owner(name, objs):
    """The object a region or object name belongs to ('red_basket_1_contain_region' -> 'red_basket_1')."""
    best = None
    for o in objs:
        if name == o or name.startswith(o + "_"):
            if best is None or len(o) > len(best):
                best = o
    return best


ok = n = 0
bad = []
for f in sorted(glob.glob(os.path.join(ffdir, "*.devtruth.json"))):
    key = os.path.basename(f)[: -len(".devtruth.json")]
    if key not in plans:
        continue
    tr = json.load(open(f))
    objs = {k: np.array(v) for k, v in tr["objects"].items()}
    Z = np.load(os.path.join(ffdir, key + ".npz"))
    P, lab = Z["P"], Z["lab"]
    p = plans[key]
    ent_obj = {}
    for nm, e in p["entities"].items():
        m = np.isin(lab, e["marks"])
        if m.sum() < 3:
            ent_obj[nm] = None
            continue
        c = P[m].mean(0)
        d = {o: float(np.linalg.norm(c[:2] - x[:2])) for o, x in objs.items()}
        o = min(d, key=d.get)
        ent_obj[nm] = o if d[o] < 0.08 else None
    # the things moved (first argument of in / on): an entity's marks must lie on exactly that thing (8 cm);
    # the place (second argument: a region of a container, surface or fixture): some entity within 15 cm of it.
    # Fixture-only goals (open, close, turnon, ...) are not scored here.
    have = {o for o in ent_obj.values() if o}
    miss = []
    for g in tr["goal"]:
        if g[0].lower() not in ("in", "on") or len(g) < 3:
            continue
        o = owner(g[1], objs)
        if o and o not in have:
            miss.append(o)
        t = owner(g[2], objs)
        if t is not None:
            near = False
            for nm, e in p["entities"].items():
                m = np.isin(lab, e["marks"])
                if m.sum() >= 3 and np.linalg.norm(P[m].mean(0)[:2] - objs[t][:2]) < 0.15:
                    near = True
            if not near:
                miss.append("place:" + t)
    miss = sorted(set(miss))
    n += 1
    if not miss:
        ok += 1
    else:
        bad.append((key, miss, ent_obj))
print(f"plans right (every goal thing is an entity on it): {ok}/{n} = {100 * ok / max(n, 1):.1f}%")
by = {}
for k, miss, eo in bad:
    s = k.split("-")[0].replace("libero_", "")
    by[s] = by.get(s, 0) + 1
print("wrong by suite set:", dict(sorted(by.items())))
if show:
    for k, miss, eo in bad:
        print(" ", k, "missing", miss, "| entities ->", eo)
