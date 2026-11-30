"""K9D-V skills: everything the robot knows about objects comes from its two cameras (RGB-D), its own model and
joint angles, and the VLM's grounding of the instruction to camera segments. No simulator object state is read."""
import numpy as np
import cv2
import os
from scipy.spatial import cKDTree

from skills import Arm, Done, OutOfTime, SkillError, rdown, gripper_hits, pinch_width, ROBOT_SIDE
import vscene
from vfixtures import FixtureSkills
from vrack import RackSkills
from vmicro import MicrowaveSkills

ROUND = ("bowl", "mug", "cup", "ramekin", "plate", "basket")


def circle_fit(xy):
    """Least-squares circle through 2-D points: centre, radius."""
    A = np.c_[2 * xy, np.ones(len(xy))]
    b = (xy ** 2).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:2]
    r = np.sqrt(max(sol[2] + c @ c, 1e-8))
    return c, r


def nearby(S, xy, r, zmax=None, zmin=None):
    sel = np.linalg.norm(S[:, :2] - xy, axis=1) < r
    if zmax is not None:
        sel &= S[:, 2] < zmax
    if zmin is not None:
        sel &= S[:, 2] > zmin
    return S[sel]


def body_centre(P, erode=0.02):
    """Middle of an object's main body seen from above: thin parts sticking out (a pan's handle) are worn away first."""
    from scipy import ndimage
    xy = P[:, :2]
    cell = 0.005
    lo = xy.min(0) - 0.02
    g = ((xy - lo) / cell).astype(int)
    occ = np.zeros(g.max(0) + 6, bool)
    occ[g[:, 0], g[:, 1]] = True
    occ = ndimage.binary_fill_holes(ndimage.binary_closing(occ, iterations=2))
    er = ndimage.binary_erosion(occ, iterations=int(round(erode / cell)))
    if er.sum() < 10:
        return xy.mean(0)
    lab, k = ndimage.label(er)
    big = np.argmax(np.bincount(lab[lab > 0])) if k else 0
    cells = np.argwhere(lab == big)
    return lo + (cells.mean(0) + 0.5) * cell


def footprint_centre(H, kind=""):
    """Centre of an object seen from above: the middle of the tightest rectangle around its footprint (a mug's
    handle counts), or for a pan the centre of its round part."""
    xy = H[:, :2]
    if len(xy) < 10:
        return xy.mean(0)
    if "pan" in kind.lower() and "pot" not in kind.lower():
        return body_centre(H)
    (cx, cy), _, _ = cv2.minAreaRect(xy.astype(np.float32))
    return np.array([cx, cy])


def ring_center(P, rmin=0.025, rmax=0.11):
    """Centre of the rim of a round thing: RANSAC circle through its highest points (other parts that reach the same
    height, like a stove knob merged into the same entity, do not pull it off)."""
    hi = P[:, 2].max()
    top = P[P[:, 2] > hi - 0.012]
    if len(top) < 8:
        return P[:, :2].mean(0), top
    xy = top[:, :2]
    rs = np.random.RandomState(1)
    best, bc, br = 0, None, None
    for _ in range(150):
        i = rs.choice(len(xy), 3, replace=False)
        try:
            c, r = circle_fit(xy[i])
        except Exception:
            continue
        if not (rmin < r < rmax):
            continue
        n = int((np.abs(np.linalg.norm(xy - c, axis=1) - r) < 0.004).sum())
        # a rim encloses a lower inside (a plate's well, a bowl's hollow); a flat top crossing the circle does not
        dP = np.linalg.norm(P[:, :2] - c, axis=1)
        n -= int(0.5 * np.sum((dP < r - 0.012) & (P[:, 2] > hi - 0.004)))
        if n > best:
            best, bc, br = n, c, r
    if bc is not None and best >= max(8, 0.3 * len(xy)):
        inl = np.abs(np.linalg.norm(xy - bc, axis=1) - br) < 0.006
        c, r = circle_fit(xy[inl])
        return c, top[inl]
    c, r = circle_fit(xy)
    if np.linalg.norm(c - xy.mean(0)) < 0.05:
        return c, top
    return xy.mean(0), top


def plan_grasp_v(P, kind, S, base_xy, insert_side=None, avoid=(), lower=False, table_z=None):
    """Top-down grasp from perceived points P of the object (S: perceived points of everything else)."""
    low = kind.lower()
    lo, hi = P.min(0), P.max(0)
    h = hi[2] - lo[2]
    if insert_side is not None and any(k in low for k in ("mug", "cup", "bowl", "ramekin")):
        c, top = ring_center(P)
        R = np.percentile(np.linalg.norm(top[:, :2] - c, axis=1), 60)
        u = np.asarray(insert_side, float)
        g = c + u * (R - 0.004)
        zg = max(hi[2] - 0.016, lo[2] + 0.025)
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim-deep", top=hi[2], bottom=lo[2])
    if any(k in low for k in ROUND):
        c, top = ring_center(P)
        rr = np.linalg.norm(top[:, :2] - c, axis=1)
        R = np.percentile(rr, 60) if len(rr) else (hi[0] - lo[0]) / 2
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else None
        best, bscore = None, -1e9
        for ang in np.linspace(0, 2 * np.pi, 24, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            score = 2.0 * float(u @ ROBOT_SIDE)
            gb = np.linalg.norm(c + u * R - base_xy)
            if gb < 0.43:
                score -= (0.43 - gb) * 60.0
            if hdir is not None:
                score -= 9.0 * max(0.0, float(u @ hdir)) ** 2
            g = c + u * R
            o = nearby(S, g + u * 0.02, 0.025, zmax=hi[2] + 0.05)
            if len(o) and o[:, 2].max() > lo[2] + 0.01:
                score -= 4.0
            if len(nearby(S, g, 0.04, zmin=hi[2] - 0.02, zmax=hi[2] + 0.2)):
                score -= 20.0
            nh = gripper_hits(S, np.array([g[0], g[1], hi[2] - 0.012]), ang)
            if nh:
                score -= 12.0 + min(nh, 40) * 0.1
            for av in avoid:
                if np.cos(ang - av) > 0.5:
                    score -= 30.0
            if score > bscore:
                best, bscore = u, score
        u = best
        flat = "plate" in low
        g = c + u * (R - (0.008 if flat else 0.004))
        zg = hi[2] - (0.006 if flat else (0.018 if (hi[2] - lo[2] > 0.045 and "bowl" in low) else 0.012))
        if flat:
            zg = max(zg, lo[2] + 0.012)
            if os.environ.get("K9D_PLATE_TILT", "0") != "0" and table_z is not None:
                zg = lo[2] + float(os.environ.get("K9D_PLATE_ZG", "0.006"))      # low on the rim: the tipped pinch crosses it
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim", top=hi[2], bottom=lo[2], center=c, R=R,
                    out=u, tilt=np.radians(float(os.environ.get("K9D_PLATE_TILT", "0"))) if flat else 0.0)
    if "pan" in low and "japan" not in low:
        # a frying pan: pinch its handle (the part that sticks out farthest from the round body), across the handle
        cb = body_centre(P)                 # the round body (its handle is worn away), not the raised handle's end
        rall = np.linalg.norm(P[:, :2] - cb, axis=1)
        far = P[np.argmax(rall), :2]
        hv = (far - cb) / (np.linalg.norm(far - cb) + 1e-9)
        L = rall.max()
        nv = np.array([-hv[1], hv[0]])
        best = None
        for k, back in enumerate((0.05, 0.035, 0.065, 0.08, 0.095, 0.11)):
            g = cb + hv * (L - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03]
            zg = near[:, 2].max() - 0.008 if len(near) else hi[2] - 0.01
            zg = max(zg, lo[2] + 0.019)                           # fingertips stay off the table
            for j, dy in enumerate((0.0, 0.3, -0.3, 0.6, -0.6)):
                yaw = float(np.arctan2(nv[1], nv[0])) + dy
                nh = gripper_hits(S, np.array([g[0], g[1], zg]), yaw)
                key = (nh > 0, nh, k + j)
                if best is None or key < best[0]:
                    best = (key, g, zg, yaw)
        _, g, zg, yaw = best
        n = np.array([np.cos(yaw), np.sin(yaw)])
        w, _ = pinch_width(P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.04], g, n, zg - 0.02, zg + 0.03)
        w = float(w) if w is not None and w < 0.06 else None          # open only a little wider than the handle
        return dict(p=np.array([g[0], g[1], zg]), yaw=yaw, kind="handle", top=hi[2], bottom=lo[2], width=w, sweep=w)
    if "moka" in low:
        # a moka pot: pinch its handle across (its body is about as wide as the open hand, and a grip on the small
        # lid knob slips when the pot is carried)
        cb = body_centre(P)
        rall = np.linalg.norm(P[:, :2] - cb, axis=1)
        far = float(rall.max())
        hv = P[np.argmax(rall), :2] - cb
        hv = hv / (np.linalg.norm(hv) + 1e-9)
        nv = np.array([-hv[1], hv[0]])
        best = None
        for back in (0.03, 0.022, 0.015, 0.038):      # near where the handle meets the pot: it tips less in the hand
            g = cb + hv * (far - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.012]
            if len(near) < 5:
                continue
            zg = float(near[:, 2].max()) - 0.009
            for dy in (0.0, 0.25, -0.25):
                yaw = float(np.arctan2(nv[1], nv[0])) + dy
                n = np.array([np.cos(yaw), np.sin(yaw)])
                w, off = pinch_width(P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03], g, n, zg - 0.017, zg + 0.03, half_w=0.008)
                if w is None or w > 0.04:
                    continue
                cc = g + n * off
                nh = gripper_hits(S, np.array([cc[0], cc[1], zg]), yaw, opening=min(0.08, w + 0.024))
                key = (nh > 0, nh, abs(dy), abs(back - 0.03))
                if best is None or key < best[0]:
                    best = (key, cc, zg, yaw, w)
        if best is not None:
            _, cc, zg, yaw, w = best
            return dict(p=np.array([cc[0], cc[1], zg]), yaw=yaw, kind="pinch", top=hi[2], bottom=lo[2], width=float(w), sweep=float(w))
    # compact things: pinch across the thinnest direction
    c = (lo[:2] + hi[:2]) / 2
    if "moka" in low or "pot" in low:
        mid = P[(P[:, 2] > lo[2] + 0.3 * h) & (P[:, 2] < lo[2] + 0.7 * h)]
        if len(mid) > 5:
            c = np.median(mid[:, :2], axis=0)
    exy = sorted([np.ptp(P[:, 0]), np.ptp(P[:, 1])])
    thin, wide = exy
    toplayer = P[P[:, 2] > hi[2] - 0.01]
    round_obj = wide < 1.2 * thin and len(toplayer) > 15 and "moka" not in low and "pot" not in low
    if round_obj:                                   # a can or jar: its lid's circle gives the centre best
        cf, rf = circle_fit(toplayer[:, :2])
        tl = np.sort(np.ptp(toplayer[:, :2], axis=0))
        mid = (lo[:2] + hi[:2]) / 2
        # a lid or cap is about as long as it is wide; a carton's ridge is a long thin strip
        if rf < 0.75 * wide and tl[0] > 0.5 * tl[1] and np.all(np.abs(cf - mid) < 0.3 * thin):
            c = cf
        else:                                       # not a round lid after all (a carton's ridge): its middle
            round_obj = False
    elif h > 0.09 and "moka" not in low and "pot" not in low:
        top3 = P[P[:, 2] > hi[2] - 0.03]            # a tall thing is grasped near its top: centre on that part
        if len(top3) > 10:
            c = (top3[:, :2].min(0) + top3[:, :2].max(0)) / 2
    if h > 0.09 and thin < 0.35 * h and wide > 2.5 * thin and "bottle" not in low and "pot" not in low:
        # a thin wide thing standing up (a book on its edge): across its thickness, near the top (so that it does not
        # reach into the palm) or lower down
        cands_z = [lo[2] + 0.4 * h, lo[2] + 0.5 * h, hi[2] - 0.045, hi[2] - 0.03]
    elif h > 0.09:
        cands_z = [hi[2] - 0.03, hi[2] - 0.045, hi[2] - 0.06, lo[2] + 0.5 * h]
        if lower:                                   # it slipped out from up there before: hold it lower, on its body
            cands_z = [hi[2] - 0.06, lo[2] + 0.5 * h, hi[2] - 0.045]
    elif h > 0.04:
        cands_z = [hi[2] - min(0.022, h / 2), lo[2] + 0.5 * h]
    else:
        cands_z = [max(lo[2] + h / 2, lo[2] + 0.011)]
    angs = list(np.linspace(0, np.pi, 24, endpoint=False))
    Q = P[:, :2] - P[:, :2].mean(0)
    if len(Q) > 3:
        ev = np.linalg.eigh(Q.T @ Q)[1]
        for col in (0, 1):
            angs.append(float(np.arctan2(ev[1, col], ev[0, col]) % np.pi))
    rect_ang = None
    if not round_obj and len(P) > 20:
        import cv2
        (_, _), (rw, rh), ra = cv2.minAreaRect((P[:, :2] * 1000).astype(np.float32))
        th = np.radians(ra)
        rect_ang = float((th if rw <= rh else th + np.pi / 2) % np.pi)   # direction across the short side
        angs.append(rect_ang)
    cands = []
    for zi, zg in enumerate(cands_z):
        above = P[P[:, 2] > zg - 0.017]                       # everything the fingers pass on the way down
        band = P[(P[:, 2] > zg - 0.015) & (P[:, 2] < zg + 0.01)]   # what they close on
        if len(band) < 4:
            band = above
        if len(above) < 4:
            continue
        ws0 = {}
        for ang in angs:
            n = np.array([np.cos(ang), np.sin(ang)])
            w, _ = pinch_width(above, c, n, -1, 9)
            ws0[ang] = w if w is not None else 9.0
        wmin = min(ws0.values())
        for ang in angs:
            if ws0[ang] > 0.068 or ws0[ang] > wmin * 1.15 + 0.002:
                continue
            n = np.array([np.cos(ang), np.sin(ang)])
            tv = np.array([-n[1], n[0]])
            span = (above[:, :2] - c) @ tv
            for sh in (0.0, 0.015, -0.015, 0.025, -0.025, 0.035, -0.035):
                if sh and (sh > span.max() - 0.009 or sh < span.min() + 0.009):
                    continue
                c2 = c + tv * sh
                ws, off = pinch_width(above, c2, n, -1, 9)
                ws_all, _ = pinch_width(above, c2, n, -1, 9, half_w=0.03)     # what the finger pads may meet
                if ws is not None and ws_all is not None:
                    ws = max(ws, ws_all)
                if ws is None or ws > 0.068 or ws < 0.85 * ws0[ang]:
                    continue
                wc, _ = pinch_width(band, c2, n, -1, 9)
                wc = ws if wc is None else wc
                cc = c2 + n * off if not (round_obj and sh == 0.0) else c.copy()
                hi_own = P[P[:, 2] > zg + 0.033]                 # the object itself must not reach into the palm
                if len(hi_own):
                    rel = hi_own[:, :2] - cc
                    if np.sum((np.abs(rel @ n) < 0.105) & (np.abs(rel @ tv) < 0.036)) > 2:
                        continue
                nh = gripper_hits(S, np.array([cc[0], cc[1], zg]), ang, opening=min(0.08, ws + 0.024))
                cands.append((wc, ang, zg, cc, nh, zi, abs(sh), ws))
    if not cands:
        return dict(p=np.array([c[0], c[1], hi[2] - 0.02]), yaw=0.0, kind="pinch", top=hi[2], bottom=lo[2], width=None)
    wz = {}
    for w, ang, zg, cc, nh, zi, sh, ws in cands:
        wz[zi] = min(wz.get(zi, 9), w)
    Wb = max(wz.values())

    def score(cd):
        w, ang, zg, cc, nh, zi, sh, ws = cd
        sc = -100.0 * (nh > 0) - 0.3 * min(nh, 50)
        if Wb > 0.03 and wz[zi] < 0.55 * Wb:
            sc -= 20.0                                       # a thin neck or cap: poor grasp
        if rect_ang is not None:                              # square to the box's sides beats a diagonal
            d = abs((ang - rect_ang + np.pi / 2) % np.pi - np.pi / 2)
            sc -= 25.0 * min(d, 0.5)
        return sc - 2.0 * zi - 40.0 * (w - wz[zi]) - 30.0 * sh - 20.0 * max(0.0, ws - w - 0.01)
    w, ang, zg, cc, nh, zi, sh, ws = max(cands, key=score)
    return dict(p=np.array([cc[0], cc[1], zg]), yaw=float(ang), kind="pinch", top=hi[2], bottom=lo[2], width=float(w), sweep=float(ws))


class Entity:
    def __init__(self, name, kind, P, C=None, segs=()):
        self.name, self.kind, self.P, self.C, self.segs = name, kind, P, C, tuple(segs)
        self.moved = False

    def __repr__(self):
        return f"<{self.name}:{self.kind} n={len(self.P)}>"


class VSkills(FixtureSkills, RackSkills, MicrowaveSkills):
    TRANSIT_MAX_Z_ABOVE_BASE = 0.62

    def __init__(self, env, max_steps, scene, entities, obs, log=None):
        self.env = env
        self.arm = Arm(env, max_steps, log)
        self.arm.obs = obs
        self.sim = env.env.sim
        self.log = log or (lambda *a: None)
        self.base_xy = np.asarray(env.env.robots[0].base_pos[:2], float)       # the robot's own base
        self.base_z = float(env.env.robots[0].base_pos[2])
        self.scene = scene
        self.table_z = scene.table_z
        self.ent = dict(entities)
        self.S = scene.P.copy()             # current perceived points of the whole scene (above the table)
        self.held = None

    # ---------------------------------------------------------------- perception
    def look(self, cams=("agentview", "robot0_eye_in_hand"), stride=1):
        import perceive as pc
        views = vscene.observe(self.sim, cams, stride=stride, obs=pc.render_obs(self.env, cams))
        sc = vscene.Scene(self.sim, views, table_z=self.table_z, bounds=self.scene.bounds)
        return sc

    def refresh(self, sc=None, moved=()):
        """New look at the scene: the collision cloud is replaced; moved entities re-read their points."""
        sc = sc or self.look()
        if len(sc.P) > 50:
            self.S = sc.P.copy()
        tree = cKDTree(sc.P) if len(sc.P) else None
        for e in self.ent.values():
            if tree is None or not (e.moved or e.name in moved):
                continue
            d, j = tree.query(e.P, k=1, distance_upper_bound=0.012)
            j = np.unique(j[np.isfinite(d)])
            if len(j) > 0.3 * min(len(e.P), 200):
                core = sc.P[j]
                # grow into the new points around the matched core (parts the old view missed)
                d2, _ = cKDTree(core).query(sc.P, k=1, distance_upper_bound=0.008)
                lo, hi = e.P.min(0) - 0.03, e.P.max(0) + 0.03
                grow = np.isfinite(d2) & np.all(sc.P > lo, axis=1) & np.all(sc.P < hi, axis=1)
                e.P = sc.P[grow | np.isin(np.arange(len(sc.P)), j)]
        return sc

    def others(self, exclude=()):
        """Scene points not belonging to the excluded entities (or the held object)."""
        S = self.S
        ex = [self.ent[n] for n in exclude if n in self.ent]
        if self.held:
            ex.append(self.ent[self.held["name"]])
        if not ex or not len(S):
            return S
        E = np.concatenate([e.P for e in ex])
        d, _ = cKDTree(E).query(S, k=1, distance_upper_bound=0.009)
        keep = ~np.isfinite(d)
        if self.held:                         # the held object as it hangs now (a fresh look sees it under the hand)
            dh, _ = cKDTree(self.held_points()).query(S, k=1, distance_upper_bound=0.018)
            keep &= ~np.isfinite(dh)
            gp = self.arm.pos()
            keep &= ~((np.linalg.norm(S[:, :2] - gp[:2], axis=1) < 0.06) & (S[:, 2] > gp[2] - 0.02))
            H = self.held_points()                # everything in the held object's column, down to its bottom
            hc = H[:, :2].mean(0)
            hr = float(np.max(np.linalg.norm(H[:, :2] - hc, axis=1)))
            keep &= ~((np.linalg.norm(S[:, :2] - hc, axis=1) < hr + 0.02) & (S[:, 2] > H[:, 2].min() - 0.04))
        return S[keep]

    # ---------------------------------------------------------------- held object
    def held_points(self):
        h = self.held
        gp, yaw = self.arm.pos(), self.arm.yaw()
        c, s = np.cos(yaw), np.sin(yaw)
        Rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
        return h["local"] @ Rz.T + gp

    def held_info(self):
        if not self.held:
            return None
        H = self.held_points()
        gp = self.arm.pos()
        kind = self.ent[self.held["name"]].kind
        foot = footprint_centre(H, kind)
        own = H[: len(H) // 2]
        if "plate" in kind.lower() and np.ptp(own[:, 2]) > 0.03:
            # a plate hanging tipped from its rim lands on its lowest edge and falls flat away from... toward the
            # hand: it ends up one radius from that edge, on the hand's side
            low = own[np.argmin(own[:, 2]), :2]
            R = 0.5 * float(np.max(np.ptp(own[:, :2], axis=0)))
            v = gp[:2] - low
            if np.linalg.norm(v) > 0.01:
                R = max(R, 0.5 * float(np.linalg.norm(np.ptp(own, axis=0))))
                foot = low + v / np.linalg.norm(v) * R
        return dict(off=foot - gp[:2], bottom=H[:, 2].min() - gp[2], top=H[:, 2].max() - gp[2],
                    radius=float(np.max(np.linalg.norm(H[:, :2] - gp[:2], axis=1))))

    def held_offset(self, surf):
        """Where the held object really is, from the cameras, relative to its model (xyz shift), or None."""
        sc = self.look()
        O = sc.P
        if not len(O):
            return None
        Hm = self.held_points()
        O = O[O[:, 2] > max(surf + 0.012, Hm[:, 2].min() - 0.008)]      # only what hangs at the held object's height
        if not len(O):
            return None
        dd, _ = cKDTree(Hm).query(O, k=1, distance_upper_bound=0.04)
        near = O[np.isfinite(dd)]
        if len(near) < 25:
            return None
        tree = cKDTree(Hm)

        def score(t):
            d, _ = tree.query(near - t, k=1, distance_upper_bound=0.006)
            return int(np.isfinite(d).sum())
        base = score(np.zeros(3))
        best, bt = base, np.zeros(3)
        for dx in np.arange(-0.035, 0.0351, 0.007):
            for dy in np.arange(-0.035, 0.0351, 0.007):
                for dz in (-0.014, 0.0, 0.014):
                    t = np.array([dx, dy, dz])
                    sc_ = score(t)
                    if sc_ > best:
                        best, bt = sc_, t
        for step in (0.003, 0.0015):
            for _ in range(2):
                cands = [bt + np.array([i, j, k]) * step for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        if best < 1.25 * base + 5 or np.linalg.norm(bt[:2]) < 0.004:
            return None
        # keep the model in step with what was seen
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        self.held["local"] = self.held["local"] + bt @ Rz
        return bt

    # ---------------------------------------------------------------- motion
    def obstacle_top(self, a, b, width, exclude):
        S = self.others(exclude)
        if not len(S):
            return self.table_z
        ab = b - a
        L = np.linalg.norm(ab) + 1e-9
        q = S[:, :2] - a
        tt = np.clip(q @ ab / L ** 2, 0, 1)
        dist = np.linalg.norm(q - np.outer(tt, ab), axis=1)
        sel = dist < width
        return float(S[sel, 2].max()) if np.any(sel) else self.table_z

    SHOULDER_Z = 0.333            # the arm's shoulder above its base (Franka Panda)
    WRIST_UP = 0.21               # wrist centre above the grip site when the hand points down

    def reach(self, xy, z):
        """Distance from the arm's shoulder to its wrist when the hand points down with its grip site at (xy, z).
        Near 0.77 m the arm is straight and cannot steer well any more."""
        sh = np.array([self.base_xy[0], self.base_xy[1], self.base_z + self.SHOULDER_Z])
        return float(np.linalg.norm(np.array([xy[0], xy[1], z + self.WRIST_UP]) - sh))

    def transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        cur = arm.pos()
        if self.reach(xy, z_end) > 0.70 and np.linalg.norm(np.asarray(xy) - cur[:2]) > 0.08:
            # far out: come in low from closer to the base, so the arm never stands straight up high
            r = np.asarray(xy) - self.base_xy
            xy_in = self.base_xy + r * (1 - 0.10 / (np.linalg.norm(r) + 1e-9))
            hi_ = self.held_info()
            hang_ = -hi_["bottom"] if hi_ else 0.012
            width_ = (hi_["radius"] if hi_ else 0.04) + 0.03
            if self.obstacle_top(xy_in, np.asarray(xy), width_, exclude) + hang_ + clearance <= z_end:
                self._transit(xy_in, z_end, yaw, exclude, clearance)
                arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)
                return
        self._transit(xy, z_end, yaw, exclude, clearance)

    def _transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        cur = arm.pos()
        hi = self.held_info()
        hang = -hi["bottom"] if hi else 0.012
        width = (hi["radius"] if hi else 0.04) + 0.03
        top = self.obstacle_top(cur[:2], np.asarray(xy), width, exclude)
        z_safe = max(top + hang + clearance, z_end, cur[2])
        if os.environ.get("K9D_DEBUG_TRANSIT"):
            S_ = self.others(exclude)
            ab = np.asarray(xy) - cur[:2]
            L_ = np.linalg.norm(ab) + 1e-9
            q_ = S_[:, :2] - cur[:2]
            tt = np.clip(q_ @ ab / L_ ** 2, 0, 1)
            dd = np.linalg.norm(q_ - np.outer(tt, ab), axis=1)
            sel = S_[dd < width]
            hp = sel[np.argmax(sel[:, 2])] if len(sel) else None
            print(f"    transit: top {top:.3f} hang {hang:.3f} width {width:.3f} z_end {z_end:.3f} -> z_safe {z_safe:.3f} highest at {np.round(hp, 3) if hp is not None else None}")
        z_safe = min(z_safe, self.base_z + self.TRANSIT_MAX_Z_ABOVE_BASE)
        vm = 0.6 if hi and hi["top"] - hi["bottom"] > 0.1 else 1.0      # tall things held near the top: no jerks
        if hi and self.held and any(k in self.ent[self.held["name"]].kind.lower() for k in ("plate", "moka", "pot")):
            vm = 0.45              # a plate held by its rim, a moka pot held by its top: they swing out of the fingers if rushed
        if z_safe > cur[2] + 0.01:
            first = np.array([cur[0], cur[1], z_safe])
            if self.reach(cur[:2], cur[2]) < 0.38:           # folded close to the base: rise while moving out
                r = cur[:2] - self.base_xy
                first[:2] += r / (np.linalg.norm(r) + 1e-9) * min(0.08, np.linalg.norm(np.asarray(xy) - cur[:2]))
            arm.goto(first, yaw=yaw, tol=0.02, max_n=40, rtol=0.15, vmax=vm)
            cur = arm.pos()
        if z_safe - z_end > 0.03 and self._line_clear(cur[:2], z_safe, np.asarray(xy), z_end, hang + clearance, width, exclude):
            # nothing under the slanted way down: go across and down at once
            arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=80, rtol=0.06, vmax=vm)
            return
        arm.goto([xy[0], xy[1], z_safe], yaw=yaw, tol=0.025, max_n=70, rtol=0.12, vmax=vm)
        arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)

    def _line_clear(self, a, za, b, zb, below, width, exclude):
        """Does the straight way from (a, za) to (b, zb) keep `below` m above everything (within width sideways)?"""
        S = self.others(exclude)
        if not len(S):
            return True
        tree = cKDTree(S[:, :2])
        for f in np.linspace(0.0, 1.0, 13):
            q = a + (b - a) * f
            z = za + (zb - za) * f
            idx = tree.query_ball_point(q, width)
            if idx and float(S[idx, 2].max()) + below > z:
                if os.environ.get("K9D_DEBUG_LINE"):
                    k = idx[int(np.argmax(S[idx, 2]))]
                    print(f"    line blocked at f={f:.2f} q={np.round(q, 3)} z={z:.3f} by {np.round(S[k], 3)}")
                return False
        return True

    def survey(self, name):
        """Look down at a holder with compartments from straight above while the hand is still empty, so that all its
        walls are seen; these views are kept for finding its compartments later (holders stay put)."""
        from vfixtures import group_of
        T = self.ent[name].P
        C = group_of(self.S, T, box=0.3)
        C = C[C[:, 2] > self.table_z + 0.004]
        if len(C) < 50:
            return
        c = (C[:, :2].min(0) + C[:, :2].max(0)) / 2
        self.transit(c, float(C[:, 2].max()) + 0.28, self.arm.yaw())
        sc = self.look()
        self.seen_extra = np.vstack([getattr(self, "seen_extra", np.zeros((0, 3))), sc.P])
        self.refresh(sc)
        self.log(f"  looked down at {name} from above ({len(sc.P)} points)")

    # ---------------------------------------------------------------- pick
    def closeup(self, name):
        """Wrist-camera look from where the hand is now; refines the entity's points (no extra motion)."""
        e = self.ent[name]
        sc = self.look(cams=("robot0_eye_in_hand",))
        if len(sc.P) < 30:
            return
        tree = cKDTree(sc.P)
        d, j = tree.query(e.P, k=1, distance_upper_bound=0.01)
        j = np.unique(j[np.isfinite(d)])
        if len(j) < 10:
            return
        sc.segment()
        labs = sc.lab[j]
        keep = []
        for k in np.unique(labs[labs > 0]):
            inseg = np.where(sc.lab == k)[0]
            frac = np.isin(inseg, j).mean()
            if frac > 0.4:
                keep.append(k)
        if keep:
            newP = sc.P[np.isin(sc.lab, keep)]
            lo, hi = e.P.min(0) - 0.025, e.P.max(0) + 0.025
            newP = newP[np.all(newP > lo, axis=1) & np.all(newP < hi, axis=1)]
            if len(newP) > 10:
                e.P = np.unique(np.round(np.concatenate([e.P, newP]) / 0.003).astype(np.int64), axis=0) * 0.003

    def pick(self, name, tries=2, insert_side=None):
        arm = self.arm
        if self.held and self.held["name"] == name:
            return
        if self.held:
            raise SkillError(f"already holding {self.held['name']}")
        e = self.ent[name]
        blocked = []
        slipped = False
        for attempt in range(tries):
            self.relocate(name)
            S = self.others(exclude=(name,))
            g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
            p = g["p"].copy()
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            if arm.grip > 0 or arm.opening() < 0.07:
                arm.set_grip(False, 5)
            want = min(0.08, g.get("sweep", g["width"]) + 0.024) if g.get("kind") in ("pinch", "handle") and g.get("width") else None
            if want is not None:
                arm.set_opening(want)
            # hover above the object, look closely with the wrist camera, re-plan
            hover = max(p[2] + 0.12, g["top"] + 0.10)
            if self.reach(p[:2], hover) > 0.72:            # far out: hover low (the arm reaches farthest at shoulder height)
                hover = max(g["top"] + 0.04, p[2] + 0.06)
            self.transit(p[:2], hover, yaw, exclude=(name,))
            self.closeup(name)
            S = self.others(exclude=(name,))
            g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
            p = g["p"].copy()
            if g.get("tilt"):
                # the tipped pinch holds a plate longer, for a high lift onto something; for a short low carry the
                # plain rim pinch is surer to catch it
                nt = getattr(self, "next_target", None)
                high = nt in self.ent and float(np.percentile(self.ent[nt].P[:, 2], 90)) > self.table_z + 0.04
                if not high:
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=None)
                    g["tilt"] = 0.0
                    p = g["p"].copy()
            lo_, hi_ = e.P.min(0), e.P.max(0)
            if g.get("center") is not None:
                self.log(f"  rim centre ({g['center'][0]:.3f},{g['center'][1]:.3f}) R {g['R']:.3f}")
            self.log(f"  sweep {g.get('sweep')} want {want}") if g.get("kind") == "pinch" else None
            self.log(f"  grasp plan {name}: {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} "
                     f"w={g.get('width')} obj x {lo_[0]:.3f}..{hi_[0]:.3f} y {lo_[1]:.3f}..{hi_[1]:.3f} z {lo_[2]:.3f}..{hi_[2]:.3f} n={len(e.P)}")
            Q = self.wedged(name, g) if attempt == 0 and not getattr(self, "_slid", {}).get(name) else None
            if Q is not None:
                self._slid = getattr(self, "_slid", {})
                self._slid[name] = True
                if self.slide_free(name, Q):
                    S = self.others(exclude=(name,))
                    hover = max(g["p"][2] + 0.12, g["top"] + 0.10)
                    self.transit(footprint_centre(e.P), hover, arm.yaw(), exclude=(name,))
                    self.closeup(name)
                    S = self.others(exclude=(name,))
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
                    p = g["p"].copy()
                    self.log(f"  grasp plan {name} (after pushing it free): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} w={g.get('width')}")
            H = self.hand_hits(name, g) if (os.environ.get("K9D_MAKE_ROOM") and attempt == 0 and Q is None
                                            and not getattr(self, "_pushed", {}).get(name)) else None
            if H is not None and np.ptp(e.P[:, 2]) < 0.2 and float(np.max(np.ptp(e.P[:, :2], axis=0))) < 0.16:
                self._pushed = getattr(self, "_pushed", {})
                self._pushed[name] = True
                if self.push_away(name, H):
                    hover = max(g["p"][2] + 0.12, g["top"] + 0.10)
                    self.transit(footprint_centre(e.P), hover, arm.yaw(), exclude=(name,))
                    self.closeup(name)
                    S = self.others(exclude=(name,))
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
                    p = g["p"].copy()
                    self.log(f"  grasp plan {name} (after making room): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} w={g.get('width')}")
            if attempt == 1:
                p[2] -= 0.006
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            want = min(0.08, g.get("sweep", g["width"]) + 0.024) if g.get("kind") in ("pinch", "handle") and g.get("width") else None
            if abs((yaw - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > np.radians(10):
                cur = arm.pos()                   # turn the hand up here, clear of everything, before going down
                arm.goto([p[0], p[1], max(cur[2], p[2] + 0.08)], yaw=yaw, tol=0.01, max_n=25, rtol=0.05, open_to=want)
            arm.goto([p[0], p[1], p[2] + 0.05], yaw=yaw, tol=0.01, max_n=40, rtol=0.06, open_to=want, xy_first=True)
            tight = g.get("kind") == "pinch" and g.get("sweep") is not None and g["sweep"] > 0.052
            if g.get("kind") == "pinch":    # centre precisely just above it (the arm drifts at long reach), then go down
                zc = max(p[2] + 0.02, g["top"] + 0.037)
                arm.goto([p[0], p[1], zc], yaw=yaw, tol=0.002 if tight else 0.003, max_n=30 if tight else 25,
                         vmax=0.4, rtol=0.03, settle=3 if tight else 2, open_to=want)
            arm.goto(p, yaw=yaw, tol=0.004, max_n=50, vmax=0.3 if tight else 0.6, settle=2, open_to=want, xy_first=True)
            if g.get("kind") == "pinch" and 0.003 < np.linalg.norm(arm.pos()[:2] - p[:2]) < 0.012:
                arm.goto(p, yaw=yaw, tol=0.0025, max_n=10, vmax=0.25, open_to=want)

            dp = arm.pos() - p
            high_ok = 0.012 if g.get("kind") == "rim" else 0.026      # a rim needs the fingers well down its wall
            if (np.linalg.norm(dp[:2]) > 0.012 or dp[2] > high_ok) and np.linalg.norm(dp[:2]) < 0.025 and dp[2] < 0.05:
                # stopped a little short: often the controller's drift on the slow way down, not a block. Once more,
                # straight at it (this time the controller's integral action takes out the drift)
                arm.goto(p, yaw=yaw, tol=0.004, max_n=25, vmax=0.4, settle=2, open_to=want)
                dp = arm.pos() - p
            if np.linalg.norm(dp[:2]) > 0.012 or dp[2] > high_ok:     # really blocked (a little high is fine)
                self.log(f"  grasp of {name}: stopped {np.linalg.norm(arm.pos() - p):.3f} m short, trying another side")
                blocked.append(float(g["yaw"]))
                cur = arm.pos()
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                arm.tilt = 0.0
                continue
            if g.get("tilt"):
                # a plate's rim is a shallow slope: level fingers squeezing across it wedge it out of the hand. With the
                # fingers part closed (outer one outside the edge, inner one above the rim), tip the hand so the outer
                # finger goes low and the inner one high, then close: both then press inside their friction cones
                arm.set_opening(0.03)
                xa = np.array([np.cos(arm.yaw()), np.sin(arm.yaw())])
                tgt = -g["tilt"] if xa @ g["out"] > 0 else g["tilt"]
                hold_p, hold_yaw = arm.pos(), arm.yaw()
                for f in (0.34, 0.67, 1.0):
                    arm.tilt = tgt * f
                    arm.goto(hold_p, yaw=hold_yaw, tol=0.003, max_n=4, rtol=0.02, vmax=0.3)
            gp0 = arm.pos()
            arm.set_grip(True, 10, early=g.get("width") if g.get("kind") == "pinch" else None)
            # the object as seen just before closing, in the hand's frame
            c, s = np.cos(arm.yaw()), np.sin(arm.yaw())
            Rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
            P0 = e.P.copy()
            if g.get("center") is not None:     # a round thing: only what lies inside its rim (not what it stands on)
                dr = np.linalg.norm(P0[:, :2] - g["center"], axis=1)
                inside = dr < g["R"] + 0.012
                if inside.sum() > 20:
                    if any(k in e.kind.lower() for k in ("mug", "cup")):
                        zb = float(P0[inside, 2].min())    # a mug's handle sticks out of the rim well above its base: keep it
                        inside |= (dr < g["R"] + 0.05) & (P0[:, 2] > zb + 0.015)
                    P0 = P0[inside]
                    e.P = P0
            bottom = min(P0[:, 2].min(), self.support_z(P0))
            P0 = np.concatenate([P0, np.c_[P0[:, :2], np.full(len(P0), bottom)]])     # the underside rests on the support
            local = (P0 - gp0) @ Rz
            cur = arm.pos()
            flat = "plate" in e.kind.lower()
            h_obj = float(np.ptp(P0[:, 2]))
            # tall things go up farther before the check, so that much of where they stood is empty if they came along
            lift = 0.10 if flat else float(np.clip(0.045 + (h_obj - 0.06), 0.045, 0.10))
            up = np.array([cur[0], cur[1], cur[2] + lift])
            if self.reach(cur[:2], cur[2]) < 0.36:
                # right in front of the arm's base, the elbow is folded to its stop: lift away from the base, not straight up
                r = cur[:2] - self.base_xy
                up[:2] += r / (np.linalg.norm(r) + 1e-9) * 0.06
            arm.goto(up, yaw=yaw, tol=0.01, max_n=25, vmax=0.6 if not flat else 0.4)
            if arm.opening() > 0.003 and self.lifted(P0, local):     # fingers shut on nothing read below 3 mm
                self.held = dict(name=name, yaw=yaw, grasp=g, local=local)
                e.moved = True
                self.remodel_held(P0)
                arm.slip_watch = arm.opening() if arm.opening() > 0.006 else 0.0
                return
            self.log(f"  grasp of {name} failed (try {attempt + 1}): opening {arm.opening():.4f}")
            slipped = slipped or arm.opening() > 0.008       # it was between the fingers but did not come up
            arm.set_grip(False, 6)
            arm.tilt = 0.0
            self.refresh(moved=(name,))
        raise SkillError(f"could not grasp {name}")

    def lifted(self, P0, local):
        """After lifting: is the object gone from where it stood (cameras)? Fingers closed on air or on an edge that
        slipped leave it in place."""
        sc = self.look()
        self._lift_look = sc
        if len(sc.P) < 30:
            return True
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        now = local @ Rz.T + self.arm.pos()
        # if it came up, something hangs under the hand above where its top was (that space was empty before): count
        # what the cameras see there (the arm itself is already left out of the cloud)
        own = now[: len(now) // 2]
        z_hi = float(P0[:, 2].max())
        gp = self.arm.pos()
        lift_dz = float(np.median(now[:, 2] - P0[:, 2]))          # how far the hand came up since it closed
        rr = max(0.05, float(np.max(np.linalg.norm(own[:, :2] - gp[:2], axis=1))) + 0.03)
        col = sc.P[(np.linalg.norm(sc.P[:, :2] - gp[:2], axis=1) < rr) & (sc.P[:, 2] > z_hi + 0.01)
                   & (sc.P[:, 2] < z_hi + lift_dz + 0.02)]
        if len(col) and len(self.S):                 # not what stood there before (a taller neighbour)
            col = col[~np.isfinite(cKDTree(self.S).query(col, k=1, distance_upper_bound=0.006)[0])]
        if os.environ.get("K9D_DEBUG_LIFT"):
            near = sc.P[np.linalg.norm(sc.P[:, :2] - gp[:2], axis=1) < rr]
            print(f"    lift col dbg: sc {len(sc.P)} pts; within r={rr:.3f} of hand: {len(near)} z {near[:,2].min() if len(near) else 0:.3f}..{near[:,2].max() if len(near) else 0:.3f}; z_hi {z_hi:.3f} hand z {gp[2]:.3f}; col {len(col)}")
            np.save("/tmp/lift_sc.npy", sc.P)
            import perceive as pc_
            Rb = pc_.robot_cloud(self.sim)
            if len(col):
                dr_, _ = cKDTree(Rb).query(col, k=1)
                print(f"    lift col pts: z {col[:,2].min():.3f}..{col[:,2].max():.3f} dist to robot {np.percentile(dr_, [0, 50, 100]).round(3)} xy dist to hand {np.percentile(np.linalg.norm(col[:, :2] - gp[:2], axis=1), [0, 50, 100]).round(3)}")
        if len(col) >= 15:
            return True
        top = P0[P0[:, 2] > P0[:, 2].min() + 0.008]            # its visible body, not the underside it stood on
        d_now, _ = cKDTree(now).query(top, k=1) if len(top) else (np.zeros(0), None)
        top = top[d_now > 0.02]                               # parts that would have moved away if lifted
        # look along each camera ray: is the spot still filled (the object stayed), seen through (it came along),
        # or hidden behind the arm? Hidden spots do not count either way.
        import perceive as pc

        def filled(Pts):
            """Per point: seen filled (something there), seen empty (the camera sees past it), or neither (hidden)."""
            fil = np.zeros(len(Pts), bool)
            emp = np.zeros(len(Pts), bool)
            for v in sc.views:
                uv, z = pc.project(v, Pts)
                u = np.round(uv[:, 0]).astype(int)
                w = np.round(uv[:, 1]).astype(int)
                ok = (z > 0.05) & (u >= 0) & (u < v["W"]) & (w >= 0) & (w < v["H"])
                d = np.full(len(Pts), np.nan)
                d[ok] = v["depth"][w[ok], u[ok]]
                fil |= ok & (np.abs(d - z) < 0.012)
                emp |= ok & (d > z + 0.015)
            return fil, emp & ~fil
        # (hidden behind the hand) then: where it stood should now be empty, judged by its upper part (a support seen
        # inside a rim, like a stove under a bowl, stays put either way)
        z0 = P0[:, 2].min()
        hh = float(np.ptp(P0[:, 2]))
        for dz in (max(0.025, 0.45 * hh), 0.025, 0.012):
            tt = top[top[:, 2] > z0 + dz]
            if len(tt) >= 15:
                break
        still, gone = filled(tt)
        n = int(still.sum() + gone.sum())
        if n >= 10 and still.sum() > 0.6 * n:
            self.log(f"  {still.sum() / n:.0%} of the object is still where it stood: not lifted")
            return False
        if n >= 10:
            self.log(f"  nothing hangs under the hand ({len(col)} points) and where it stood is empty: pushed away, not lifted")
            return False
        self.log(f"  lift check: hidden from the cameras ({len(col)} points under the hand): taking it as lifted")
        return True

    def _slide_blocked(self, c, end, R, O):
        """Would pushing a flat thing of radius R from c to end sweep into anything (O: other points above the table)?
        The fingers go down behind it; the hand above them is wide, so only tall things matter there."""
        v = end - c
        dist = float(np.linalg.norm(v))
        if dist < 1e-6 or not len(O):
            return False
        u = v / dist
        start = c - u * (R + 0.03)
        q = O[:, :2] - start
        along = q @ u
        across = np.abs(q @ np.array([-u[1], u[0]]))
        plate = (along > -0.03) & (along < dist + 2 * R + 0.03) & (across < R + 0.01)
        hand = (along > -0.05) & (along < dist + 0.03) & (across < 0.11) & (O[:, 2] > self.table_z + 0.03)
        return bool(np.any(plate | hand))

    def _slide_waypoint(self, c, spot, R, O):
        """A point to push to first so that both straight pushes (c -> w -> spot) are clear, shortest first."""
        lo = np.minimum(c, spot) - 0.16
        hi = np.maximum(c, spot) + 0.16
        blo, bhi = self.scene.bounds
        best = None
        for x in np.arange(lo[0], hi[0] + 1e-9, 0.02):
            for y in np.arange(lo[1], hi[1] + 1e-9, 0.02):
                w = np.array([x, y])
                if np.any(w - R < blo) or np.any(w + R > bhi) or self.reach(w, self.table_z + 0.012) > 0.778 \
                        or np.linalg.norm(w - self.base_xy) < 0.30:
                    continue
                cost = np.linalg.norm(w - c) + np.linalg.norm(spot - w)
                if best is not None and cost >= best[0]:
                    continue
                if not self._slide_blocked(c, w, R, O) and not self._slide_blocked(w, spot, R, O):
                    best = (cost, w)
        return None if best is None else best[1]

    def _push_flat(self, name, c, end, R):
        arm = self.arm
        v = end - c
        dist = float(np.linalg.norm(v))
        u = v / dist
        start = c - u * (R + 0.03)
        yaw = arm.best_yaw(float(np.arctan2(u[1], u[0])) + np.pi / 2, at=start)
        z = self.table_z + 0.011
        arm.set_grip(False, 3)
        self.transit(start, z + 0.06, yaw, exclude=(name,))
        arm.set_opening(0.07)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.5, open_to=0.07, xy_first=True)
        stop = start + u * dist
        arm.goto([stop[0], stop[1], z], yaw=yaw, tol=0.006, max_n=60, vmax=0.4, open_to=0.07)
        cur = arm.pos()
        arm.goto([cur[0] - u[0] * 0.02, cur[1] - u[1] * 0.02, z + 0.08], yaw=yaw, tol=0.02, max_n=20)
        self.refresh(moved=(name,))
        self.ent[name].moved = True

    def _drag_blocked(self, c, end, R, O):
        """Would a plate of radius R dragged from c to end (the hand right above it) run into anything?"""
        v = end - c
        dist = float(np.linalg.norm(v))
        if dist < 1e-6 or not len(O):
            return False
        u = v / dist
        q = O[:, :2] - c
        along = q @ u
        across = np.abs(q @ np.array([-u[1], u[0]]))
        seg = np.linalg.norm(q - np.outer(np.clip(along, 0.0, dist), u), axis=1)      # distance to the way itself
        under = np.linalg.norm(q, axis=1) < R                     # under its rim now (what it leans on): moving off is fine
        plate = (seg < R + 0.006) & ~under
        return bool(np.any(plate)) or self._drag_hand(c, end, O) is None

    def _drag_hand(self, c, end, O):
        """Yaw for the hand while dragging from c to end (fingers in a line along the way, or side by side across
        it): one whose wide hand sweeps clear of everything tall; None if neither does."""
        v = end - c
        dist = float(np.linalg.norm(v))
        u = v / (dist + 1e-9)
        # the hand's wide housing starts about 4 cm above the fingertips, which press on the plate's floor
        T = O[O[:, 2] > self.table_z + 0.042] if len(O) else O
        q = T[:, :2] - c
        along = q @ u
        across = np.abs(q @ np.array([-u[1], u[0]]))
        yaw_along = float(np.arctan2(u[1], u[0]))
        for yaw, la, lc in ((yaw_along, 0.104, 0.042), (yaw_along + np.pi / 2, 0.042, 0.104)):
            if not np.any((along > -la) & (along < dist + la) & (across < lc)):
                return yaw
        return None

    def drag_to(self, name, ref, rel):
        """Move a plate along the table by pressing the closed fingertips down on its flat middle and moving: it
        follows the fingers (they grip it far better than the table does). Around anything in the way if needed."""
        arm = self.arm
        e = self.ent[name]
        self.relocate(name)

        def centre(P):
            return ring_center(P, rmin=0.04, rmax=0.15)[0]
        c = centre(e.P)
        R = float(np.percentile(np.linalg.norm(e.P[:, :2] - c, axis=1), 98))
        ctr, half, surf, walls = self.target_surface(ref, "on")
        T = self.ent[ref].P
        d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
        ext = float(np.max((T[:, :2] - ctr) @ d))
        spot = ctr + d * (ext + R + 0.025)
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.006]
        if len(O):                       # something already lies there: the nearest clear spot on that side
            pp = np.array([-d[1], d[0]])
            cands = sorted(((a, b) for a in (0.0, 0.01, -0.008, 0.02) for b in (0.0, 0.01, -0.01, 0.02, -0.02, 0.03, -0.03)),
                           key=lambda ab: abs(ab[0]) + abs(ab[1]))
            for a, b in cands:
                q = spot + d * a + pp * b
                if not np.any(np.linalg.norm(O[:, :2] - q, axis=1) < R + 0.004):
                    if a or b:
                        self.log(f"  dragging {name}: the spot is taken; ({q[0]:.3f},{q[1]:.3f}) instead")
                    spot = q
                    break
        for it in range(3):
            dist = float(np.linalg.norm(spot - c))
            if dist < 0.012:
                return True
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            path = [spot]
            if self._drag_blocked(c, spot, R, O):
                orig = self._slide_blocked
                self._slide_blocked = self._drag_blocked          # the same search, with the drag's own sweep
                try:
                    w = self._slide_waypoint(c, spot, R, O)
                finally:
                    self._slide_blocked = orig
                if w is None:
                    self.log(f"  dragging {name}: no clear way" + ("" if it else "; lifting it instead"))
                    return it > 0
                path = [w, spot]
                self.log(f"  dragging {name}: around, by ({w[0]:.3f},{w[1]:.3f})")
            self.log(f"  dragging {name} {dist * 100:.0f} cm toward the {rel} of {ref} (try {it + 1})")
            for q in path:
                P = e.P
                mid = P[np.linalg.norm(P[:, :2] - c, axis=1) < 0.025]
                zf = float(np.median(mid[:, 2])) if len(mid) >= 5 else self.table_z + 0.007
                zp = zf - 0.0015                               # pads 6 mm into the plate's floor: they press on it
                yh = self._drag_hand(c, q, O)
                yaw = arm.best_yaw(yh if yh is not None else float(np.arctan2(q[1] - c[1], q[0] - c[0])), at=c)
                if arm.grip < 0 or arm.opening() > 0.01:
                    arm.set_grip(True, 6)
                self.transit(c, max(zf + 0.05, float(P[:, 2].max()) + 0.03), yaw, exclude=(name,))
                arm.goto([c[0], c[1], zp + 0.012], yaw=yaw, tol=0.004, max_n=25, vmax=0.5, xy_first=True)
                arm.goto([c[0], c[1], zp], yaw=yaw, tol=0.003, max_n=12, vmax=0.3)
                h0 = arm.pos()
                arm.goto([q[0], q[1], zp], yaw=yaw, tol=0.005, max_n=70, vmax=0.4)
                cur = arm.pos()
                e.P = e.P + np.array([cur[0] - h0[0], cur[1] - h0[1], 0.0])     # it came along with the fingers
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                self.refresh(moved=(name,))
                e.moved = True
                self.relocate(name)
                c = centre(e.P)
        return True

    def slide_to(self, name, ref, rel):
        """Push a flat thing (a plate) along the table to the rel side of ref, with the open fingers side by side
        behind it, instead of lifting it (held by its rim it tips in the hand and lands off target). If the straight
        way is blocked, push it around (two straight pushes). Returns False (nothing done) when no way is clear."""
        e = self.ent[name]
        self.relocate(name)
        P = e.P

        def centre(P):
            return ring_center(P, rmin=0.04, rmax=0.15)[0] if "plate" in e.kind.lower() else footprint_centre(P, e.kind)
        c = centre(P)
        R = float(np.percentile(np.linalg.norm(P[:, :2] - c, axis=1), 98))
        ctr, half, surf, walls = self.target_surface(ref, "on")
        T = self.ent[ref].P
        d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
        ext = float(np.max((T[:, :2] - ctr) @ d))
        spot = ctr + d * (ext + R + 0.025)
        detoured = False
        for it in range(3):
            dist = float(np.linalg.norm(spot - c))
            if dist < 0.015:
                return True
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            if self._slide_blocked(c, spot, R, O):
                w = None if detoured else self._slide_waypoint(c, spot, R, O)
                if w is None:
                    self.log(f"  sliding {name}: something is in the way; lifting it instead")
                    return it > 0
                detoured = True
                self.log(f"  sliding {name}: the straight way is blocked; around it, first to ({w[0]:.3f},{w[1]:.3f})")
                self._push_flat(name, c, w, R)
            else:
                self.log(f"  sliding {name} {dist * 100:.0f} cm toward the {rel} of {ref} (push {it + 1})")
                self._push_flat(name, c, spot, R)
            self.relocate(name)
            c = centre(e.P)
        return True

    def wedged(self, name, g):
        """Points of other things between or right at the fingers at the planned grasp (they would be pinched too)."""
        if g.get("kind") not in ("pinch", "handle"):
            return None
        S = self.others(exclude=(name,))
        if not len(S):
            return None
        o = min(0.08, (g.get("sweep") or g.get("width") or 0.056) + 0.024)
        u = np.array([np.cos(g["yaw"]), np.sin(g["yaw"])])
        v = np.array([-u[1], u[0]])
        rel = S - g["p"]
        sel = (np.abs(rel[:, :2] @ u) < o / 2 + 0.012) & (np.abs(rel[:, :2] @ v) < 0.016) & (rel[:, 2] > -0.017) & (rel[:, 2] < 0.03)
        return S[sel] if sel.sum() >= 6 else None

    def hand_hits(self, name, g):
        """Points of other things the open hand itself (its wide housing or a finger) would hit at the planned grasp."""
        if g.get("kind") not in ("pinch", "handle", "rim"):
            return None
        S = self.others(exclude=(name,))
        if not len(S):
            return None
        o = min(0.08, (g.get("sweep") or g.get("width") or 0.056) + 0.024) if g.get("kind") != "rim" else 0.08
        u = np.array([np.cos(g["yaw"]), np.sin(g["yaw"])])
        v = np.array([-u[1], u[0]])
        rel = S - g["p"]
        a = np.abs(rel[:, :2] @ u)
        b = np.abs(rel[:, :2] @ v)
        z = rel[:, 2]
        hand = (a < 0.108) & (b < 0.038) & (z > 0.03) & (z < 0.3)
        fing = (a > o / 2 - 0.004) & (a < o / 2 + 0.02) & (b < 0.016) & (z > -0.012) & (z < 0.3)
        H = S[hand | fing]
        return H if len(H) >= 8 else None

    def push_away(self, name, Q, dist=0.05):
        """Push the object straight away from Q (points of a neighbour the hand would hit) with closed fingers."""
        arm = self.arm
        e = self.ent[name]
        P = e.P
        ctr = footprint_centre(P)
        d = ctr - Q[:, :2].mean(0)
        d /= np.linalg.norm(d) + 1e-9
        O = self.others(exclude=(name,))
        O = O[(O[:, 2] > self.table_z + 0.006) & (np.linalg.norm(O[:, :2] - ctr, axis=1) < 0.3)]
        r = float(np.max((ctr - P[:, :2]) @ d))
        start = ctr - d * (r + 0.025)
        F = P[:, :2] + d * dist
        if len(O):
            room = float(np.min(np.linalg.norm(O[:, :2] - start, axis=1)))
            ahead = float(np.min(np.linalg.norm(O[:, None, :2] - F[None, :: max(1, len(F) // 200)], axis=2)))
            if room < 0.015 or ahead < 0.01:
                self.log(f"  the hand would hit something next to {name}, and there is no room to push it away")
                return False
        self.log(f"  the hand would hit something next to {name}: pushing it {dist * 100:.0f} cm away first")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = max(self.table_z + 0.012, float(P[:, 2].min()) + 0.008)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(name,))
        zs = max(top + 0.05, float(P[:, 2].max()) + 0.05)
        arm.goto([start[0], start[1], max(zs, min(cur[2], zs + 0.1))], yaw=yaw, tol=0.02, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.6, xy_first=True)
        p0 = arm.pos()
        endp = start + d * (dist + 0.025)
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.006, max_n=40, vmax=0.5)
        moved = float((arm.pos() - p0)[:2] @ d) - 0.025
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.015, cur[1] - d[1] * 0.015, zs], yaw=yaw, tol=0.02, max_n=25)
        arm.set_grip(False, 4)
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(name,))
        return True

    def slide_free(self, name, Q):
        """The object is pressed against another (Q: the other's points where a finger must go): push it a few cm
        along its own length, away from that other thing, with closed fingers, so that a finger fits beside it."""
        arm = self.arm
        e = self.ent[name]
        P = e.P
        ctr = footprint_centre(P)
        Qc = Q[:, :2].mean(0)
        X = P[:, :2] - P[:, :2].mean(0)
        w, V = np.linalg.eigh(X.T @ X)
        d0 = V[:, 1] if w[1] > 1.5 * w[0] else (ctr - Qc) / (np.linalg.norm(ctr - Qc) + 1e-9)
        dist = 0.045
        O = self.others(exclude=(name,))
        O = O[(O[:, 2] > self.table_z + 0.006) & (np.linalg.norm(O[:, :2] - ctr, axis=1) < 0.25)]
        best = None
        for d in (d0, -d0):                    # the way that takes it farther from what it is pressed against
            r = float(np.max((ctr - P[:, :2]) @ d))
            start = ctr - d * (r + 0.025)
            room = float(np.min(np.linalg.norm(O[:, :2] - start, axis=1))) if len(O) else 1.0
            F = P[:, :2] + d * dist
            gap = float(np.min(np.linalg.norm(Q[:, None, :2] - F[None, :: max(1, len(F) // 200)], axis=2)))
            key = (room >= 0.015, gap)
            if best is None or key > best[0]:
                best = (key, d, r, start, room, gap)
        (ok, gap), d, r, start, room, _ = best
        if not ok:
            self.log(f"  {name} is pressed against something, and there is no room to push it free")
            return False
        self.log(f"  {name} is pressed against something where a finger must go: pushing it {dist*100:.0f} cm along its length first")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = max(self.table_z + 0.012, float(P[:, 2].min()) + 0.008)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(name,))
        zs = max(top + 0.05, float(P[:, 2].max()) + 0.05)
        arm.goto([start[0], start[1], max(zs, min(cur[2], zs + 0.1))], yaw=yaw, tol=0.02, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.6, xy_first=True)
        p0 = arm.pos()
        endp = start + d * (dist + 0.025)
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.006, max_n=40, vmax=0.5)
        moved = float((arm.pos() - p0)[:2] @ d) - 0.025
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.015, cur[1] - d[1] * 0.015, zs], yaw=yaw, tol=0.02, max_n=25)
        arm.set_grip(False, 4)
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(name,))
        return True

    def _hanging(self, sc, zmin, static=None):
        """Points of what the fingers hold, as seen in the look sc: the connected piece next to the grip site, inside
        the hand's column, above zmin (and not part of the static scene, when given)."""
        Hm = self.held_points()
        gp = self.arm.pos()
        r = float(np.max(np.linalg.norm(Hm[:, :2] - gp[:2], axis=1))) + 0.05
        Q = sc.P[(np.linalg.norm(sc.P[:, :2] - gp[:2], axis=1) < r) & (sc.P[:, 2] < gp[2] + 0.01) & (sc.P[:, 2] > zmin)]
        if static is not None and len(static) and len(Q):
            Q = Q[~np.isfinite(cKDTree(static).query(Q, k=1, distance_upper_bound=0.006)[0])]
        if len(Q) < 30:
            return None
        pairs = cKDTree(Q).query_pairs(0.012, output_type="ndarray")
        comp = vscene._components(len(Q), pairs)
        d, j = cKDTree(Q).query(Hm, k=1, distance_upper_bound=0.01)
        seed = set(comp[j[np.isfinite(d)]].tolist()) | set(comp[np.linalg.norm(Q - gp, axis=1) < 0.04].tolist())
        if not seed:
            return None
        New = Q[np.isin(comp, list(seed))]
        return New if len(New) >= 30 and np.ptp(New[:, 2]) < 0.25 else None

    def _set_model(self, Pw):
        gp = self.arm.pos()
        bottom = Pw[:, 2].min()
        Both = np.concatenate([Pw, np.c_[Pw[:, :2], np.full(len(Pw), bottom)]])
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        self.held["local"] = (Both - gp) @ Rz

    def remodel_held(self, P0):
        """Right after lifting: what hangs under the hand, as the cameras see it now, becomes the held object's model
        when it shows more of the object than the first view did (a far or half-hidden object was seen only in part),
        or when it hangs lower than the model (a plate held by its rim tips down)."""
        sc = getattr(self, "_lift_look", None)
        if sc is None or len(sc.P) < 30:
            return
        Hm = self.held_points()
        own = Hm[: len(Hm) // 2]
        static = self.S[~np.isfinite(cKDTree(P0).query(self.S, k=1, distance_upper_bound=0.01)[0])]
        New = self._hanging(sc, self.support_z(P0) + 0.008, static)
        if New is None:
            return
        flat = np.ptp(own[:, 2]) < 0.03
        if New[:, 2].min() < Hm[:, 2].min() - (0.02 if flat else 0.035) and len(New) > 0.5 * len(own):
            self._set_model(New)
            self.log(f"  held {self.held['name']}: hangs {100 * (Hm[:, 2].min() - New[:, 2].min()):.1f} cm lower than it stood: model from the view after lifting")
            return
        if len(New) < 0.8 * len(own):
            return
        Both = np.unique(np.round(np.vstack([own, New]) / 0.004).astype(np.int64), axis=0) * 0.004
        if len(Both) < 1.15 * len(own):
            return
        self._set_model(np.vstack([Both, own[own[:, 2] < own[:, 2].min() + 0.002]]))
        self.log(f"  held {self.held['name']}: model rebuilt from the view after lifting ({len(own)} -> {len(Both)} points)")

    def rehang(self, surf):
        """Over the target, before letting go: does the held thing hang lower than its model? Then what the cameras
        see hanging from the fingers becomes the model."""
        sc = self.look()
        if len(sc.P) < 30:
            return False
        Hm = self.held_points()
        own = Hm[: len(Hm) // 2]
        New = self._hanging(sc, surf + 0.008)
        if New is None or New[:, 2].min() > Hm[:, 2].min() - (0.02 if np.ptp(own[:, 2]) < 0.03 else 0.035):
            return False
        self._set_model(New)
        self.log(f"  held {self.held['name']} hangs {100 * (Hm[:, 2].min() - New[:, 2].min()):.1f} cm lower than modelled: taking what is seen")
        return True

    def relocate(self, name, search=0.10):
        """Has this entity been pushed since it was last seen? If its points no longer match the current view, slide its
        shape over the view to where it fits now (an arm passing by can bump a light bowl)."""
        e = self.ent[name]
        if any(k in e.kind.lower() for k in ("basket", "tray", "caddy", "compartment", "cabinet", "drawer", "stove", "rack", "microwave")):
            return                                 # big things do not get bumped aside
        S = self.S
        if self.held and len(S):                   # everything in view but the held object itself
            S = S[~np.isfinite(cKDTree(self.held_points()).query(S, k=1, distance_upper_bound=0.015)[0])]
        if len(S) < 30 or len(e.P) < 20:
            return
        tree = cKDTree(S)
        R = e.P[:: max(1, len(e.P) // 400)]

        def score(t):
            return int(np.isfinite(tree.query(R + t, k=1, distance_upper_bound=0.008)[0]).sum())
        s0 = score(np.zeros(3))
        if os.environ.get("K9D_DEBUG_RELOC"):
            print(f"    relocate {name}: support {s0}/{len(R)}")
        if s0 > 0.8 * len(R):
            return
        best, bt = s0, np.zeros(3)
        for dx in np.arange(-search, search + 1e-9, 0.01):
            for dy in np.arange(-search, search + 1e-9, 0.01):
                t = np.array([dx, dy, 0.0])
                sc_ = score(t)
                if sc_ > best:
                    best, bt = sc_, t
        for step in (0.005, 0.0025):
            for _ in range(2):
                cands = [bt + np.array([i * step, j * step, 0.0]) for i in (-1, 0, 1) for j in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        if os.environ.get("K9D_DEBUG_RELOC"):
            print(f"    relocate {name}: best {best}/{len(R)} at {np.round(bt, 3)}")
        if best < 0.5 * len(R) or best < 1.6 * s0 + 10 or np.linalg.norm(bt) < 0.008:
            return
        moved = e.P + bt
        d, j = tree.query(moved, k=1, distance_upper_bound=0.008)
        core = S[np.unique(j[np.isfinite(d)])]
        d2, _ = cKDTree(core).query(S, k=1, distance_upper_bound=0.008)
        lo, hi = moved.min(0) - 0.02, moved.max(0) + 0.02
        newP = S[np.isfinite(d2) & np.all(S > lo, axis=1) & np.all(S < hi, axis=1)]
        e.P = newP if len(newP) >= 0.5 * len(e.P) else moved
        e.moved = True
        self.log(f"  {name} has moved by ({bt[0]*100:.1f},{bt[1]*100:.1f}) cm since it was seen: following it")

    def support_z(self, P):
        """Height of whatever an object stands on: the highest other point right under its footprint, or the table."""
        S = self.S
        if not len(S):
            return self.table_z
        lo = P[:, 2].min()
        foot = P[P[:, 2] < lo + 0.01][:, :2]
        if not len(foot):
            return self.table_z
        sel = (S[:, 2] < lo - 0.004) & (S[:, 2] > lo - 0.06)
        cand = S[sel]
        if not len(cand):
            return self.table_z
        d, _ = cKDTree(foot).query(cand[:, :2], k=1)
        under = cand[d < 0.01]
        return float(under[:, 2].max()) if len(under) else self.table_z

    # ---------------------------------------------------------------- place
    def target_surface(self, name, mode):
        """(centre xy, half extents, surface z, walls) for putting something on/in an entity."""
        T = self.ent[name].P
        kind = self.ent[name].kind.lower()
        if "drawer" in kind:
            ctr, half, floor, Q = self.drawer_inside(name)
            return ctr, half, floor, None
        if "cabinet" in kind:
            # the cabinet's lid: the highest big flat layer of the whole cabinet (whatever part of it the planner named)
            from vfixtures import group_of
            G = group_of(self.others(), T)
            if len(G) < 30:
                G = T
            z = G[:, 2]
            bins = np.arange(z.min(), z.max() + 0.012, 0.006)
            hh, e = np.histogram(z, bins=bins)
            big = np.where(hh > 0.3 * hh.max())[0]
            topz = (e[big[-1]] + e[big[-1] + 1]) / 2 if len(big) else float(np.percentile(T[:, 2], 95))
            # the lid is a wide flat layer: the highest layer covering at least 150 cm2 (not a rack's thin top bars)
            found = False
            for bi in np.where(hh > 0.1 * hh.max())[0][::-1]:
                zc = (e[bi] + e[bi + 1]) / 2
                Lp = G[np.abs(z - zc) < 0.008]
                if len(np.unique(np.floor(Lp[:, :2] / 0.01).astype(int), axis=0)) >= 150:
                    topz, found = zc, True
                    break
            if not found:
                # what was named has no lid (the planner pointed at something else standing by): the cabinet is the
                # nearby thing with a wide flat top, well above the table
                O = self.others()
                O = O[(O[:, 2] > self.table_z + 0.08) & (np.linalg.norm(O[:, :2] - T[:, :2].mean(0), axis=1) < 0.5)]
                if len(O) > 30:
                    zb = np.arange(O[:, 2].min(), O[:, 2].max() + 0.012, 0.006)
                    h2, e2 = np.histogram(O[:, 2], bins=zb)
                    best = None
                    for bi in np.where(h2 > 20)[0]:
                        zc = (e2[bi] + e2[bi + 1]) / 2
                        Lp = O[np.abs(O[:, 2] - zc) < 0.008]
                        cells = len(np.unique(np.floor(Lp[:, :2] / 0.01).astype(int), axis=0))
                        if cells >= 150 and (best is None or cells > best[0]):
                            best = (cells, zc)
                    if best is not None:
                        topz = best[1]
                        G = O
                        z = G[:, 2]
                        self.log(f"  cabinet top {name}: what was named has no lid; the wide flat top at z {topz:.3f} nearby instead")
            lid = G[np.abs(z - topz) < 0.008]
            if len(lid) > 30:                    # the lid itself: the biggest solid flat piece at that height
                from scipy import ndimage
                cell = 0.01
                l0 = lid[:, :2].min(0) - 0.02
                ij = ((lid[:, :2] - l0) / cell).astype(int)
                occ = np.zeros(ij.max(0) + 3, bool)
                occ[ij[:, 0], ij[:, 1]] = True
                occ = ndimage.binary_closing(occ, iterations=1)
                core = ndimage.binary_erosion(occ, iterations=2)      # thin joins and strips (a rack's edge) go
                labc, kc = ndimage.label(core)
                if kc:
                    bigc = np.argmax(ndimage.sum(core, labc, range(1, kc + 1))) + 1
                    keep = ndimage.binary_dilation(labc == bigc, iterations=2) & occ
                    sel = keep[ij[:, 0], ij[:, 1]]
                    if sel.sum() > 30:
                        lid = lid[sel]
            if len(lid) > 30:
                lo2, hi2 = lid[:, :2].min(0), lid[:, :2].max(0)
                self.log(f"  cabinet top {name}: lid z {topz:.3f} x {lo2[0]:.3f}..{hi2[0]:.3f} y {lo2[1]:.3f}..{hi2[1]:.3f}")
                return (lo2 + hi2) / 2, np.maximum((hi2 - lo2) / 2 - 0.05, 0.005), float(np.percentile(lid[:, 2], 90)), None
        if "compartment" in kind or ("caddy" in kind and mode == "in"):
            r = self.compartment(name)
            if r is not None:
                return r
        if "basket" in kind or "tray" in kind:
            # the whole basket (the planner may name only part of it): its rim's rectangle and its floor
            import cv2
            from vfixtures import group_of
            G = group_of(self.others(exclude=[n for n in self.ent if n != name]), T, box=0.2)
            lo_t, hi_t = T.min(0) - 0.04, T.max(0) + 0.04       # more of the basket, not things leaning on it
            G = G[np.all((G[:, :2] > lo_t[:2]) & (G[:, :2] < hi_t[:2]), axis=1)]
            if len(G) > len(T):
                T = G
            rimz = np.percentile(T[:, 2], 97)
            rim = T[T[:, 2] > rimz - 0.02]
            (cx, cy), (w, h), ang = cv2.minAreaRect((rim[:, :2] * 1000).astype(np.float32))
            c = np.array([cx, cy]) / 1000.0
            th = np.radians(ang)
            ax = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
            loc = (T[:, :2] - c) @ ax
            inner = np.all(np.abs(loc) < np.maximum(np.array([w, h]) / 2000.0 - 0.02, 0.01), axis=1)
            floor = float(np.percentile(T[inner, 2], 10)) if inner.sum() > 10 else T[:, 2].min()
            halfw = np.maximum(np.array([w, h]) / 2000.0 - 0.045, 0.005)
            self.log(f"  basket {name}: entity {len(self.ent[name].P)} group {len(G)} rim z {rimz:.3f} rect c ({c[0]:.3f},{c[1]:.3f}) {w:.0f}x{h:.0f} mm floor {floor:.3f}")
            half = np.abs(ax) @ halfw
            return c, half, floor, T[~inner]
        lo, hi = T.min(0), T.max(0)
        ctr = (lo[:2] + hi[:2]) / 2
        half = (hi[:2] - lo[:2]) / 2
        container = mode == "in" or any(k in kind for k in ("basket", "bowl", "tray", "caddy", "box", "drawer", "pan", "pot"))
        if container:
            c, top = ring_center(T) if any(k in kind for k in ("bowl", "pan", "pot")) else (ctr, None)
            inner = np.all(np.abs(T[:, :2] - c) < np.maximum(half - 0.025, 0.01), axis=1)
            floor = float(np.percentile(T[inner, 2], 15)) if inner.sum() > 10 else lo[2]
            walls = T[~inner]
            return c, np.maximum(half - 0.04, 0.005), floor, walls
        # a flat surface: its top layer
        topz = float(np.percentile(T[:, 2], 95))
        layer = T[T[:, 2] > topz - 0.012]
        lo2, hi2 = layer[:, :2].min(0), layer[:, :2].max(0)
        ctr2 = (lo2 + hi2) / 2
        if "burner" in kind or "stove" in kind:     # a burner: the middle of its own points
            ctr2 = np.median(T[:, :2], axis=0)
        if "plate" in kind:                         # a plate: the centre of its whole rim circle (as seen now)
            from vfixtures import group_of
            G = group_of(self.others(exclude=[n for n in self.ent if n != name]), T, box=0.12)
            G = G[(G[:, 2] < T[:, 2].max() + 0.008) & (np.linalg.norm(G[:, :2] - T[:, :2].mean(0), axis=1) < 0.13)]
            ctr2 = ring_center(np.vstack([T, G]) if len(G) else T, rmin=0.04, rmax=0.15)[0]
        return ctr2, np.maximum((hi2 - lo2) / 2 - 0.03, 0.005), topz, None

    def compartment(self, name):
        """A holder with compartments (a desk caddy): find its compartments from above (the low areas its walls
        enclose) and pick the one the instruction means ("back", "front", "left", "right": as the cameras look at the
        table, back = away from them, left = their left), else the one the planner's marks fall in."""
        import cv2
        from scipy import ndimage
        from vfixtures import group_of
        T = self.ent[name].P
        # what the cameras see now, plus the first view (the arm may hide part of the holder now; holders stay put)
        now = self.others()
        first = np.vstack([self.scene.P, getattr(self, "seen_extra", np.zeros((0, 3)))])
        if len(now):
            dd, _ = cKDTree(now).query(first, k=1, distance_upper_bound=0.006)
            first = first[~np.isfinite(dd)]
        C = group_of(np.vstack([now, first]), T, box=0.3)
        C = C[C[:, 2] > self.table_z + 0.004]
        if os.environ.get("K9D_DUMP_HOLDER"):
            np.save(os.environ["K9D_DUMP_HOLDER"], np.r_[C, [[self.table_z, 0, 0]]])
        if len(C) < 200:
            self.log(f"  compartments of {name}: holder not found ({len(C)} points)")
            return None
        (cx, cy), (w, h), ang = cv2.minAreaRect((C[:, :2] * 1000).astype(np.float32))
        c0 = np.array([cx, cy]) / 1000.0
        th = np.radians(ang)
        ax = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])    # columns: the holder's own axes
        uv = (C[:, :2] - c0) @ ax
        cell = 0.008
        lo = np.array([-w, -h]) / 2000.0
        n = np.maximum(np.ceil(np.array([w, h]) / 1000.0 / cell).astype(int), 1)
        ij = np.clip(((uv - lo) / cell).astype(int), 0, n - 1)
        top = np.full(n, -np.inf)
        np.maximum.at(top, (ij[:, 0], ij[:, 1]), C[:, 2])
        seen = np.isfinite(top)
        zf = float(np.percentile(top[seen], 10)) if seen.any() else self.table_z
        wall = top > max(self.table_z + 0.045, zf + 0.035)      # walls stand well above the compartments' floors
        wall = ndimage.binary_dilation(wall, iterations=1)       # close small gaps in thin walls
        lab, k = ndimage.label(~wall)
        comps = []
        for q in range(1, k + 1):
            cells = np.argwhere(lab == q)
            if len(cells) < 6:
                continue
            a0, a1 = cells.min(0), cells.max(0) + 1
            if a0[0] == 0 and a1[0] == n[0] and a0[1] == 0 and a1[1] == n[1]:
                continue
            if min(a1 - a0) * cell + 2 * cell < 0.035:                  # a gap along a wall, not a compartment
                continue
            ulo, uhi = lo + a0 * cell - cell, lo + a1 * cell + cell      # undo the wall growth
            inside = np.all((uv > ulo) & (uv < uhi), axis=1)
            fl = float(np.percentile(C[inside, 2], 15)) if inside.sum() > 10 else self.table_z + 0.01
            cu = (ulo + uhi) / 2
            corners = np.array([[ulo[0], ulo[1]], [ulo[0], uhi[1]], [uhi[0], ulo[1]], [uhi[0], uhi[1]]]) @ ax.T + c0
            comps.append(dict(c=cu @ ax.T + c0, half_uv=(uhi - ulo) / 2, lo=corners.min(0), hi=corners.max(0),
                              floor=fl, inside=inside, n=len(cells)))
        if not comps:
            self.log(f"  compartments of {name}: none found in a {w/10:.0f}x{h/10:.0f} cm holder ({k} open areas)")
            return None
        words = (getattr(self, "instruction", "") or "").lower().replace(",", " ").split()
        pick = None
        rules = {"back": lambda m: -m["hi"][0], "front": lambda m: m["lo"][0],
                 "left": lambda m: -m["hi"][1], "right": lambda m: m["lo"][1]}
        for wd in ("back", "front", "left", "right"):
            if wd in words or wd + "most" in words:
                pick = max(comps, key=rules[wd])
                why = wd
                break
        if pick is None:                      # no side named: where the planner's marks lie (or the biggest)
            d, j = cKDTree(C).query(T, k=1)
            mine = np.zeros(len(C), bool)
            mine[j[d < 0.01]] = True
            pick = max(comps, key=lambda m: (int(np.sum(m["inside"] & mine)), m["n"]))
            why = "marks"
        for m in comps:
            self.log(f"  compartment of {name}: centre ({m['c'][0]:.3f},{m['c'][1]:.3f}) size {m['half_uv'][0]*200:.0f}x{m['half_uv'][1]*200:.0f} cm floor {m['floor']:.3f}" + ("  <- " + why if m is pick else ""))
        hw = np.maximum(pick["half_uv"] - 0.012, 0.004)
        half = np.abs(ax) @ hw
        long_ax = ax[:, int(np.argmax(pick["half_uv"]))]
        self._opening = getattr(self, "_opening", {})
        self._opening[name] = (float(np.arctan2(long_ax[1], long_ax[0])), float(pick["half_uv"].max() / max(pick["half_uv"].min(), 1e-3)),
                               float(pick["half_uv"].max()), float(pick["half_uv"].min()))
        return pick["c"], half, pick["floor"], C[~pick["inside"]]

    def find_again(self, name):
        """Where did it go? Its shape, set down on the table, slid over the whole current view to where it fits best."""
        e = self.ent[name]
        S = self.S
        if len(S) < 30 or len(e.P) < 20:
            return False
        R = e.P[:: max(1, len(e.P) // 300)].copy()
        R[:, 2] += (self.table_z + 0.002) - R[:, 2].min()
        R[:, :2] -= R[:, :2].mean(0)
        tree = cKDTree(S)

        def score(t):
            return int(np.isfinite(tree.query(R + t, k=1, distance_upper_bound=0.01)[0]).sum())
        lo, hi = self.scene.bounds
        best, bt = 0, None
        for x in np.arange(lo[0], hi[0], 0.02):
            for y in np.arange(lo[1], hi[1], 0.02):
                t = np.array([x, y, 0.0])
                sc_ = score(t)
                if sc_ > best:
                    best, bt = sc_, t
        if bt is None or best < 0.45 * len(R):
            return False
        for step in (0.01, 0.005, 0.0025):
            for _ in range(2):
                cands = [bt + np.array([i * step, j * step, 0.0]) for i in (-1, 0, 1) for j in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        moved = e.P - np.r_[e.P[:, :2].mean(0), 0.0] + np.r_[bt[:2], (self.table_z + 0.002) - e.P[:, 2].min()]
        d, j = tree.query(moved, k=1, distance_upper_bound=0.01)
        core = S[np.unique(j[np.isfinite(d)])]
        d2, _ = cKDTree(core).query(S, k=1, distance_upper_bound=0.008)
        lo2, hi2 = moved.min(0) - 0.02, moved.max(0) + 0.03
        newP = S[np.isfinite(d2) & np.all(S > lo2, axis=1) & np.all(S < hi2, axis=1)]
        e.P = newP if len(newP) >= 0.5 * len(e.P) else moved
        e.moved = True
        self.log(f"  {name} found again at ({bt[0]:.3f},{bt[1]:.3f}) on the table ({best}/{len(R)} points fit)")
        return True

    def placed_ok(self, name, target, mode):
        """After letting go: does the object now rest on/in the target, as the cameras see it?"""
        self.refresh(moved=(name,))
        self.relocate(name)
        P = self.ent[name].P
        if len(P) < 10:
            return True                       # not seen: no grounds to redo anything
        c = footprint_centre(P, self.ent[name].kind)
        try:
            ctr, half, surf, walls = self.target_surface(target, mode)
        except Exception:
            return True
        # is anything really there now, where the object is thought to be? (its parts standing above the surface:
        # the surface itself would match a thin object's underside)
        up = P[P[:, 2] > surf + 0.012]
        if len(up) >= 10 and len(self.S):
            sup = float(np.mean(np.isfinite(cKDTree(self.S).query(up, k=1, distance_upper_bound=0.01)[0])))
            if sup < 0.35:
                self.log(f"  check {name} {mode} {target}: nothing there where it should be ({sup:.0%} of it seen): MISSED")
                self.find_again(name)
                return False
        off = np.abs(c - ctr) - (np.asarray(half) + 0.03)
        zb = float(np.percentile(P[:, 2], 5))
        inside = bool(np.all(off <= 0))
        height = (zb > surf - 0.03) and (zb < surf + (0.06 if mode == "in" else 0.04))
        self.log(f"  check {name} {mode} {target}: centre ({c[0]:.3f},{c[1]:.3f}) vs ({ctr[0]:.3f},{ctr[1]:.3f}) +-({half[0]:.3f},{half[1]:.3f}), "
                 f"bottom {zb:.3f} vs surface {surf:.3f}: {'looks right' if inside and height else 'MISSED'}")
        return inside and height

    def free_spot(self, center, half, surf, exclude, walls=None, rot=0.0):
        """Where to put the held object's centre near center (within half) so that its footprint (turned by rot, as
        it will be put down) keeps clear of everything else."""
        H = self.held_points()
        foot = H[:, :2] - footprint_centre(H, self.ent[self.held["name"]].kind)
        if rot:
            cr, sr = np.cos(rot), np.sin(rot)
            foot = foot @ np.array([[cr, -sr], [sr, cr]]).T
        hh = float(np.ptp(H[:, 2]))
        O = self.others(exclude=exclude)
        O = O[(O[:, 2] > surf + 0.006) & (O[:, 2] < surf + 0.25)]
        if walls is not None and len(walls):
            O = np.concatenate([O, walls[(walls[:, 2] > surf + 0.004) & (walls[:, 2] < surf + hh + 0.02)]])
        O = O[np.all(np.abs(O[:, :2] - center) < half + 0.15, axis=1)][:, :2] if len(O) else O
        if not len(O):
            return center
        tree = cKDTree(O)
        fs = foot[:: max(1, len(foot) // 300)]
        best, bkey = center, None
        for dx in np.linspace(-half[0], half[0], 9):
            for dy in np.linspace(-half[1], half[1], 9):
                c = center + np.array([dx, dy])
                clear = float(np.min(tree.query(fs + c, k=1)[0]))
                key = (clear > 0.012, -np.hypot(dx, dy) if clear > 0.012 else clear)
                if bkey is None or key > bkey:
                    best, bkey = c, key
        return best

    def place(self, target, mode="on", drop=0.012, slot=None, rel=None):
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        hname = self.held["name"]
        kind_t = self.ent[target].kind.lower()
        movable_t = "drawer" not in kind_t and "cabinet" not in kind_t and "compartment" not in kind_t
        ctr, half, surf, walls = self.target_surface(target, mode)
        if rel is None and any(k in kind_t for k in ("basket", "tray", "plate", "bowl")):
            # look at the whole container from above it first (the first view may have seen only part of it, and an
            # arm passing by may have pushed it since)
            hi0 = self.held_info()
            Tt0 = self.ent[target].P                 # the held thing must hang clear above the container's rim
            z_look = max(surf + 0.18, float(Tt0[:, 2].max()) - hi0["bottom"] + 0.04)
            self.transit(ctr - hi0["off"], max(z_look, arm.pos()[2]), arm.yaw())
            self.refresh()
            self.relocate(target)
            ctr, half, surf, walls = self.target_surface(target, mode)
        elif movable_t:
            self.relocate(target)
            ctr, half, surf, walls = self.target_surface(target, mode)
        if rel is not None:                     # next to the target, on the same support
            T = self.ent[target].P
            d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
            ext = float(np.max((T[:, :2] - ctr) @ d))
            H = self.held_points()
            reach_back = float(np.max((footprint_centre(H, self.ent[hname].kind) - H[:, :2]) @ d))   # held part toward the target
            ctr = ctr + d * (ext + max(reach_back, 0.01) + 0.018)
            surf = self.support_z(T)
            half = np.array([0.02, 0.02])
            walls = None
        kt = self.ent[target].kind.lower()
        half_orig = np.array(half, float)
        single = rel is None and mode == "on" and any(k in kt for k in ("burner", "stove", "plate"))
        far_out = False
        if rel is None and any(k in kt for k in ("burner", "stove")) and self.reach(ctr, surf + 0.15) > 0.72:
            # the target is at the edge of what the arm can reach: use its near side
            r = ctr - self.base_xy
            r = r / (np.linalg.norm(r) + 1e-9)
            room = float(np.abs(r) @ half_orig) * (0.6 if single else 0.8)
            sh = min(room, self.reach(ctr, surf + 0.15) - 0.72)
            if sh > 0.005:
                ctr = ctr - r * sh
                far_out = True
                self.log(f"  {target} is far out: aiming {sh * 100:.1f} cm nearer the arm")
        if single:
            half = np.minimum(half, 0.015)
        if slot is not None and slot[1] > 1:
            ax = int(np.argmax(half_orig))
            off = np.zeros(2)
            sp = min(2 * half_orig[ax] / slot[1], 0.08)
            slot_turn = None
            if single:                            # two things on one burner or plate: side by side, not on top of each other,
                Hh = self.held_points()[:, :2]    # each turned so that its narrow side lies along the same line
                (_, _), (rw, rh), ra = cv2.minAreaRect(Hh.astype(np.float32))
                th = np.radians(ra)
                narrow_dir = th if rw <= rh else th + np.pi / 2       # direction across the held thing's narrow side
                wn = float(min(rw, rh))
                if not hasattr(self, "_slot_axis"):
                    self._slot_axis = {}
                if far_out:                       # far out: side by side across the reach, both on the near side
                    r = ctr - self.base_xy
                    self._slot_axis.setdefault(target, int(np.argmin(np.abs(r))))
                ax = self._slot_axis.setdefault(target, int(np.argmin(np.ptp(Hh, axis=0))))
                slot_turn = ((ax * np.pi / 2 - narrow_dir) + np.pi / 2) % np.pi - np.pi / 2
                self._slot_w = max(getattr(self, "_slot_w", 0.0), wn)
                sp = self._slot_w + 0.008
            off[ax] = (slot[0] - (slot[1] - 1) / 2) * sp
            ctr = ctr + off
            half = np.minimum(half, half_orig / slot[1])
        else:
            slot_turn = None
        hi = self.held_info()
        yaw = arm.yaw()
        rots = [0.0, np.pi / 2, -np.pi / 2]
        align = None
        if mode == "in" and rel is None and any(k in kind_t for k in ("compartment", "caddy", "drawer", "rack", "slot")):
            # a long narrow opening (a caddy slot, a drawer): turn the held object's long side along it
            T = self.ent[target].P
            topz = np.percentile(T[:, 2], 90)
            rim = T[T[:, 2] > topz - 0.02][:, :2]
            H = self.held_points()[:, :2]
            def axis(Q):
                Q = Q - Q.mean(0)
                w, v = np.linalg.eigh(Q.T @ Q)
                return float(np.arctan2(v[1, 1], v[0, 1])), float(np.sqrt(w[1] / max(w[0], 1e-9)))
            if len(rim) > 10 and len(H) > 10:
                at, rt = axis(rim)
                if target in getattr(self, "_opening", {}):     # a compartment found from above: its own long side
                    at, rt = self._opening[target][:2]
                ah, rh = axis(H)
                if rt > 1.5 and rh > 1.4:
                    d = (at - ah + np.pi / 2) % np.pi - np.pi / 2
                    rots = [d, d + np.pi, d - np.pi]
                    align = d
        if align is not None and target in getattr(self, "_opening", {}):
            # a snug compartment: the held thing (turned to fit) may move only as far as it still fits
            at, _, hl, hs = self._opening[target]
            H = self.held_points()
            fp = H[:, :2] - footprint_centre(H, self.ent[hname].kind)
            ca, sa = np.cos(align), np.sin(align)
            fp = fp @ np.array([[ca, -sa], [sa, ca]]).T
            u = np.array([np.cos(at), np.sin(at)])
            v = np.array([-u[1], u[0]])
            el, es = float(np.ptp(fp @ u)) / 2, float(np.ptp(fp @ v)) / 2
            al, as_ = max(hl - el - 0.004, 0.002), max(hs - es - 0.004, 0.002)
            half = np.abs(np.c_[u, v]) @ np.array([al, as_])
            self.log(f"  snug fit in {target}: opening {hl*200:.0f}x{hs*200:.0f} cm, held {el*200:.0f}x{es*200:.0f} cm -> room {al*100:.1f},{as_*100:.1f} cm")
        if slot_turn is not None and align is None and abs(slot_turn) > np.radians(8):
            rots = [slot_turn, slot_turn + np.pi, slot_turn - np.pi]
            align = slot_turn
            self.log(f"  turning {hname} by {np.degrees(slot_turn):.0f} deg so it stands narrow side by side")
        xy = self.free_spot(ctr, half, surf, exclude=(target,), walls=walls, rot=align or 0.0)
        best = None
        for rot in rots:
            cr, sr = np.cos(rot), np.sin(rot)
            off = np.array([[cr, -sr], [sr, cr]]) @ hi["off"]
            q = abs(arm.q7_pred(yaw + rot, xy - off))
            key = (q > arm.Q7_LIM, abs(rot) > 0 if align is None else 0, q)
            if best is None or key < best[0]:
                best = (key, rot, off)
        _, rot, off = best
        if align is not None:
            self.log(f"  turning {hname} by {np.degrees(rot):.0f} deg to line it up with {target}")
        yaw = yaw + rot
        goal_xy = xy - off
        z_release = surf + drop - hi["bottom"]
        # nothing under the held object's outline may be higher than planned
        H = self.held_points()
        gp = arm.pos()
        cr, sr = np.cos(rot), np.sin(rot)
        F = (H[:, :2] - gp[:2]) @ np.array([[cr, -sr], [sr, cr]]).T + goal_xy
        if mode == "in":                   # into a container: its walls may come close to the outline, its floor may not
            F = goal_xy + 0.7 * (F - goal_xy)
        T = self.others(exclude=() if mode == "on" else ())
        T = T[T[:, 2] < gp[2] + hi["bottom"] - 0.04]       # only what is well below the held object (it may hang tilted)
        if len(T):
            dd, _ = cKDTree(F).query(T[:, :2], k=1)
            under = T[dd < 0.007]
            if len(under):
                zu = float(np.percentile(under[:, 2], 98))
                if zu + 0.006 - hi["bottom"] > z_release + 0.01:
                    top_u = under[np.argmax(under[:, 2])]
                    self.log(f"  under the held outline: {len(under)} pts up to z {zu:.3f}, highest at ({top_u[0]:.3f},{top_u[1]:.3f},{top_u[2]:.3f})")
                z_release = max(z_release, zu + 0.006 - hi["bottom"])
        self.log(f"  place {hname} {mode} {target}: spot ({xy[0]:.3f},{xy[1]:.3f}) surf {surf:.3f} hand ({goal_xy[0]:.3f},{goal_xy[1]:.3f},{z_release:.3f}) off ({off[0]:.3f},{off[1]:.3f}) bottom {hi['bottom']:.3f}")
        Tt = self.ent[target].P if target in self.ent else None
        z_hover = z_release + 0.05
        if Tt is not None and rel is None:
            near_t = Tt[np.linalg.norm(Tt[:, :2] - xy, axis=1) < 0.15]
            if len(near_t):                       # the held object must hang clear above the target's rim when looked at
                z_hover = max(z_hover, float(near_t[:, 2].max()) - hi["bottom"] + 0.025)
        self.transit(goal_xy, z_hover, yaw, exclude=(target,), clearance=0.025 if mode == "in" else 0.035)
        if self.rehang(surf):                  # it hangs differently than modelled: aim again with the new model
            hi = self.held_info()
            goal_xy = xy - hi["off"]
            z_release = max(z_release, surf + drop - hi["bottom"])
            z_hover = max(z_hover, z_release + 0.03)
            arm.goto([goal_xy[0], goal_xy[1], z_hover], yaw=yaw, tol=0.008, max_n=30, vmax=0.5)
        cur = arm.pos()
        if np.linalg.norm(cur[:2] - goal_xy) > 0.006:     # line up over the spot first: then the way down is quick
            arm.goto([goal_xy[0], goal_xy[1], max(cur[2], z_hover)], yaw=yaw, tol=0.005, max_n=12, vmax=0.5)
        # look at the held object itself before letting go: it may hang off where the grasp predicted
        d = self.held_offset(surf)
        if d is not None:
            goal_xy = goal_xy - d[:2]
            z_release = z_release - d[2]
            self.log(f"  held {hname} sits ({d[0]*100:.1f},{d[1]*100:.1f},{d[2]*100:.1f}) cm off its model: correcting")
            arm.goto([goal_xy[0], goal_xy[1], z_release + 0.03], yaw=yaw, tol=0.006, max_n=30, vmax=0.5)
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.004, max_n=45, vmax=0.5, settle=2, xy_first=True)
        arm.set_grip(False, 7)
        e = self.ent[hname]
        e.P = self.held_points() - np.array([0, 0, max(0.0, z_release + hi["bottom"] - surf)])
        self.held = None
        arm.tilt = 0.0
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.07], yaw=yaw, tol=0.012, max_n=25)
        self.refresh(moved=(hname,))
        return hname
