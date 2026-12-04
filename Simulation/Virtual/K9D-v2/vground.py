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
                if ok and os.environ.get("K9D_REF_SIZE", "1") != "0":
                    # v2 (general): a thing a hand picks up is not as big as a cabinet's side. A planner's extra mark on
                    # a fixture part behind the thing (1610 points, 18 cm across) outweighed the bowl's own 615 points
                    # and the bowl was looked for on the cabinet: the grasp stopped short twice (seen)
                    lim = (0.16 if any(w in k for w in ("bowl", "ramekin", "mug", "cup", "can", "jar", "bottle", "moka", "fruit"))
                           else 0.30)
                    ok = ex[1] <= lim
                return len(Q) * (1.0 if ok else 0.15)
            idx = idx[comp == max(ids, key=fit)]
        elif len(idx) > 10 and os.environ.get("K9D_REF_STRAY", "1") != "0":
            # v2 (general): a fixture or container is one body too; a smaller piece of its marks lying well apart from
            # that body (8 cm or more) is a slip of the planner's (seen: a basket given a mark 25 cm away, on another
            # object; its rectangle then ran 46 cm long, the pudding was let go beside the basket)
            pairs = cKDTree(P[idx]).query_pairs(0.012, output_type="ndarray")
            comp = vscene._components(len(idx), pairs)
            ids, cnt = np.unique(comp, return_counts=True)
            if (len(ids) > 1 and os.environ.get("K9D_REF_FLAT_DROP", "1") != "0"
                    and any(w in e["kind"].lower() for w in ("drawer", "cabinet", "door", "compartment", "shelf"))):
                # v2 (general; fix 29, 3 Dec): a drawer or cabinet stands up from the table; a piece of its marks that lies flat on
                # the table (under 2 cm tall, its top within 3 cm of the table) is something else the planner marked by
                # mistake. Seen: a drawer's marks held a plate lying in front of the cabinet, 790 points against the
                # cabinet's 253; the plate was taken for the drawer's body and its rim "pulled" as a low handle)
                tz_ = float(Z["table_z"])
                flat_ = {int(i) for i in ids
                         if float(np.ptp(P[idx[comp == i], 2])) < 0.02 and float(P[idx[comp == i], 2].max()) < tz_ + 0.03}
                if flat_ and len(flat_) < len(ids):
                    keep_ = ~np.isin(comp, list(flat_))
                    idx, comp = idx[keep_], comp[keep_]
                    ids, cnt = np.unique(comp, return_counts=True)
            if len(ids) > 1:
                main = ids[np.argmax(cnt)]
                Mtree = cKDTree(P[idx[comp == main]])
                keep = np.zeros(len(idx), bool)
                for i, c_ in zip(ids, cnt):
                    sel = comp == i
                    if i == main or c_ >= 0.4 * cnt.max() or float(Mtree.query(P[idx[sel]], k=1)[0].min()) < 0.08:
                        keep |= sel
                idx = idx[keep]
        refs[name] = dict(kind=e["kind"], P=P[idx], L=L[idx], marks=e["marks"])
    if os.environ.get("K9D_GROUND_CTX", "1") != "0":
        # v2 (general): a part of a fixture (a burner, a knob, a door) is small and alike its neighbours: its own shape
        # fits several places about equally (seen: a stove's burner fit 0.46-0.49 wherever it was tried, and the pot
        # was set down 20 cm off the stove). Keep what stands around it in the first frame - the pieces it touches,
        # not the movable things of the plan - to find it by its surroundings when its own shape is not enough
        mov_marks = set()
        for nm_, e_ in plan["entities"].items():
            if any(k in e_["kind"] for k in movable):
                mov_marks.update(e_["marks"])
        tree_all = cKDTree(P)
        for name, r in refs.items():
            if any(k in r["kind"] for k in movable):
                continue
            own = set(np.where(np.isin(lab, r["marks"]))[0].tolist())
            near = tree_all.query_ball_point(r["P"], 0.03)
            segs = {int(lab[i]) for l_ in near for i in l_ if lab[i] > 0} - set(r["marks"]) - mov_marks
            cand = np.where(np.isin(lab, list(segs)))[0] if segs else np.zeros(0, int)
            if len(cand):
                d_, _ = cKDTree(r["P"]).query(P[cand], k=1)
                cand = cand[(d_ < 0.12) & ~np.isin(cand, list(own))]
            if len(cand) >= 30:
                r["ctxP"], r["ctxL"] = P[cand], L[cand]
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
        bkey = None
        grid = np.arange(-search, search + 1e-9, 0.02)
        tie_near = os.environ.get("K9D_GROUND_TIE_NEAR", "1") != "0"
        for a in angs:
            Ra = _rot(Rs, c, a) if a else Rs
            for dx in grid:
                for dy in grid:
                    sc_ = _score(tree, Lw, Ra, LRs, np.array([dx, dy, 0.0]), rad=0.012)
                    # v2 (general): of equally good fits, the one that moves it least (no shift, no turn first). The
                    # first one met in the search won before: -180 deg and -10 cm for a small drawer handle that fits
                    # equally well wherever another handle of the cabinet is (seen: the wrong drawer was pulled)
                    key = (sc_, -(abs(dx) + abs(dy) + 0.05 * abs(a))) if tie_near else (sc_, 0.0)
                    if bkey is None or key > bkey:
                        bkey = key
                        best = (sc_, np.array([dx, dy, 0.0]), a)
        wide = float(os.environ.get("K9D_GROUND_WIDE", "0.22"))
        if (best[1] is not None and wide > search and any(k_ in r["kind"] for k_ in MOVABLE)
                and best[0] / max(1, len(Rs)) < float(os.environ.get("K9D_GROUND_WIDE_FIT", "0.7"))):   # (fix 38: was 0.6)
            # v2 (general): a movable thing that fits poorly where it stood in practice may stand farther off this time
            # (seen: a ramekin standing where the bowl stood in practice took the bowl's place at fit 0.45; both black
            # bowls stood 10-14 cm away, outside the search). Look wider; of near-equal fits the nearest wins
            # v2 (general; fix 38, 3 Dec): a fit under 0.7 where it stood (was 0.6) sends the search wider, and a fit there
            # better by 0.10 of its points (was 0.15) wins. Seen: the ramekin, standing where the planner's bowl had
            # leaned on it in the first frame, fit that bowl's shape 0.60-0.66 and was picked up instead of the bowl
            # (0.77-0.80 farther off), in 8 of 20 dev layouts and in half the stopped official run's episodes of that
            # task. Paired: that task on 20 seeds 12 -> 17 (gained 5, lost 0); 10_swap-1 x 5 and the book tasks x 20
            # (the other things that ever fit 0.55-0.7) unchanged
            wmargin_ = float(os.environ.get("K9D_GROUND_WIDE_MARGIN", "0.10"))   # how much better a far fit must be
            loW, hiW = R.min(0) - [wide + 0.02, wide + 0.02, 0.05], R.max(0) + [wide + 0.02, wide + 0.02, 0.05]
            winW = np.where(np.all(P > loW, axis=1) & np.all(P < hiW, axis=1))[0]
            if len(winW) >= 3:
                treeW, LwW = cKDTree(P[winW]), L[winW]
                gridW = np.arange(-wide, wide + 1e-9, 0.02)
                cand = []
                for a_ in angs:
                    Ra = _rot(Rs, c, a_) if a_ else Rs
                    for dx in gridW:
                        for dy in gridW:
                            sc_ = _score(treeW, LwW, Ra, LRs, np.array([dx, dy, 0.0]), rad=0.012)
                            cand.append((sc_, dx, dy, a_))
                if os.environ.get("K9D_GROUND_TALLER", "1") != "0":
                    # v2 (general): a fit counts only where nothing much taller stands on the shape's own footprint:
                    # a small box's shape also "fits" the lower part of a milk carton (seen: 0.60 there against 0.40
                    # where the box really stood, 4 cm from the first frame; the carton was taken for the box)
                    Pw_ = P[winW]
                    t2 = cKDTree(Pw_[:, :2])
                    top_ref = float(np.percentile(Rs[:, 2], 98))

                    def taller(cd):
                        Ra_ = (_rot(Rs, c, cd[3]) if cd[3] else Rs) + np.array([cd[1], cd[2], 0.0])
                        idx_ = t2.query_ball_point(Ra_[:, :2], 0.008)
                        hit = {i for l_ in idx_ for i in l_}
                        if not hit:
                            return False
                        z_ = Pw_[list(hit), 2]
                        return float(np.mean(z_ > top_ref + 0.025)) > 0.2
                    cand.sort(key=lambda cd: -cd[0])
                    keep_, checked = [], 0
                    for cd in cand:
                        if cd[0] <= best[0] + wmargin_ * len(Rs) or checked > 60:
                            break
                        checked += 1
                        if not taller(cd):
                            keep_.append(cd)
                    if not keep_ and log and cand and cand[0][0] > best[0] + wmargin_ * len(Rs):
                        log(f"  ground {name}: the better fits farther off lie on something taller than it: kept where it stood")
                    cand = keep_ or [(best[0], 0.0, 0.0, best[2])]
                topW = max(cd[0] for cd in cand)
                if log and topW <= best[0] + wmargin_ * len(Rs) and topW > best[0] + 0.05 * len(Rs):
                    log(f"  ground {name}: fits {best[0] / max(1, len(Rs)):.2f} where it stood in practice, "
                        f"{topW / max(1, len(Rs)):.2f} at best farther off: not clearly better, kept")
                if topW > best[0] + wmargin_ * len(Rs):
                    near_ = [cd for cd in cand if cd[0] >= 0.9 * topW]
                    sc_, dx, dy, a_ = min(near_, key=lambda cd: np.hypot(cd[1], cd[2]))
                    if log:
                        log(f"  ground {name}: fits only {best[0] / max(1, len(Rs)):.2f} where it stood in practice; "
                            f"{sc_ / max(1, len(Rs)):.2f} at ({dx * 100:.0f},{dy * 100:.0f}) cm from there")
                    best = (sc_, np.array([dx, dy, 0.0]), a_)
                    win, tree, Lw = winW, treeW, LwW
        if (best[1] is not None and "ctxP" in r and os.environ.get("K9D_GROUND_CTX", "1") != "0"
                and best[0] / max(1, len(Rs)) < float(os.environ.get("K9D_GROUND_CTX_FIT", "0.6"))):
            # its own shape fits poorly anywhere near: find it by its surroundings too (see reference), looking a
            # little wider; the shift that fits the part and its surroundings best together
            ctxP, ctxL = r["ctxP"], r["ctxL"]
            rsc = np.random.RandomState(1)
            kc = rsc.choice(len(ctxP), min(len(ctxP), 500), replace=False)
            Aug, LAug = np.vstack([Rs, ctxP[kc]]), np.vstack([LRs, ctxL[kc]])
            wide_c = max(search, float(os.environ.get("K9D_GROUND_CTX_WIDE", "0.14")))
            loC, hiC = Aug.min(0) - [wide_c + 0.02, wide_c + 0.02, 0.05], Aug.max(0) + [wide_c + 0.02, wide_c + 0.02, 0.05]
            winC = np.where(np.all(P > loC, axis=1) & np.all(P < hiC, axis=1))[0]
            if len(winC) >= 3:
                treeC, LwC = cKDTree(P[winC]), L[winC]
                gridC = np.arange(-wide_c, wide_c + 1e-9, 0.02)
                bestC, bkC = None, None
                for dx in gridC:
                    for dy in gridC:
                        scc = _score(treeC, LwC, Aug, LAug, np.array([dx, dy, 0.0]), rad=0.012)
                        kk_ = (scc, -(abs(dx) + abs(dy)))
                        if bkC is None or kk_ > bkC:
                            bkC, bestC = kk_, (scc, np.array([dx, dy, 0.0]))
                at_best = _score(treeC, LwC, Aug, LAug, best[1], rad=0.012)
                if bestC is not None and bestC[0] > at_best + 0.1 * len(Aug):
                    if log:
                        log(f"  ground {name}: its own shape fits {best[0] / max(1, len(Rs)):.2f} at best; with what stands "
                            f"around it {bestC[0] / len(Aug):.2f} at ({bestC[1][0] * 100:.0f},{bestC[1][1] * 100:.0f}) cm "
                            f"(there {at_best / len(Aug):.2f})")
                    best = (_score(treeC, LwC, Rs, LRs, bestC[1], rad=0.012), bestC[1], 0.0)
                    win, tree, Lw = winC, treeC, LwC
        s0, t, a = best
        if t is None:
            continue
        # refine translation (and height, and a little turn) finely
        for step in (0.008, 0.004, 0.002):
            for _ in range(2):
                cands = [(t + np.array([i * step, j * step, kk * step]), a + da) for i in (-1, 0, 1) for j in (-1, 0, 1)
                         for kk in (-1, 0, 1) for da in ((0.0,) if not small or round_ else (-0.12, 0.0, 0.12))]
                scs = [_score(tree, Lw, _rot(Rs, c, aa) if aa else Rs, LRs, q) for q, aa in cands]
                if os.environ.get("K9D_GROUND_TIE_NEAR", "1") != "0":
                    # (ties: stay where it is rather than drift to the first candidate looked at)
                    t0_, a0_ = t, a
                    kb = max(range(len(cands)), key=lambda q_: (scs[q_], -float(np.abs(cands[q_][0] - t0_).sum()) - 0.05 * abs(cands[q_][1] - a0_)))
                    t, a = cands[kb]
                else:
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
        ks_, ns_ = np.unique(labs[hit], return_counts=True) if len(hit) else (np.zeros(0, int), np.zeros(0, int))
        main_k = int(ks_[np.argmax(np.where(ks_ > 0, ns_, -1))]) if len(ks_) and (ks_ > 0).any() else None
        for k in np.unique(labs[hit]):
            if k <= 0:
                continue
            seg = np.where(labs == k)[0]
            frac = np.isin(seg, hit).mean()
            if os.environ.get("K9D_DEBUG_GROUND") and fits[name][0] < 0.6:
                print(f"    (ground seg) {name} fit {fits[name][0]:.2f}: seg {k} n={len(seg)} hits {int(np.isin(seg, hit).sum())} "
                      f"frac {frac:.2f} main {k == main_k} ext {np.round(np.ptp(P[seg], axis=0), 3).tolist()} "
                      f"ref ext {np.round(np.ptp(aligned[name], axis=0), 3).tolist()}", flush=True)
            if frac > 0.5:                       # the rest of a mostly-matched segment, but only near the entity's shape
                dseg, _ = cKDTree(aligned[name]).query(P[seg], k=1, distance_upper_bound=0.02)
                near_ = np.isfinite(dseg)
                if (os.environ.get("K9D_GROW_TOP", "1") != "0" and near_.any()
                        and any(k_ in refs[name]["kind"] for k_ in MOVABLE)):
                    # v2 (general): a rigid thing is no taller here than it was in practice: what rises more than
                    # 8 mm above its own shape right there belongs to something standing against it (seen: the wall of
                    # a bowl beside a plate, taken into the plate)
                    A2 = aligned[name]
                    nb = cKDTree(A2[:, :2]).query_ball_point(P[seg[near_], :2], 0.015)
                    ztop = np.array([A2[i, 2].max() if len(i) else -9.0 for i in nb])
                    ok_ = P[seg[near_], 2] <= ztop + 0.008
                    ok_ |= ztop < -1.0                                  # (nothing of its shape right there: keep as before)
                    idn = np.where(near_)[0]
                    near_[idn[~ok_]] = False
                sel.update(seg[near_].tolist())
            elif (os.environ.get("K9D_GROUND_SEG_FILL", "1") != "0" and frac >= 0.15 and k == main_k
                  and fits[name][0] < float(os.environ.get("K9D_GROUND_SEG_FILL_FIT", "0.6"))
                  and any(k_ in refs[name]["kind"] for k_ in MOVABLE)):
                # v2 (general): its shape from the planner's frame fits only in part here (the thing stands elsewhere,
                # seen from another side: fit 0.42, 132 of a can's ~700 voxels - a 2.4 cm sliver of its side; the grasp
                # was planned 2.7 cm off its middle and the fingers landed on its top, twice). A segment of the fresh
                # view that holds part of it and is no bigger than the thing itself IS the thing: all of it
                ext_s, ext_r = np.ptp(P[seg], axis=0), np.ptp(aligned[name], axis=0)
                big_ = max(float(ext_r[0]), float(ext_r[1]), float(refs[name].get("size", 0.0) or 0.0))
                if os.environ.get("K9D_DEBUG_GROUND"):
                    print(f"    (ground fill) {name}: seg {k} n={len(seg)} frac {frac:.2f} ext {np.round(ext_s, 3).tolist()} "
                          f"ref ext {np.round(ext_r, 3).tolist()} fit {fits[name][0]:.2f}", flush=True)
                if (max(float(ext_s[0]), float(ext_s[1])) <= big_ + 0.03 and float(ext_s[2]) <= float(ext_r[2]) + 0.02
                        and len(seg) <= 6 * max(1, len(aligned[name]))):
                    sel.update(seg.tolist())
                    if log:
                        log(f"  ground {name}: its shape fits only {fits[name][0]:.2f}; the fresh view's segment holding "
                            f"{100 * frac:.0f}% of it is its size: all {len(seg)} of its voxels taken")
            elif frac < 0.15:
                sel.difference_update(seg.tolist())
        final[name] = sel
    if os.environ.get("K9D_GROUND_GROW", "1") != "0":
        # v2 (general): a movable thing whose planner-frame shape fits only in part here (fit < 0.6: it stands
        # elsewhere, turned, its other side shows other colours) gets the fresh view's segments that touch what was
        # matched, while the whole stays no bigger than the thing (seen: a can's matched part was a 2.4 cm sliver of its
        # side, its own segment; the rest of the can lay in neighbouring segments of other colours, the grasp was
        # planned 2.7 cm off its middle and the fingers landed on its top, twice)
        claimed = {}
        for o_, sel_ in final.items():
            for v in sel_:
                claimed.setdefault(v, set()).add(o_)
        for name in list(final):
            if (fits.get(name, (1.0,))[0] >= float(os.environ.get("K9D_GROUND_GROW_FIT", "0.7"))
                    or not any(k_ in refs[name]["kind"] for k_ in MOVABLE) or len(final[name]) < 20):
                continue
            cur_ = np.array(sorted(final[name]), int)
            ext_r = np.ptp(aligned[name], axis=0)
            lim_xy, lim_z = float(max(ext_r[0], ext_r[1])) + 0.015, float(ext_r[2]) + 0.015
            tree_c = cKDTree(P[cur_])
            cand = {}
            for k in np.unique(labs):
                if k <= 0:
                    continue
                seg = np.where(labs == k)[0]
                if np.isin(seg, cur_).mean() > 0.5 or len(seg) > 6 * max(1, len(aligned[name])):
                    continue
                if np.mean([bool(claimed.get(v, set()) - {name}) for v in seg]) > 0.3:
                    continue                                   # mostly another entity's
                dd_, _ = tree_c.query(P[seg], k=1, distance_upper_bound=0.01)
                n_adj = int(np.isfinite(dd_).sum())
                if n_adj >= 3:
                    cand[int(k)] = (n_adj, seg)
            added = []
            for k, (n_adj, seg) in sorted(cand.items(), key=lambda kv: -kv[1][0]):
                U = np.vstack([P[cur_], P[seg]])
                e_u = np.ptp(U, axis=0)
                if max(float(e_u[0]), float(e_u[1])) <= lim_xy and float(e_u[2]) <= lim_z:
                    cur_ = np.unique(np.concatenate([cur_, seg]))
                    added.append((k, len(seg)))
            if os.environ.get("K9D_DEBUG_GROUND"):
                A_ = aligned[name]
                dA, _ = cKDTree(A_[:, :2]).query(P[:, :2], k=1, distance_upper_bound=0.01)
                inA = np.where(np.isfinite(dA) & (P[:, 2] > A_[:, 2].min() - 0.01) & (P[:, 2] < A_[:, 2].max() + 0.01))[0]
                lk, lc = np.unique(labs[inA], return_counts=True) if len(inA) else ([], [])
                own_ = {int(k): sorted({o_ for v in np.where(labs == k)[0][:200] for o_ in claimed.get(v, ())}) for k in lk}
                print(f"    (ground grow) {name}: {len(inA)} scene points inside its aligned shape's outline, labels "
                      f"{list(zip([int(x) for x in lk], [int(x) for x in lc]))}, claimed by {own_}; aligned centre "
                      f"{np.round(A_.mean(0), 3).tolist()} matched centre {np.round(P[cur_].mean(0), 3).tolist()}", flush=True)
                print(f"    (ground grow) {name} fit {fits[name][0]:.2f}: {len(final[name])} voxels, candidates "
                      f"{[(k, v[0], len(v[1])) for k, v in cand.items()]}, added {added}", flush=True)
            if added:
                if log:
                    log(f"  ground {name}: its shape fits only {fits[name][0]:.2f}; {len(added)} touching segment(s) of the "
                        f"fresh view added ({len(final[name])} -> {len(cur_)} voxels, within its size)")
                final[name] = set(cur_.tolist())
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
        if name in aligned:
            # v2: how big the thing was in the planner's frame, and how well it fitted here (a later, nearer look may
            # complete a thing seen only in part now: see VSkills.grow_entity)
            ents[name].ref_ext = np.ptp(aligned[name], axis=0)
            ents[name].fit = float(fits.get(name, (1.0,))[0])
        if log:
            f = fits.get(name, (0, np.zeros(3), 0))
            log(f"  ground {name} ({r['kind']}): fit {f[0]:.2f} shift ({f[1][0]*100:.1f},{f[1][1]*100:.1f}) cm rot {np.degrees(f[2]):.0f} -> {len(idx)} voxels")
    return ents
