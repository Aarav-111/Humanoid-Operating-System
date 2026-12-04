"""K9D-v2 (colour only): the planner's entities (marks in the first frame's pictures) -> the points of those things.

The marks were cut from colour alone in the first frame (rgbmarks). After the hand camera's first look around, both
first-frame pictures have depth (rgbdepth: the hand camera's own stereo; the fixed camera's from the point map). Each
entity's points are the pixels of its marks, lifted to 3D with that depth, then cleaned the same way as in the RGB-D
version (vground.reference: one connected piece for a movable thing, the piece that fits its kind best)."""
import os
import numpy as np
import cv2
from scipy.spatial import cKDTree
import vscene
import rgbstereo as rs

MOVABLE = ("bowl", "plate", "mug", "cup", "ramekin", "bottle", "can", "box", "carton", "jar", "book", "moka", "pan",
           "fruit", "other_object")


def entity_points(e, mks, views, depths, table_z, log=None, name=""):
    """Points of an entity's marks in both first-frame pictures. When the two pictures' marks lead to different
    places (the planner matched a thing in the fixed camera's picture with a different one of the same kind in the hand
    camera's, turned 180 degrees: seen), the fixed camera's marks win: they are what the instruction's words refer to
    and the camera sees the whole scene."""
    per = []
    for mk, v, d in zip(mks, views, depths):
        P_, C_ = _view_points(e, mk, v, d, table_z)
        per.append((P_, C_))
    if len(per) == 2 and len(per[0][0]) >= 20 and len(per[1][0]) >= 20:
        c0, c1 = np.median(per[0][0][:, :2], axis=0), np.median(per[1][0][:, :2], axis=0)
        if np.linalg.norm(c0 - c1) > 0.06:
            if log:
                log(f"  {name}: its marks in the two pictures are {100 * np.linalg.norm(c0 - c1):.0f} cm apart: "
                    f"taking the fixed camera's")
            return per[0]
    if len(per) == 2 and len(per[1][0]) >= 20 and np.isin(mks[0], e["marks"]).sum() >= 15:
        # the hand camera's marks were measured, the fixed camera's not (yet): do the hand camera's points fall on
        # the fixed camera's marks of this entity? If not, they are another thing
        va = views[0]
        Ti = np.linalg.inv(va["T"])
        Q = per[1][0]
        Pc = (Ti[:3, :3] @ Q.T).T + Ti[:3, 3]
        ok = Pc[:, 2] > 0.05
        u = np.round(va["K"][0, 0] * Pc[ok, 0] / Pc[ok, 2] + va["K"][0, 2]).astype(int)
        w = np.round(va["K"][1, 1] * Pc[ok, 1] / Pc[ok, 2] + va["K"][1, 2]).astype(int)
        inb = (u >= 0) & (u < va["W"]) & (w >= 0) & (w < va["H"])
        if va.get("robpx") is not None:              # hidden there by the robot's own arm: says nothing
            idx_ = np.where(inb)[0]
            inb[idx_] = ~va["robpx"][w[idx_], u[idx_]]
        if inb.sum() >= 10:
            mine = cv2.dilate(np.isin(mks[0], e["marks"]).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
            frac = float(mine[w[inb], u[inb]].mean())
            if frac < 0.3:
                if log:
                    log(f"  {name}: the hand camera's marks are another thing ({100 * frac:.0f}% of their points fall on "
                        f"its marks in the fixed camera's picture): not used")
                return per[0]
    P = [p for p, _ in per if len(p)]
    C = [c for p, c in per if len(p)]
    if not P:
        return np.zeros((0, 3)), np.zeros((0, 3))
    return np.vstack(P), np.vstack(C)


def _view_points(e, mk, v, d, table_z):
    P, C = [], []
    for mk, v, d in [(mk, v, d)]:
        if d is None:
            continue
        m = np.isin(mk, e["marks"]) & (d > 0)
        if v.get("rob") is not None:
            m &= ~v["rob"]
        dd = np.where(m, d, 0.0)
        Q, vs, us = rs.backproject_view(v, dd)
        if len(Q):
            keep = Q[:, 2] > table_z + 0.003
            P.append(Q[keep]); C.append(v["rgb"][vs[keep], us[keep]].astype(np.float32) / 255.0)
    if not P:
        return np.zeros((0, 3)), np.zeros((0, 3))
    return np.vstack(P), np.vstack(C)


def reference(plan, mks, views, depths, table_z, log=None):
    """refs in the same form as vground.reference: name -> dict(kind, P, L, marks)."""
    refs = {}
    for name, e in plan["entities"].items():
        P, C = entity_points(e, mks, views, depths, table_z, log=log, name=name)
        if len(P) < 3:
            if log:
                log(f"  {name} ({e['kind']}): no measured points on its marks yet")
            continue
        key = np.floor(P / 0.003).astype(np.int64)
        _, first = np.unique(key, axis=0, return_index=True)
        P, C = P[first], C[first]
        L = vscene.lab(C)
        idx = np.arange(len(P))
        if any(k in e["kind"] for k in MOVABLE) and len(idx) > 10:
            pairs = cKDTree(P).query_pairs(0.012, output_type="ndarray")
            comp = vscene._components(len(P), pairs)
            ids = np.unique(comp)

            def fit(i):
                Q = P[comp == i]
                ex = np.sort(np.ptp(Q[:, :2], axis=0))
                top = Q[:, 2].max() - table_z
                k = e["kind"]
                ok = True
                if any(w in k for w in ("bowl", "ramekin", "mug", "cup", "can", "jar")):
                    ok = ex[1] < 1.35 * ex[0] + 0.01 and top > 0.03
                elif "plate" in k:
                    ok = ex[1] < 1.35 * ex[0] + 0.01 and ex[1] > 0.1
                elif "bottle" in k or "moka" in k:
                    ok = top > 0.08
                return len(Q) * (1.0 if ok else 0.15)
            best = max(ids, key=fit)
            idx = np.where(comp == best)[0]
        refs[name] = dict(kind=e["kind"], P=P[idx], L=L[idx], marks=e["marks"])
        if log:
            log(f"  {name} ({e['kind']}): {len(idx)} points from its marks")
    return refs


def missing_where(plan, mks, views, table_z, refs):
    """Entities without points: where on the table their marks point (fixed camera's ray meets the table), to go
    and look there. Returns name -> xy."""
    out = {}
    for name, e in plan["entities"].items():
        if name in refs and not under_measured(refs[name]):
            continue
        for mk, v in zip(mks, views):
            m = np.isin(mk, e["marks"])
            if m.sum() < 5:
                continue
            vs, us = np.nonzero(m)
            K, T = v["K"], v["T"]
            # the lowest pixels of the mark (the thing's foot on the table), ray to the table plane
            lo = vs >= np.percentile(vs, 85) if v["cam"] == "agentview" else np.ones(len(vs), bool)
            u, w = us[lo].mean(), vs[lo].mean()
            r = T[:3, :3] @ np.array([(u - K[0, 2]) / K[0, 0], (w - K[1, 2]) / K[1, 1], 1.0])
            if abs(r[2]) < 1e-6:
                continue
            t = (table_z - T[2, 3]) / r[2]
            if t > 0:
                out[name] = (T[:3, 3] + t * r)[:2]
                break
    return out


def by_colour(e, mks, views, sc, xy, radius=0.12, log=None):
    """A thing its first-frame marks could not be measured on: of the segments of the point map near xy (where its
    marks point on the table), the one whose colour is closest to the marks' colour (in the first frame)."""
    cols = []
    for mk, v in zip(mks, views):
        m = np.isin(mk, e["marks"])
        if m.sum() >= 5:
            cols.append(v["rgb"][m].astype(np.float32) / 255.0)
    if not cols or not len(sc.P):
        return None
    Lm = np.median(vscene.lab(np.vstack(cols)), axis=0)
    near = (np.linalg.norm(sc.P[:, :2] - np.asarray(xy)[None], axis=1) < radius) & (sc.lab > 0)
    best = None
    for k in np.unique(sc.lab[near]):
        sel = near & (sc.lab == k)
        if sel.sum() < 8:
            continue
        Ls = np.median(vscene.lab(sc.C[sel]), axis=0)
        dcol = float(np.linalg.norm((Ls - Lm) * [0.5, 1, 1]))
        dist = float(np.linalg.norm(sc.P[sel, :2].mean(0) - np.asarray(xy)))
        key = dcol + 60 * dist
        if best is None or key < best[0]:
            best = (key, sel, dcol)
    if best is None or best[2] > 30:
        return None
    sel = best[1]
    if log:
        log(f"  {e['kind']}: found by colour near its marks' place ({int(sel.sum())} points, colour off {best[2]:.0f})")
    return dict(kind=e["kind"], P=sc.P[sel], L=vscene.lab(sc.C[sel]), marks=e["marks"])


def grow_by_segments(Pseed, sc, kind, margin=0.08, log=None, name=""):
    """Complete an entity from its seed points (its marks seen from one camera give only the side that camera saw):
    the point map's segments (colour + geometry) that hold a good share of the seed join it, within margin of the
    seed. A movable thing then stays one connected piece (vground.reference's rule)."""
    if len(Pseed) < 3 or not len(sc.P) or not len(sc.segs):
        return Pseed
    tree = cKDTree(sc.P)
    d, j = tree.query(Pseed, k=1, distance_upper_bound=0.008)
    j = j[np.isfinite(d)]
    if len(j) < 3:
        return Pseed
    labs = sc.lab[j]
    lo, hi = Pseed.min(0) - margin, Pseed.max(0) + margin
    tseed = cKDTree(Pseed)
    keep = []
    for k in np.unique(labs[labs > 0]):
        share = float(np.mean(labs == k))                 # of the seed, in this segment
        segP = sc.P[sc.lab == k]
        dd, _ = tseed.query(segP, k=1, distance_upper_bound=0.015)
        near = float(np.isfinite(dd).mean())              # of the segment, near the seed
        # a segment joins if it is mostly this thing (much of it lies at the seed) or holds much of the seed; a big
        # neighbour (the table's edge, a plate under a bowl) touched by a few stray seed points does not
        if near >= 0.3 or (share >= 0.25 and near >= 0.1):
            keep.append(k)
    if not keep:
        return Pseed
    P = sc.P[np.isin(sc.lab, keep)]
    P = P[np.all(P > lo, axis=1) & np.all(P < hi, axis=1)]
    P = np.vstack([P, Pseed])
    if any(w in kind for w in MOVABLE) and len(P) > 10:
        pairs = cKDTree(P).query_pairs(0.012, output_type="ndarray")
        comp = vscene._components(len(P), pairs)
        ds, js = cKDTree(P).query(Pseed, k=1)
        ids, cnt = np.unique(comp[js], return_counts=True)
        P = P[comp == ids[cnt.argmax()]]
    if log and len(P) > 1.2 * len(Pseed):
        log(f"  {name}: completed from the point map's segments: {len(Pseed)} -> {len(P)} points")
    return P


def under_measured(r):
    """Too few points to be the whole of a movable thing (seen: 8 and 26 points of a bowl at the far edge of the first
    look: the grasp went to a point on its side and the bowl was set down 5-10 cm off)."""
    k = r["kind"]
    if any(w in k for w in MOVABLE):
        return len(r["P"]) < int(__import__("os").environ.get("K9D_RGB_MIN_PTS", "120"))
    return len(r["P"]) < 20
