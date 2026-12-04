"""K9D 3D manipulation: grasps from any side (6 axes), putting things down in a chosen orientation (stand up, lay
down), pouring, and turning things over by re-grasping.

Everything comes from the same inputs as the rest of K9D: the two depth cameras' points, the robot's own model (joint
encoders, its kinematics and collision shapes), and the gripper's finger positions. No simulator object state.

This module is separate from the LIBERO-PRO benchmark path: official_eval never imports it (no LIBERO-PRO task needs a
grasp that is not from above), so the benchmark code stays exactly as tested.

Hand model (measured from the robot's own MuJoCo model, grip-site frame: x = the fingers' closing axis, z = the
approach axis from the palm to the fingertips, y = z cross x):
  palm      x -0.100..+0.104, y -0.032..+0.032, z -0.123..-0.031
  fingers   from the pad face (|x| = opening/2) 2.7 cm outward, y -0.010..+0.010, z -0.044..+0.009
  pads      y -0.008..+0.008, z -0.012..+0.004 (the grip site sits between the pads)
"""
import os
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as Rot

from skills import SkillError, rdown

PALM = np.array([[-0.104, -0.033, -0.125], [0.106, 0.033, -0.031]])
FINGER_T, FINGER_Y, FINGER_Z = 0.027, 0.011, (-0.045, 0.010)
PAD_Y, PAD_Z = 0.009, (-0.016, 0.006)
MAX_OPEN = 0.078


def unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) + 1e-12)


def frame(a, x):
    """Hand orientation (columns x, y, z) with approach axis a and closing axis as near x as possible (made
    perpendicular to a)."""
    a = unit(a)
    x = np.asarray(x, float) - np.dot(x, a) * a
    if np.linalg.norm(x) < 1e-6:
        x = np.cross(a, [0.0, 0.0, 1.0]) if abs(a[2]) < 0.9 else np.cross(a, [1.0, 0.0, 0.0])
    x = unit(x)
    y = np.cross(a, x)
    return np.stack([x, y, a], 1)


def rot_between(u, v):
    """The smallest rotation (matrix) that turns direction u into direction v."""
    u, v = unit(u), unit(v)
    c = float(np.dot(u, v))
    if c > 1 - 1e-9:
        return np.eye(3)
    if c < -1 + 1e-9:
        k = unit(np.cross(u, [1.0, 0, 0]) if abs(u[0]) < 0.9 else np.cross(u, [0, 1.0, 0]))
        return Rot.from_rotvec(np.pi * k).as_matrix()
    k = unit(np.cross(u, v))
    return Rot.from_rotvec(np.arccos(c) * k).as_matrix()


def hand_hits(L, opening, margin=0.004, fingers=True, palm=True):
    """Which points (in the grip-site frame) the open hand's palm or fingers would touch."""
    hit = np.zeros(len(L), bool)
    if palm:
        hit |= np.all(L >= PALM[0] - margin, axis=1) & np.all(L <= PALM[1] + margin, axis=1)
    if fingers:
        ax = np.abs(L[:, 0])
        hit |= ((ax >= opening / 2 - margin) & (ax <= opening / 2 + FINGER_T + margin) & (np.abs(L[:, 1]) <= FINGER_Y + margin)
                & (L[:, 2] >= FINGER_Z[0] - margin) & (L[:, 2] <= FINGER_Z[1] + margin))
    return hit


def hand_corners(opening):
    """Corners of the palm and both fingers, grip-site frame."""
    C = [np.array([[x, y, z] for x in PALM[:, 0] for y in PALM[:, 1] for z in PALM[:, 2]])]
    for s in (-1, 1):
        xs = (s * opening / 2, s * (opening / 2 + FINGER_T))
        C.append(np.array([[x, y, z] for x in xs for y in (-FINGER_Y, FINGER_Y) for z in FINGER_Z]))
    return np.concatenate(C)


def shape_axes(P):
    """Middle and principal axes of a point set (longest first), with the extent along each."""
    c = P.mean(0)
    X = P - c
    w, V = np.linalg.eigh(X.T @ X / max(1, len(P)))
    V = V[:, ::-1]
    ext = np.ptp(X @ V, axis=0)
    return c, V, ext


class Grasp:
    def __init__(self, p, R, opening, width, score, why=""):
        self.p, self.R, self.opening, self.width, self.score, self.why = p, R, opening, width, score, why
        self.q = None

    def __repr__(self):
        a = self.R[:, 2]
        return (f"grasp p=({self.p[0]:.3f},{self.p[1]:.3f},{self.p[2]:.3f}) approach=({a[0]:.2f},{a[1]:.2f},{a[2]:.2f}) "
                f"width {100 * self.width:.1f} cm score {self.score:.3f} {self.why}")


class Manip3D:
    """3D skills on top of a VSkills instance (its arm, its looks at the scene, its entities)."""

    def __init__(self, sk, log=None):
        self.sk = sk
        self.arm = sk.arm
        self.log = log or sk.log
        self.held = None                     # dict(name, local (points in the grip frame), R0, axis info)

    # ------------------------------------------------------------------ scene
    def table_z(self):
        return float(self.sk.table_z)

    def others(self, name):
        """Scene points that are not the entity itself (nor what is held)."""
        S = self.sk.S
        ex = [self.sk.ent[name].P] if name in self.sk.ent else []
        if self.held and self.held["name"] != name:
            ex.append(self.held_points())
        if not ex or not len(S):
            return S
        d, _ = cKDTree(np.concatenate(ex)).query(S, k=1, distance_upper_bound=0.01)
        return S[~np.isfinite(d)]

    def held_points(self):
        p, R = self.arm.pos(), self.arm.rot()
        return self.held["local"] @ R.T + p

    # ------------------------------------------------------------------ grasp search
    def grasp_candidates(self, name, mode="any", heights=(0.35, 0.5, 0.65), n_az=12, pitches=(0, 30, 60, 90)):
        """Grasps of the entity from any side. mode: 'side' (approach within 30 deg of level), 'top' (from above),
        'any'. Each: where the pads meet the thing (width between them within what the hand opens), clear of the table
        and of everything else, on the way in too, reachable by the arm without touching anything."""
        e = self.sk.ent[name]
        P = e.P
        if len(P) < 20:
            raise SkillError(f"too few points of {name} for a grasp")
        c, V, ext = shape_axes(P)
        tz = self.table_z()
        O = self.others(name)
        O = O[np.linalg.norm(O[:, :2] - c[:2], axis=1) < 0.35] if len(O) else O
        base = np.asarray(self.sk.base_xy, float)
        long_ax = V[:, 0] if ext[0] > 1.5 * ext[1] else None
        # places along the thing to hold it (an elongated thing: along its long axis; else its middle)
        if long_ax is not None:
            t = (P - c) @ long_ax
            lo, hi = np.percentile(t, [3, 97])
            centres = [c + long_ax * (lo + f * (hi - lo)) for f in heights]
        else:
            centres = [c]
        kind = self.sk.ent[name].kind.lower()
        if any(w in kind for w in ("mug", "cup", "bowl", "ramekin", "pot", "pan")):
            # a container: also by its wall, at points around its rim (the hand reaches over the wall there)
            top = P[P[:, 2] > np.percentile(P[:, 2], 92)]
            if len(top) >= 8:
                cx = top[:, :2].mean(0)
                ang = np.arctan2(top[:, 1] - cx[1], top[:, 0] - cx[0])
                for k in range(8):
                    a0 = -np.pi + 2 * np.pi * k / 8
                    sel = np.abs(np.angle(np.exp(1j * (ang - a0)))) < np.pi / 8
                    if sel.sum() >= 3:
                        q = top[sel].mean(0)
                        centres.append(q - np.array([0, 0, 0.012]))
        dirs = []
        for pit in pitches:
            if mode == "side" and pit > 30:
                continue
            if mode == "top" and pit < 60:
                continue
            if pit == 90:
                dirs.append(np.array([0.0, 0.0, -1.0]))
                continue
            for k in range(n_az):
                az = 2 * np.pi * k / n_az
                h = np.array([np.cos(az), np.sin(az), 0.0])
                dirs.append(unit(h * np.cos(np.radians(pit)) - np.array([0, 0, 1.0]) * np.sin(np.radians(pit))))
        out = []
        for ctr in centres:
            for a in dirs:
                if a[2] > -0.99:
                    # from the robot's side: the hand comes in moving away from the arm's base
                    if np.dot(a[:2], unit(ctr[:2] - base)) < -0.2:
                        continue
                for rk in range(6):
                    ang = np.pi * rk / 6
                    # closing axes perpendicular to the approach, every 30 deg
                    ref = np.cross(a, [0, 0, 1.0]) if abs(a[2]) < 0.95 else np.array([1.0, 0, 0])
                    ref = unit(ref)
                    x = np.cos(ang) * ref + np.sin(ang) * np.cross(a, ref)
                    g = self._evaluate(P, O, ctr, a, x, tz)
                    if g is not None:
                        out.append(g)
        out.sort(key=lambda g: g.score)
        return out

    def _evaluate(self, P, O, ctr, a, x, tz):
        R = frame(a, x)
        L = (P - ctr) @ R                              # the thing's points in the grip frame, grip site at ctr
        band = (np.abs(L[:, 1]) <= PAD_Y) & (L[:, 2] >= PAD_Z[0]) & (L[:, 2] <= PAD_Z[1]) & (np.abs(L[:, 0]) <= MAX_OPEN / 2)
        if band.sum() < 8:
            return None
        xs = L[band, 0]
        lo, hi = float(xs.min()), float(xs.max())
        width = hi - lo
        if width > MAX_OPEN - 0.012 or width < 0.008:
            return None
        sh = (lo + hi) / 2                             # centre the pads on what lies between them
        p = ctr + R[:, 0] * sh
        L = L - np.array([sh, 0, 0])
        opening = min(MAX_OPEN, width + 0.022)
        # the thing itself: only between the pads, never inside a finger or the palm, at the grasp and on the way in
        for d in (0.0, 0.03, 0.06, 0.10):
            if hand_hits(L + np.array([0, 0, d]), opening, margin=0.002).sum() > 3:
                return None
        # everything else: clear of the hand at the grasp and on the way in
        if len(O):
            LO = (O - p) @ R
            for d in (0.0, 0.04, 0.08, 0.12):
                if hand_hits(LO + np.array([0, 0, d]), opening, margin=0.006).sum() > 2:
                    return None
        # the table: no corner of the hand below it, here or on the way in
        Cw = hand_corners(opening) @ R.T + p
        if Cw[:, 2].min() < tz + 0.004:
            return None
        if (Cw - 0.12 * R[:, 2])[:, 2].min() < tz + 0.004:
            return None
        # how much of the pads would touch it (more is surer), and how far from its middle (less tips it less)
        touch = int(band.sum())
        off = float(np.linalg.norm(p - P.mean(0)))
        level = abs(R[:, 2][2])                        # 1: from above, 0: from the side
        score = off + 0.02 * level - 0.0002 * min(touch, 200)
        return Grasp(p, R, opening, width, score)

    def choose(self, name, mode="any", top_k=40):
        """The best grasp the arm can reach without its forearm, wrist or hand touching anything."""
        cands = self.grasp_candidates(name, mode=mode)
        if not cands:
            raise SkillError(f"no {mode} grasp of {self.sk.ent[name].kind} {name} fits the hand")
        arm = self.arm
        O = self.others(name)
        tz = self.table_z()
        for g in cands[:top_k]:
            err, rerr, margin, q = arm.ik(g.p, g.R)
            if err > 0.008 or rerr > 0.06 or margin < 0.05:
                continue
            pre = g.p - 0.10 * g.R[:, 2]
            err2, rerr2, margin2, q2 = arm.ik(pre, g.R)
            if err2 > 0.01 or rerr2 > 0.08:
                continue
            if len(O) and arm.arm_hits(q, O) > 8:
                continue
            # the forearm and wrist stay above the table
            if self._links_low(q, tz):
                continue
            g.q = q
            self.log(f"  3D grasp of {name}: {g} (of {len(cands)} that fit the hand)")
            return g
        raise SkillError(f"no reachable {mode} grasp of {name} ({len(cands)} fit the hand)")

    def _links_low(self, q, tz):
        import mujoco
        arm = self.arm
        if not hasattr(arm, "_ikd"):
            arm.ik(arm.pos(), arm.rot(), iters=1)
        d = arm._ikd
        arm._scratch(d, q)
        mujoco.mj_kinematics(arm.m, d)
        for bn in ("robot0_link5", "robot0_link6", "robot0_link7"):
            b = mujoco.mj_name2id(arm.m, mujoco.mjtObj.mjOBJ_BODY, bn)
            if d.xpos[b][2] < tz + 0.05:
                return True
        return False

    # ------------------------------------------------------------------ motion
    def move(self, p, R, tol=0.006, max_n=60, vmax=0.8, settle=0, rtol=0.04):
        return self.arm.goto(np.asarray(p, float), R=R, tol=tol, max_n=max_n, vmax=vmax, rtol=rtol, settle=settle,
                             grip=self.arm.grip)

    def rise_to(self, z, R=None, max_n=40):
        cur = self.arm.pos()
        return self.move([cur[0], cur[1], max(cur[2], z)], self.arm.rot() if R is None else R, tol=0.015, max_n=max_n)

    def turn_smoothly(self, R_to, steps=4, p=None, max_n=25):
        """Turn the hand to R_to in a few even steps (slerp), holding the position (or moving it to p on the way)."""
        R0 = self.arm.rot()
        p0 = self.arm.pos()
        p1 = p0 if p is None else np.asarray(p, float)
        key = Rot.from_matrix(np.stack([R0, R_to]))
        from scipy.spatial.transform import Slerp
        sl = Slerp([0, 1], key)
        for k in range(1, steps + 1):
            f = k / steps
            self.move(p0 + (p1 - p0) * f, sl([f]).as_matrix()[0], tol=0.012, max_n=max_n, rtol=0.06)

    def safe_height(self, xy_a, xy_b, name=None, hang=0.0):
        S = self.others(name) if name else self.sk.S
        a, b = np.asarray(xy_a, float)[:2], np.asarray(xy_b, float)[:2]
        if not len(S):
            return self.table_z() + 0.15
        ab = b - a
        L = np.linalg.norm(ab) + 1e-9
        q = S[:, :2] - a
        tt = np.clip(q @ ab / L ** 2, 0, 1)
        dist = np.linalg.norm(q - np.outer(tt, ab), axis=1)
        sel = dist < 0.10
        top = float(S[sel, 2].max()) if sel.any() else self.table_z()
        return max(top, self.table_z()) + 0.06 + hang

    # ------------------------------------------------------------------ pick
    def pick(self, name, mode="any"):
        """Pick the entity with the best grasp from any side (or only 'side' / 'top')."""
        arm = self.arm
        g = self.choose(name, mode=mode)
        e = self.sk.ent[name]
        pre = g.p - 0.10 * g.R[:, 2]
        # up and over, turning the hand to the grasp's orientation high above everything, then in along its approach
        z_safe = max(self.safe_height(arm.pos()[:2], pre[:2], name), pre[2])
        arm.set_opening(min(MAX_OPEN, g.opening + 0.004))
        cur = arm.pos()
        self.move([cur[0], cur[1], max(cur[2], z_safe)], arm.rot(), tol=0.02, max_n=30)
        self.turn_smoothly(g.R, steps=3, p=[pre[0], pre[1], max(z_safe, pre[2])])
        self.move(pre, g.R, tol=0.008, max_n=50)
        for f in (0.5, 0.85, 1.0):
            self.move(pre + (g.p - pre) * f, g.R, tol=0.004 if f == 1.0 else 0.008, max_n=30, vmax=0.4, settle=2 if f == 1.0 else 0)
        off = arm.pos() - g.p
        self.log(f"  3D grasp of {name}: closing {1000 * np.linalg.norm(off):.0f} mm off the plan")
        arm.set_grip(True, 10)
        o = arm.opening()
        if o < 0.004:
            arm.set_grip(False, 6)
            self.move(arm.pos() - 0.08 * g.R[:, 2], g.R, tol=0.02, max_n=20)
            raise SkillError(f"3D grasp of {name} closed on nothing (opening {1000 * o:.1f} mm)")
        p_now, R_now = arm.pos(), arm.rot()
        self.held = dict(name=name, local=(e.P - p_now) @ R_now, R0=R_now.copy(), p0=p_now.copy(), width=g.width,
                         up0=np.array([0.0, 0.0, 1.0]) @ R_now)      # world up, in the grip frame, at the grasp
        # straight up, holding the orientation
        self.move(p_now + np.array([0, 0, 0.10]), R_now, tol=0.012, max_n=40, vmax=0.6)
        o2 = arm.opening()
        if o2 < 0.003:
            self.held = None
            raise SkillError(f"{name} slipped out while lifting (opening {1000 * o2:.1f} mm)")
        self.log(f"  3D grasp of {name}: held, fingers {1000 * o2:.1f} mm apart, lifted to z {arm.pos()[2]:.3f}")
        return g

    # ------------------------------------------------------------------ held thing's own axes
    def held_axes(self):
        """In the grip frame: the held thing's long axis (unit), the end that is its base (unit vector from its middle
        toward the base), its length; and its middle. The base is the wider end (a bottle stands on its wide end)."""
        Lp = self.held["local"]
        c, V, ext = shape_axes(Lp)
        ax = V[:, 0]
        t = (Lp - c) @ ax
        lo, hi = np.percentile(t, [2, 98])
        span = hi - lo
        rad = np.linalg.norm((Lp - c) - np.outer(t, ax), axis=1)
        end_lo = rad[t < lo + 0.2 * span]
        end_hi = rad[t > hi - 0.2 * span]
        w_lo = float(np.percentile(end_lo, 80)) if len(end_lo) > 5 else 0.0
        w_hi = float(np.percentile(end_hi, 80)) if len(end_hi) > 5 else 0.0
        base = -ax if w_lo >= w_hi else ax
        return dict(axis=ax, base=base, length=float(span), mid=c, w_ends=(w_lo, w_hi), ext=ext)

    # ------------------------------------------------------------------ place in a chosen orientation
    def place_oriented(self, target_xy, orient="upright", surf=None, avoid_name=None, release=True):
        """Put the held thing down at target_xy: 'upright' (its long axis vertical, standing on its wide end),
        'lying' (long axis level), or 'as_held' (as it hangs now). The hand orientation is chosen among all turns about
        the vertical that keep the thing so: the one the arm reaches with its hand and links clear of the table and of
        everything else."""
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        tz = self.table_z() if surf is None else float(surf)
        Lp = self.held["local"]
        info = self.held_axes()
        R_now = arm.rot()
        if orient == "upright":
            R1 = rot_between(R_now @ info["base"], [0, 0, -1.0]) @ R_now
        elif orient == "lying":
            R1 = None
        else:
            R1 = R_now
        if R1 is not None:
            cands = [Rot.from_rotvec([0, 0, 2 * np.pi * k / 12]).as_matrix() @ R1 for k in range(12)]
        else:
            # the long axis level, pointing any way round, and the thing rolled about it any way: the hand ends
            # up above it (pointing down) or beside it, whichever the arm reaches clear of the table
            a_w = R_now @ info["axis"]
            cands = []
            for k in range(8):
                h = np.array([np.cos(2 * np.pi * k / 8), np.sin(2 * np.pi * k / 8), 0.0])
                Rk = rot_between(a_w, h) @ R_now
                for j in range(4):
                    cands.append(Rot.from_rotvec(h * (np.pi / 2) * j).as_matrix() @ Rk)
        O = self.others(self.held["name"])
        O = O[np.linalg.norm(O[:, :2] - np.asarray(target_xy)[:2], axis=1) < 0.35] if len(O) else O
        best = None
        for R2 in cands:
            W = Lp @ R2.T                                  # the thing's points relative to the grip site
            low = W[:, 2].min()
            foot = W[W[:, 2] < low + 0.012]
            fxy = foot[:, :2].mean(0) if len(foot) else W[:, :2].mean(0)
            p = np.array([target_xy[0] - fxy[0], target_xy[1] - fxy[1], tz + 0.006 - low])
            Cw = hand_corners(0.02 + self.held["width"]) @ R2.T + p
            if Cw[:, 2].min() < tz + 0.004:
                continue
            err, rerr, margin, q = arm.ik(p, R2)
            if err > 0.008 or rerr > 0.06 or margin < 0.04:
                continue
            if self._links_low(q, tz):
                continue
            hits = arm.arm_hits(q, O) if len(O) else 0
            if hits > 8:
                continue
            turn = float(np.linalg.norm(Rot.from_matrix(R2 @ R_now.T).as_rotvec()))
            key = (hits > 0, turn - 0.5 * margin)
            if best is None or key < best[0]:
                best = (key, p, R2)
        if best is None:
            raise SkillError(f"no way to put {self.held['name']} down {orient} at ({target_xy[0]:.2f},{target_xy[1]:.2f}) "
                             f"that the arm reaches")
        _, p, R2 = best
        self.log(f"  3D place {self.held['name']} {orient} at ({target_xy[0]:.3f},{target_xy[1]:.3f}): hand to "
                 f"({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}), approach ({R2[0, 2]:.2f},{R2[1, 2]:.2f},{R2[2, 2]:.2f})")
        # carry it high, turn it there (slowly: it swings), then down onto the spot
        hang = max(0.0, -float((Lp @ arm.rot().T)[:, 2].min()))
        z_safe = max(self.safe_height(arm.pos()[:2], p[:2], self.held["name"], hang=hang),
                     p[2] + 0.12, arm.pos()[2])
        self.rise_to(z_safe)
        above = np.array([p[0], p[1], max(z_safe, p[2] + 0.12)])
        self.move(above, arm.rot(), tol=0.015, max_n=50, vmax=0.6)
        self.turn_smoothly(R2, steps=5, p=above, max_n=20)
        self.move(p + np.array([0, 0, 0.03]), R2, tol=0.008, max_n=40, vmax=0.5)
        self.move(p, R2, tol=0.004, max_n=25, vmax=0.25, settle=2)
        if not release:
            return p, R2
        name = self.held["name"]
        self.sk.ent[name].P = self.held_points()
        self.sk.ent[name].moved = True
        arm.set_grip(False, 8)
        self.held = None
        # back out along the approach, then up
        self.move(arm.pos() - 0.07 * R2[:, 2], R2, tol=0.015, max_n=25, vmax=0.4)
        self.rise_to(arm.pos()[2] + 0.08)
        self.log(f"  3D place: {name} let go")
        return p, R2

    # ------------------------------------------------------------------ pour
    def pour_into(self, target, tilt_deg=115.0, hold=20):
        """Pour the held container into the target container: its opening over the target's middle, tipped toward
        it, held, then upright again."""
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        T = self.sk.ent[target].P
        tc = np.array([np.median(T[:, 0]), np.median(T[:, 1])])
        ttop = float(np.percentile(T[:, 2], 97))
        Lp = self.held["local"]
        up = unit(self.held["up0"])                     # the container's opening direction, grip frame
        rim = Lp[(Lp @ up) > (Lp @ up).max() - 0.012].mean(0)     # middle of its opening, grip frame
        R_now = arm.rot()
        # tip it toward the target, about a level axis across the line from the hand to the target
        dvec = unit(np.r_[tc - arm.pos()[:2], 0.0])
        k = unit(np.cross([0, 0, 1.0], dvec))
        best = None
        for frac in (1.0, 0.85, 0.7):
            Rt = Rot.from_rotvec(np.radians(tilt_deg * frac) * k).as_matrix() @ R_now
            rim_w = Rt @ rim
            p = np.array([tc[0], tc[1], ttop + 0.07]) - rim_w
            err, rerr, margin, q = arm.ik(p, Rt)
            if err < 0.01 and rerr < 0.08 and margin > 0.03:
                best = (frac, p, Rt)
                break
        if best is None:
            raise SkillError(f"no reachable pose to pour into {target}")
        frac, p, Rt = best
        p_up = np.array([tc[0], tc[1], ttop + 0.07]) - R_now @ rim + np.array([0, 0, 0.05])
        z_safe = max(self.safe_height(arm.pos()[:2], p_up[:2], self.held["name"],
                                      hang=max(0.0, -float((Lp @ R_now.T)[:, 2].min()))), p_up[2], arm.pos()[2])
        self.rise_to(z_safe)
        self.move([p_up[0], p_up[1], z_safe], R_now, tol=0.012, max_n=50, vmax=0.6)
        self.move(p_up, R_now, tol=0.01, max_n=30, vmax=0.5)
        self.log(f"  3D pour {self.held['name']} into {target}: tipping {tilt_deg * frac:.0f} deg toward it")
        self.turn_smoothly(Rt, steps=6, p=p, max_n=18)
        arm.hold(hold, arm.grip)
        self.turn_smoothly(R_now, steps=5, p=p_up, max_n=18)
        return tilt_deg * frac

    # ------------------------------------------------------------------ turn over
    def stand_up(self, name, target_xy=None):
        """A thing lying on its side: pick it (any side), stand it on its wide end at target_xy (default: where it was)."""
        e = self.sk.ent[name]
        xy = e.P[:, :2].mean(0) if target_xy is None else np.asarray(target_xy, float)
        self.pick(name, mode="any")
        return self.place_oriented(xy, "upright")

    def lay_down(self, name, target_xy=None):
        e = self.sk.ent[name]
        xy = e.P[:, :2].mean(0) if target_xy is None else np.asarray(target_xy, float)
        self.pick(name, mode="side")
        return self.place_oriented(xy, "lying")
