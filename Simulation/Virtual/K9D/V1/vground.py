"""Finding the planner's entities again in a new setup of the same task, from the cameras only: each entity's
practice-view points (shape and colour) are slid over the new view to where they fit best, then grown to whole segments."""
import os
import numpy as np
from scipy.spatial import cKDTree
import vscene
from vskills import Entity


def reference(practice_npz, plan):
    Z = np.load(practice_npz)
    P, C, lab = Z["P"], Z["C"], Z["lab"]
    L = vscene.lab(C)
    refs = {}
    movable = ("bowl", "plate", "mug", "cup", "ramekin", "bottle", "can", "box", "carton", "jar", "book", "moka", "pan",
               "fruit", "other_object")
    for name, e in plan["entities"].items():
        m = np.isin(lab, e["marks"])
        if m.sum() < 3:
            continue
        idx = np.where(m)[0]
        if any(k in e["kind"] for k in movable) and len(idx) > 10:
            # one movable thing is one connected piece: keep the piece that fits its kind best, drop the others
            pairs = cKDTree(P[idx]).query_pairs(0.012, output_type="ndarray")
            comp = vscene._components(len(idx), pairs)
            ids, cnt = np.unique(comp, return_counts=True)
            tz = float(Z["table_z"])

            def fit(i):
                Q = P[idx[comp == i]]
                ex = np.sort(np.ptp(Q[:, :2], axis=0))
                top = Q[:, 2].max() - tz
                k = e["kind"]
                ok = True
                if any(w in k for w in ("bowl", "ramekin", "mug", "cup", "can", "jar")):
                    ok = ex[1] < 1.35 * ex[0] + 0.01 and top > 0.03
                elif "plate" in k:
                    ok = ex[1] < 1.35 * ex[0] + 0.01 and ex[1] > 0.1
                elif "bottle" in k or "moka" in k:
                    ok = top > 0.08
                return len(Q) * (1.0 if ok else 0.15)
            idx = idx[comp == max(ids, key=fit)]
        refs[name] = dict(kind=e["kind"], P=P[idx], L=L[idx], marks=e["marks"])
    return refs


MOVABLE = ("bowl", "plate", "mug", "cup", "ramekin", "bottle", "can", "box", "carton", "jar", "book", "moka", "pan", "fruit")


def _find_by_look(sc, L, r, others):
    """An object whose practice shape fits nowhere (it may stand differently this time): the free-standing piece of
    the new view, apart from everything the other entities belong to, closest to it in colour and size."""
    P = sc.P
    keep = P[:, 2] > sc.table_z + 0.005
    taken = np.concatenate([o for o in others if len(o)]) if any(len(o) for o in others) else np.zeros(0, int)
    pairs = cKDTree(P).query_pairs(0.012, output_type="ndarray")
    comp = vscene._components(len(P), pairs)
    if len(taken):
        keep &= ~np.isin(comp, np.unique(comp[taken]))       # whole pieces another entity is part of
    Lr = np.median(r["L"], axis=0)
    er = np.sort(np.ptp(r["P"], axis=0))
    best = None
    for k in np.unique(comp[keep]):
        sel = np.where((comp == k) & keep)[0]
        if len(sel) < 40:
            continue
        ec = np.sort(np.ptp(P[sel], axis=0))
        dcol = float(np.linalg.norm((np.median(L[sel], axis=0) - Lr) * [0.4, 1, 1]))
        ratio = float(max(ec[2] / max(er[2], 1e-3), er[2] / max(ec[2], 1e-3)))
        if os.environ.get("K9D_DEBUG_LOOK"):
            print(f"    look-alike candidate n={len(sel)} centre {np.round(P[sel].mean(0), 3)} ext {np.round(ec, 3)} vs {np.round(er, 3)} dcol {dcol:.1f} ratio {ratio:.2f} Lab {np.round(np.median(L[sel], axis=0), 1)} vs {np.round(Lr, 1)}")
        if dcol > 25 or ratio > 1.8:
            continue
        key = dcol + 40 * np.log(ratio)
        if best is None or key < best[0]:
            best = (key, sel)
    return None if best is None else best[1]


def fix_parts(ents, steps, sc, refs, log=None):
    """The thing to put into a holder's compartment cannot be a piece of that same holder (a planner slip): then
    take the free-standing object that looks most like what the planner pointed at."""
    P = sc.P
    if not len(P):
        return ents
    L = vscene.lab(sc.C)
    tree = cKDTree(P)
    pairs = tree.query_pairs(0.012, output_type="ndarray")
    comp = vscene._components(len(P), pairs)
    for j, st in enumerate(steps[:-1]):
        nx = steps[j + 1]
        if st[0] != "pick" or nx[0] != "place_in" or len(nx) < 2 or "compartment" not in refs.get(nx[1], {}).get("kind", ""):
            continue
        a, b = st[1], nx[1]
        if a not in ents or b not in ents or a not in refs:
            continue
        da, ia = tree.query(ents[a].P, k=1, distance_upper_bound=0.006)
        db, ib = tree.query(ents[b].P, k=1, distance_upper_bound=0.006)
        ca, cb = comp[ia[np.isfinite(da)]], comp[ib[np.isfinite(db)]]
        if not len(ca) or not len(cb):
            continue
        ka = int(np.bincount(ca).argmax())
        if ka in set(cb.tolist()) and np.sum(comp == ka) > 2.5 * len(ents[a].P):
            alt = _find_by_look(sc, L, refs[a], [np.where(comp == ka)[0]] + [np.array([], int)])
            if alt is not None:
                ents[a] = Entity(a, refs[a]["kind"], P[alt], C=sc.C[alt])
                if log:
                    log(f"  {a} is a piece of the holder {b} goes in: taking the free object that looks like it ({len(alt)} voxels)")
    return ents


def _score(tree, Lt, R, LR, t, rad=0.008, dcol=22.0):
    d, j = tree.query(R + t, k=1, distance_upper_bound=rad)
    ok = np.isfinite(d)
    if not ok.any():
        return 0.0
    dc = np.linalg.norm((Lt[j[ok]] - LR[ok]) * [0.4, 1, 1], axis=1)
    return float((dc < dcol).sum())


def _rot(R, c, a):
    ca, sa = np.cos(a), np.sin(a)
    Q = R.copy()
    Q[:, :2] = (R[:, :2] - c) @ np.array([[ca, sa], [-sa, ca]]) + c
    return Q


def transfer(refs, sc, search=0.08, log=None):
    """Entities (points in the new scene) for every reference entity."""
    P = sc.P
    L = vscene.lab(sc.C)
    out, fits, aligned = {}, {}, {}
    claim = {}
    for name, r in refs.items():
        R, LR = r["P"], r["L"]
        rs = np.random.RandomState(0)
        k = rs.choice(len(R), min(len(R), 350), replace=False)
        Rs, LRs = R[k], LR[k]
        lo, hi = R.min(0) - [search + 0.02, search + 0.02, 0.05], R.max(0) + [search + 0.02, search + 0.02, 0.05]
        win = np.where(np.all(P > lo, axis=1) & np.all(P < hi, axis=1))[0]
        if len(win) < 3:
            continue
        tree = cKDTree(P[win])
        Lw = L[win]
        c = R[:, :2].mean(0)
        ext = np.ptp(R[:, :2], axis=0)
        small = len(R) < 900 and ext.max() < 0.2
        round_ = ext.max() < 1.25 * ext.min()                       # turning a round thing changes nothing
        angs = np.radians(np.arange(-180, 180, 30)) if small and not round_ else [0.0]
        best = (-1, None, 0.0)
        grid = np.arange(-search, search + 1e-9, 0.02)
        for a in angs:
            Ra = _rot(Rs, c, a) if a else Rs
            for dx in grid:
                for dy in grid:
                    sc_ = _score(tree, Lw, Ra, LRs, np.array([dx, dy, 0.0]), rad=0.012)
                    if sc_ > best[0]:
                        best = (sc_, np.array([dx, dy, 0.0]), a)
        s0, t, a = best
        if t is None:
            continue
        # refine translation (and height, and a little turn) finely
        for step in (0.008, 0.004, 0.002):
            for _ in range(2):
                cands = [(t + np.array([i * step, j * step, kk * step]), a + da) for i in (-1, 0, 1) for j in (-1, 0, 1)
                         for kk in (-1, 0, 1) for da in ((0.0,) if not small or round_ else (-0.12, 0.0, 0.12))]
                scs = [_score(tree, Lw, _rot(Rs, c, aa) if aa else Rs, LRs, q) for q, aa in cands]
                t, a = cands[int(np.argmax(scs))]
        s0 = max(scs)
        Rf = (_rot(R, c, a) if a else R) + t
        d, j = cKDTree(Rf).query(P[win], k=1, distance_upper_bound=0.010)
        ok = np.isfinite(d)
        dc = np.full(len(win), 99.0)
        dc[ok] = np.linalg.norm((Lw[ok] - LR[j[ok]]) * [0.4, 1, 1], axis=1)
        hit = win[ok & (dc < 26.0)]
        fits[name] = (s0 / max(1, len(Rs)), t, a)
        aligned[name] = Rf
        for v in hit:
            claim.setdefault(v, []).append(name)
        out[name] = hit
    # whole segments that are mostly claimed by one entity; contested voxels go to the best-fitting entity
    labs = sc.lab
    final = {}
    for name, hit in out.items():
        sel = set(hit.tolist())
        for k in np.unique(labs[hit]):
            if k <= 0:
                continue
            seg = np.where(labs == k)[0]
            frac = np.isin(seg, hit).mean()
            if frac > 0.5:                       # the rest of a mostly-matched segment, but only near the entity's shape
                dseg, _ = cKDTree(aligned[name]).query(P[seg], k=1, distance_upper_bound=0.02)
                sel.update(seg[np.isfinite(dseg)].tolist())
            elif frac < 0.15:
                sel.difference_update(seg.tolist())
        final[name] = sel
    owner = {}
    for name, sel in final.items():
        for v in sel:
            if v in owner:
                o = owner[v]
                if fits[name][0] > fits[o][0]:
                    owner[v] = name
            else:
                owner[v] = name
    ents = {}
    lost = [n for n in refs if any(k in refs[n]["kind"] for k in MOVABLE) and fits.get(n, (0,))[0] < 0.3]
    for name, r in refs.items():
        idx = np.array([v for v in final.get(name, ()) if owner.get(v) == name], int)
        if name in lost:
            alt = _find_by_look(sc, L, r, [np.array(sorted(final.get(o, ())), int) for o in refs if o not in lost])
            if alt is not None:
                idx = alt
                if log:
                    log(f"  ground {name}: its practice shape is not here; taking the free object that looks like it ({len(idx)} voxels)")
        if len(idx) >= 3:
            Pn = P[idx]
        else:                               # not found: assume it stands where it best fitted
            f = fits.get(name)
            Pn = r["P"] + (f[1] if f else 0)
        ents[name] = Entity(name, r["kind"], Pn, C=sc.C[idx] if len(idx) >= 3 else None)
        if log:
            f = fits.get(name, (0, np.zeros(3), 0))
            log(f"  ground {name} ({r['kind']}): fit {f[0]:.2f} shift ({f[1][0]*100:.1f},{f[1][1]*100:.1f}) cm rot {np.degrees(f[2]):.0f} -> {len(idx)} voxels")
    return ents
