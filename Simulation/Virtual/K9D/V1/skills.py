"""K9D skills for the real LIBERO / LIBERO-Pro simulator (robosuite + MuJoCo, Panda arm, OSC_POSE controller).

The planner (gpt-6-luna) only chooses the steps. These skills turn each step into arm motions, using the
simulator's object poses and collision boxes (privileged state, no camera)."""
import numpy as np
from scipy.spatial import cKDTree
import mujoco
from scipy.spatial.transform import Rotation as Rot

from lpscene import body_subtree, object_geoms, geom_points


class Done(Exception):
    """The benchmark's own success check fired."""


class OutOfTime(Exception):
    pass


class SkillError(Exception):
    pass


def rdown(yaw):
    c, s = np.cos(yaw), np.sin(yaw)
    return np.array([[c, s, 0.0], [s, -c, 0.0], [0.0, 0.0, -1.0]])


class Arm:
    POS_SCALE, ROT_SCALE = 0.05, 0.5

    def __init__(self, env, max_steps, log=None):
        self.env, self.E = env, env.env
        self.sim = self.E.sim
        self.m, self.d = self.sim.model._model, self.sim.data._data
        self.grip_sid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_SITE, "gripper0_grip_site")
        self.t, self.max_steps = 0, max_steps
        self.grip = -1.0
        self.log = log or (lambda *a: None)
        self.held = None                      # (name, offset of body origin from grip site, bottom offset)
        self.gq = self.E.robots[0]._ref_gripper_joint_pos_indexes

    # ---- state
    def pos(self):
        return self.d.site_xpos[self.grip_sid].copy()

    def rot(self):
        return self.d.site_xmat[self.grip_sid].reshape(3, 3).copy()

    def yaw(self):
        x = self.rot()[:, 0]
        return float(np.arctan2(x[1], x[0]))

    def opening(self):
        q = self.sim.data.qpos[self.gq]
        return float(q[0] - q[1])

    def body(self, name):
        return self.d.xpos[self.E.obj_body_id[name]].copy()

    # ---- stepping
    frame_cb = None
    GAIN = 1.0
    RGAIN = 1.0
    KI = 0.35

    def step(self, a):
        obs, _, done, _ = self.env.step(np.clip(np.asarray(a, dtype=float), -1, 1))
        self.obs = obs
        self.t += 1
        if Arm.frame_cb is not None:
            Arm.frame_cb(self, obs)
        if done:
            raise Done()
        if self.t >= self.max_steps:
            raise OutOfTime()
        if self.slip_watch and self.opening() < min(0.004, 0.4 * self.slip_watch):
            self.slip_watch = 0.0
            raise Slipped()

    def hold(self, n, grip=None):
        g = self.grip if grip is None else grip
        for _ in range(n):
            self.step([0, 0, 0, 0, 0, 0, g])

    Q7_LIM = 2.55

    def q7_pred(self, yaw_t, at_xy):
        """Predicted wrist joint (q7) once the hand is top-down at yaw_t above at_xy: q7 tracks the direction
        from the arm's base to the hand minus the hand's yaw (measured: q7 = 2.36 + atan - yaw, mod turns)."""
        b = np.asarray(self.E.robots[0].base_pos[:2], float)
        p = self.pos()[:2]
        da = np.arctan2(at_xy[1] - b[1], at_xy[0] - b[0]) - np.arctan2(p[1] - b[1], p[0] - b[0])
        r = (yaw_t - self.yaw() + np.pi) % (2 * np.pi) - np.pi          # the controller turns the short way
        return float(self.d.qpos[self.E.robots[0]._ref_joint_pos_indexes[6]] + da - r)

    def best_yaw(self, yaw, at=None):
        """The gripper is symmetric: pick yaw or yaw+pi, whichever is closer to the current yaw
        (or, given the target spot, whichever keeps the wrist joint inside its range there)."""
        cur = self.yaw()
        cands = [yaw + k * np.pi for k in (-2, -1, 0, 1, 2)]
        if at is None:
            return min(cands, key=lambda y: abs((y - cur + np.pi) % (2 * np.pi) - np.pi) + 0 * y)
        def cost(y):
            r = abs((y - cur + np.pi) % (2 * np.pi) - np.pi)
            q = abs(self.q7_pred(y, at))
            return r + (10.0 if q > self.Q7_LIM else 0.0) + max(0.0, q - 2.0) * 2
        return min(cands, key=cost)

    def _finger_cmd(self, target, prev):
        o = self.opening()
        pred = o + 2.5 * (o - prev)
        return (1.0 if pred > target + 0.003 else (-1.0 if pred < target - 0.003 else 0.0)), o

    slip_watch = 0.0           # while carrying: the grip's opening when it closed on the thing (0: not watching)
    tilt = 0.0                 # hand tipped about its own y axis (radians), kept while carrying (a plate held by its rim)

    def goto(self, p, yaw=None, R=None, tol=0.005, max_n=70, vmax=1.0, rtol=0.04, grip=None, settle=0, open_to=None,
             xy_first=False):
        p = np.asarray(p, dtype=float)
        if R is None:
            R = rdown(self.yaw() if yaw is None else yaw)
            if self.tilt:
                c_, s_ = np.cos(self.tilt), np.sin(self.tilt)
                R = R @ np.array([[c_, 0.0, s_], [0.0, 1.0, 0.0], [-s_, 0.0, c_]])
        g = self.grip if grip is None else grip
        prev_o = self.opening()
        best, stall = 1e9, 0
        I = np.zeros(3)
        was_slow = False
        for k in range(max_n):
            e = p - self.pos()
            if np.linalg.norm(e) < 0.03:
                I = np.clip(I + e, -0.04, 0.04)              # integral action removes the controller's steady offset
            else:
                I[:] = 0
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            # going down onto something: while well off the spot sideways, mostly fix that, and descend slowly
            slow = xy_first and e[2] < -0.004 and np.linalg.norm(e[:2]) > 0.006
            if slow != was_slow:
                best, stall, was_slow = 1e9, 0, slow
            err = (np.linalg.norm(e[:2]) + 0.3 * abs(e[2]) if slow else np.linalg.norm(e)) + 0.05 * np.linalg.norm(rv)
            far = err > 0.03
            if err < best - (0.001 if far else 0.0007):
                best, stall = err, 0
            else:
                stall += 1
                if stall >= (10 if far else 4):    # blocked, or at the controller's steady-state error
                    break
            a = (self.GAIN * e + self.KI * I) / self.POS_SCALE
            if slow:
                a[2] *= 0.35
            mx = np.max(np.abs(a))
            if mx > vmax:
                a = a * vmax / mx
            ar = self.RGAIN * rv / self.ROT_SCALE
            mr = np.max(np.abs(ar))
            if mr > 1.0:
                ar = ar / mr
            if np.linalg.norm(e) < tol and np.linalg.norm(rv) < rtol:
                break
            if open_to is not None:
                g, prev_o = self._finger_cmd(open_to, prev_o)
            self.step(list(a) + list(ar) + [g])
        for _ in range(settle):
            e = p - self.pos()
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            if open_to is not None:
                g, prev_o = self._finger_cmd(open_to, prev_o)
            self.step(list(np.clip(e / self.POS_SCALE, -1, 1)) + list(np.clip(rv / self.ROT_SCALE, -1, 1)) + [g])
        if open_to is not None:
            self.grip = 0.0
        return np.linalg.norm(p - self.pos())

    def set_opening(self, target, max_n=14):
        """Bring the fingers to about `target` (m) apart and hold them there. The finger command runs ahead of
        the fingers, so this nudges it both ways until the opening settles inside a small band."""
        R = self.rot()
        p = self.pos()
        prev = self.opening()
        for _ in range(max_n):
            o = self.opening()
            moving = o - prev
            prev = o
            pred = o + 2.5 * moving                     # where the fingers are heading
            g = 1.0 if pred > target + 0.003 else (-1.0 if pred < target - 0.003 else 0.0)
            if g == 0.0 and abs(moving) < 0.0008:
                break
            e = p - self.pos()
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            self.step(list(np.clip(e / self.POS_SCALE, -1, 1)) + list(np.clip(rv / self.ROT_SCALE, -1, 1)) + [g])
        self.grip = 0.0

    def set_grip(self, close, n=None, early=None):
        self.grip = 1.0 if close else -1.0
        if not close:
            self.slip_watch = 0.0
        n = n if n is not None else (9 if close else 6)
        R = self.rot()
        p = self.pos()
        still = 0
        prev = self.opening()
        for k in range(n):
            e = p - self.pos()
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            self.step(list(np.clip(e / self.POS_SCALE, -1, 1)) + list(np.clip(rv / self.ROT_SCALE, -1, 1)) + [self.grip])
            o = self.opening()
            still = still + 1 if abs(o - prev) < 0.0006 else 0
            prev = o
            if early is not None and k >= 3 and still >= 2 and abs(o - early) < 0.006:
                break                                     # fingers rest on the object at its expected width
            if close and k >= 5 and still >= 2:
                break                                     # fingers stopped: on the object (the squeeze goes on) or shut
            if not close and k >= 3 and (o > 0.07 or still >= 2):
                break                                     # open (the fingers keep opening on their own)


# ---------------------------------------------------------------- geometry
class Geo:
    def __init__(self, env):
        self.env, self.E = env, env.env
        self.m, self.d = self.E.sim.model._model, self.E.sim.data._data
        self.names = list(self.E.objects_dict) + list(self.E.fixtures_dict)

    def kind(self, name):
        o = self.E.objects_dict.get(name) or self.E.fixtures_dict.get(name)
        return type(o).__name__ if o is not None else "Site"

    def points(self, name):
        gs = object_geoms(self.env, name)
        return np.concatenate([geom_points(self.m, self.d, g) for g in gs]) if gs else np.zeros((1, 3))

    def boxes(self, name):
        """(center, R, half sizes) for every collision box of an object."""
        out = []
        for g in object_geoms(self.env, name):
            out.append((self.d.geom_xpos[g].copy(), self.d.geom_xmat[g].reshape(3, 3).copy(), self.m.geom_size[g].copy()))
        return out

    def aabb(self, name):
        p = self.points(name)
        return p.min(0), p.max(0)

    def site(self, name):
        sid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_SITE, name)
        so = self.E.object_sites_dict[name]
        mat = self.d.site_xmat[sid].reshape(3, 3)
        return self.d.site_xpos[sid].copy(), mat.copy(), np.abs(mat @ np.asarray(so.size, dtype=float)), np.asarray(so.size, dtype=float)

    def site_parent(self, name):
        so = self.E.object_sites_dict.get(name)
        return getattr(so, "parent_name", None) if so is not None else None

    def all_points(self, exclude=()):
        pts = [self.points(n) for n in self.names if n not in exclude]
        return np.concatenate(pts) if pts else np.zeros((0, 3))

    def dense(self, name, step=0.02):
        """Surface points of an object's collision boxes, at most `step` apart (corners alone miss big faces)."""
        bx = self.boxes(name)
        if not bx:
            return self.points(name)
        out = []
        for c, R, sz in bx:
            k = int(np.clip(np.ceil(2 * np.max(sz) / step) + 1, 2, 16))
            out.append(box_cloud(c, R, sz, k))
        return np.concatenate(out)

    def surface_z(self, xy, r, exclude=(), zmax=None):
        """Highest collision point of the scene inside a disc (used to clear obstacles and find surfaces)."""
        best = None
        for n in self.names:
            if n in exclude:
                continue
            p = self.dense(n)
            sel = np.linalg.norm(p[:, :2] - xy, axis=1) < r
            if zmax is not None:
                sel &= p[:, 2] < zmax
            if np.any(sel):
                z = p[sel, 2].max()
                best = z if best is None else max(best, z)
        return best


def box_cloud(c, R, s, n=4):
    """Points on the surface of a box (center c, rotation R, half sizes s)."""
    g = np.linspace(-1, 1, n)
    pts = []
    for ax in range(3):
        for sign in (-1, 1):
            o = [i for i in range(3) if i != ax]
            uu, vv = np.meshgrid(g, g)
            p = np.zeros((uu.size, 3))
            p[:, ax] = sign
            p[:, o[0]] = uu.ravel()
            p[:, o[1]] = vv.ravel()
            pts.append(p)
    pts = np.concatenate(pts) * s
    return pts @ R.T + c


def cloud(geo, name, n=4):
    bx = geo.boxes(name)
    if not bx:
        return geo.points(name)
    return np.concatenate([box_cloud(c, R, s, n) for c, R, s in bx])


ROBOT_SIDE = np.array([-1.0, 0.0])          # the arm stands on the -x side of every LIBERO scene


def pinch_width(P, c, n, zlo, zhi, half_w=0.011):
    """Opening needed to pinch the points of cloud P across axis n (xy unit) at center c, inside a z band."""
    t = np.array([-n[1], n[0]])
    sel = (P[:, 2] > zlo) & (P[:, 2] < zhi) & (np.abs((P[:, :2] - c) @ t) < half_w)
    if not np.any(sel):
        return None, None
    proj = (P[sel, :2] - c) @ n
    return proj.max() - proj.min(), (proj.max() + proj.min()) / 2


def overhead(geo, xy, z_from, exclude=(), r=0.04, height=0.2):
    """True if some scene part is above xy (within r) between z_from and z_from + height."""
    for n in geo.names:
        if n in exclude:
            continue
        P = geo.points(n)
        sel = (np.linalg.norm(P[:, :2] - xy, axis=1) < r) & (P[:, 2] > z_from) & (P[:, 2] < z_from + height)
        if np.any(sel):
            return True
    return False


def scene_cloud(geo, exclude=(), step=0.012):
    """Dense surface points of every scene part except the excluded ones (for gripper collision checks)."""
    out = []
    for n in geo.names:
        if n in exclude:
            continue
        bx = geo.boxes(n)
        if not bx:
            out.append(geo.points(n))
            continue
        for c, R, sz in bx:
            k = int(np.clip(np.ceil(2 * np.max(sz) / step) + 1, 2, 14))
            out.append(box_cloud(c, R, sz, k))
    return np.concatenate(out) if out else np.zeros((0, 3))


def gripper_hits(S, p, yaw, opening=0.08, zcol=0.30):
    """How many scene points the open top-down gripper (and the column it descends through) would touch
    when its grip site goes to p with closing axis at angle yaw. Hand ~0.21 x 0.07 m, fingers below it."""
    if not len(S):
        return 0
    u = np.array([np.cos(yaw), np.sin(yaw)])
    v = np.array([-u[1], u[0]])
    rel = S - p
    a = np.abs(rel[:, :2] @ u)
    b = np.abs(rel[:, :2] @ v)
    z = rel[:, 2]
    hand = (a < 0.108) & (b < 0.038) & (z > 0.025) & (z < zcol)
    fing = (a > opening / 2 - 0.004) & (a < opening / 2 + 0.02) & (b < 0.016) & (z > -0.017) & (z < zcol)
    gap = (a < opening / 2 - 0.004) & (b < 0.016) & (z > -0.017) & (z < 0.03)
    return int(hand.sum() + fing.sum() + gap.sum())


def handle_grasp(geo, name, P):
    """Pinch a mug's handle bar (closing across the bar): the hand then stays outside the mug's footprint,
    which is what lets a mug go into a box with a roof (microwave) by hand from the outside."""
    lo, hi = P.min(0), P.max(0)
    top = P[P[:, 2] > hi[2] - 0.012]
    c = top[:, :2].mean(0)
    Rr = np.percentile(np.linalg.norm(top[:, :2] - c, axis=1), 60)
    rall = np.linalg.norm(P[:, :2] - c, axis=1)
    H = P[rall > Rr + 0.02]
    if len(H) < 4:
        return None
    hdir = H[:, :2].mean(0) - c
    hdir /= np.linalg.norm(hdir) + 1e-9
    rh = (H[:, :2] - c) @ hdir
    bar = H[rh > rh.max() - 0.012]
    bc = bar[:, :2].mean(0)
    zlo, zhi = bar[:, 2].min(), bar[:, 2].max()
    if zhi - zlo < 0.02:
        return None
    zg = max((zlo + zhi) / 2, lo[2] + 0.022)
    yaw = float(np.arctan2(-hdir[0], hdir[1]))           # closing axis across the bar (tangential)
    return dict(p=np.array([bc[0], bc[1], zg]), yaw=yaw, kind="mug-handle", top=hi[2], bottom=lo[2], hdir=hdir)


def plan_grasp(geo, name, arm=None, insert_side=None, avoid=()):
    """Top-down grasp for an object: returns dict(p=grip site target, yaw, kind, approach)."""
    kind = geo.kind(name)
    P = cloud(geo, name)
    lo, hi = P.min(0), P.max(0)
    h = hi[2] - lo[2]
    body = geo.d.xpos[geo.E.obj_body_id[name]].copy()
    low = kind.lower()
    if insert_side is not None and "mug" in low:
        hg = handle_grasp(geo, name, P)
        if hg is not None:
            return hg
    if insert_side is not None and any(k in low for k in ("mug", "bowl", "ramekin")):
        # going into a box with a roof: grasp the wall deep down, on a side across the way in, so the hand stays low and narrow
        c = body[:2].copy()
        top = P[P[:, 2] > hi[2] - 0.012]
        R = np.percentile(np.linalg.norm(top[:, :2] - c, axis=1), 60)
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else np.zeros(2)
        # grip the wall that faces the way in (closing axis along the way in keeps the hand narrow across it);
        # turn away from the handle when it sits there
        a0 = np.arctan2(insert_side[1], insert_side[0])
        u = np.asarray(insert_side, float)
        for da in (0, 0.5, -0.5, 1.0, -1.0, 1.5, -1.5):
            cand = np.array([np.cos(a0 + da), np.sin(a0 + da)])
            if not np.any(hdir) or float(cand @ hdir) < 0.35:
                u = cand
                break
        g = c + u * (R - 0.004)
        zg = max(hi[2] - 0.016, lo[2] + 0.025)
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim-deep", top=hi[2], bottom=lo[2])
    # hollow round things: grasp the rim wall
    base_xy = np.asarray(geo.E.robots[0].base_pos[:2], float)
    if any(k in low for k in ("bowl", "mug", "ramekin", "plate", "basket")):
        S = scene_cloud(geo, exclude=(name,))
        c = body[:2].copy()
        top = P[P[:, 2] > hi[2] - 0.012]
        rr = np.linalg.norm(top[:, :2] - c, axis=1)
        R = np.percentile(rr, 60) if len(rr) else (hi[0] - lo[0]) / 2
        # handle direction (mugs): where the footprint sticks out farthest
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else None
        best, bscore = None, -1e9
        for ang in np.linspace(0, 2 * np.pi, 24, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            score = 2.0 * float(u @ ROBOT_SIDE)                     # prefer the side facing the arm
            gb = np.linalg.norm(c + u * R - base_xy)
            if gb < 0.43:                                           # ...unless that is cramped against the arm's base
                score -= (0.43 - gb) * 60.0
            if hdir is not None:
                score -= 3.0 * max(0.0, float(u @ hdir)) ** 2 * 3   # stay away from a handle
            g = c + u * R
            # free space around the outer finger
            others = geo.surface_z(g + u * 0.02, 0.025, exclude=(name,), zmax=hi[2] + 0.05)
            if others is not None and others > lo[2] + 0.01:
                score -= 4.0
            # nothing above the gripper (the hand comes straight down)
            if overhead(geo, g, hi[2] - 0.02, exclude=(name,)):
                score -= 20.0
            nh = gripper_hits(S, np.array([g[0], g[1], hi[2] - 0.012]), ang)
            if nh:
                score -= 12.0 + min(nh, 40) * 0.1
            for av in avoid:                                         # the arm could not get there last time
                if np.cos(ang - av) > 0.5:
                    score -= 30.0
            if score > bscore:
                best, bscore = u, score
        u = best
        wall = 0.004 if "plate" not in low else 0.008
        g = c + u * (R - wall)
        zg = hi[2] - (0.012 if "plate" not in low else 0.006)
        if "plate" in low:
            zg = max(zg, lo[2] + 0.012)
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim", top=hi[2], bottom=lo[2])
    if "frypan" in low:
        c = body[:2]
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2]
        hv = (far - c) / np.linalg.norm(far - c)
        L = rall.max()
        S = scene_cloud(geo, exclude=(name,))
        n = np.array([-hv[1], hv[0]])
        best = None
        for k, back in enumerate((0.05, 0.035, 0.065, 0.08)):
            g = c + hv * (L - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03]
            zg = near[:, 2].max() - 0.008 if len(near) else hi[2] - 0.01
            for j, dy in enumerate((0.0, 0.3, -0.3, 0.6, -0.6)):
                yaw = float(np.arctan2(n[1], n[0])) + dy
                nh = gripper_hits(S, np.array([g[0], g[1], zg]), yaw)
                key = (nh > 0, nh, k + j)
                if best is None or key < best[0]:
                    best = (key, g, zg, yaw)
        _, g, zg, yaw = best
        return dict(p=np.array([g[0], g[1], zg]), yaw=yaw, kind="handle", top=hi[2], bottom=lo[2])
    # compact things (boxes, cans, bottles, cartons, books, moka pots): pinch across the thinnest direction
    P = geo.dense(name, 0.005)           # widths need closely spaced surface points (corner samples alone mislead)
    c = (lo[:2] + hi[:2]) / 2
    if "moka" in low:
        # the pot body, not the handle: center of the densest part of the footprint
        mid = P[(P[:, 2] > lo[2] + 0.3 * h) & (P[:, 2] < lo[2] + 0.7 * h)]
        c = np.median(mid[:, :2], axis=0)
    exy = sorted([np.ptp(P[:, 0]), np.ptp(P[:, 1])])
    thin, wide = exy[0], exy[1]
    if h > 0.09 and thin < 0.35 * h and wide > 2.5 * thin and "bottle" not in low and "moka" not in low:
        # tall and thin (a book on its edge): a high pinch tips it over before the second finger arrives
        cands_z = [lo[2] + 0.4 * h, lo[2] + 0.5 * h, hi[2] - 0.045]
    elif h > 0.09:
        cands_z = [hi[2] - 0.03, hi[2] - 0.045, hi[2] - 0.06, lo[2] + 0.5 * h]
    elif h > 0.04:
        cands_z = [hi[2] - min(0.022, h / 2), lo[2] + 0.5 * h]
    else:
        cands_z = [max(lo[2] + h / 2, lo[2] + 0.011)]
    S = scene_cloud(geo, exclude=(name,))
    cands = []
    angs = list(np.linspace(0, np.pi, 24, endpoint=False))
    for bc, bR, bs in geo.boxes(name):                   # the object's own face directions, exactly
        for col in (0, 1):
            v = bR[:2, col]
            if np.linalg.norm(v) > 0.7:
                angs.append(float(np.arctan2(v[1], v[0]) % np.pi))
    for zi, zg in enumerate(cands_z):
        w0 = {}
        for ang in angs:
            n = np.array([np.cos(ang), np.sin(ang)])
            w, _ = pinch_width(P, c, n, zg - 0.006, zg + 0.014)
            w0[ang] = w if w is not None else 9.0
        wmin = min(w0.values())
        for ang in angs:
            if w0[ang] > 0.068 or w0[ang] > wmin * 1.15 + 0.002:
                continue                                         # only axes square to the object's faces
            n = np.array([np.cos(ang), np.sin(ang)])
            tv = np.array([-n[1], n[0]])
            span = (P[:, :2] - c) @ tv
            for sh in (0.0, 0.015, -0.015, 0.025, -0.025, 0.035, -0.035):   # also off-centre, for tight spots
                if sh and (sh > span.max() - 0.009 or sh < span.min() + 0.009):
                    continue
                c2 = c + tv * sh
                w, off = pinch_width(P, c2, n, zg - 0.006, zg + 0.014)
                if w is None or w > 0.068 or w < 0.85 * w0[ang]:
                    continue
                cc = c2 + n * off
                nh = gripper_hits(S, np.array([cc[0], cc[1], zg]), ang, opening=min(0.08, w + 0.024))
                cands.append((w, ang, zg, cc, nh, zi, abs(sh)))
    if not cands:
        return dict(p=np.array([c[0], c[1], hi[2] - 0.02]), yaw=0.0, kind="pinch", top=hi[2], bottom=lo[2], width=None)
    # the body's own thickness at each height (thin necks and caps make poor grasps)
    wz = {}
    for w, ang, zg, cc, nh, zi, sh in cands:
        wz[zi] = min(wz.get(zi, 9), w)
    Wb = max(wz.values())
    def score(cd):
        w, ang, zg, cc, nh, zi, sh = cd
        sc = -100.0 * (nh > 0) - 0.3 * min(nh, 50)
        if Wb > 0.03 and wz[zi] < 0.55 * Wb:
            sc -= 20.0
        sc -= 2.0 * zi + 40.0 * (w - wz[zi]) + 30.0 * sh
        return sc
    w, ang, zg, cc, nh, zi, sh = max(cands, key=score)
    return dict(p=np.array([cc[0], cc[1], zg]), yaw=float(ang), kind="pinch", top=hi[2], bottom=lo[2], width=float(w))


# ---------------------------------------------------------------- skills
class Skills:
    TRANSIT_MAX_Z_ABOVE_BASE = 0.62

    def __init__(self, env, max_steps, log=None):
        self.env = env
        self.arm = Arm(env, max_steps, log)
        self.geo = Geo(env)
        self.E = env.env
        self.held = None
        self.log = log or (lambda *a: None)
        self.base_z = float(self.E.robots[0].base_pos[2])

    # -------- helpers
    def held_info(self):
        if not self.held:
            return None
        name = self.held["name"]
        P = cloud(self.geo, name, 3)
        gp = self.arm.pos()
        body = self.arm.body(name)
        return dict(off=body[:2] - gp[:2], bottom=P[:, 2].min() - gp[2], top=P[:, 2].max() - gp[2],
                    radius=float(np.max(np.linalg.norm(P[:, :2] - gp[:2], axis=1))), body_dz=body[2] - P[:, 2].min())

    def obstacle_top(self, a, b, width, exclude):
        """Highest scene point in the corridor between xy a and xy b."""
        exclude = set(exclude) | ({self.held["name"]} if self.held else set())
        best = None
        ab = b - a
        L = np.linalg.norm(ab) + 1e-9
        for n in self.geo.names:
            if n in exclude:
                continue
            P = self.geo.points(n)
            q = P[:, :2] - a
            tt = np.clip(q @ ab / L ** 2, 0, 1)
            dist = np.linalg.norm(q - np.outer(tt, ab), axis=1)
            sel = dist < width
            if np.any(sel):
                z = P[sel, 2].max()
                best = z if best is None else max(best, z)
        return best if best is not None else self.base_z

    def transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        cur = arm.pos()
        hi = self.held_info()
        hang = -hi["bottom"] if hi else 0.012
        width = (hi["radius"] if hi else 0.04) + 0.03
        top = self.obstacle_top(cur[:2], np.asarray(xy), width, exclude)
        z_safe = max(top + hang + clearance, z_end, cur[2])
        z_safe = min(z_safe, self.base_z + self.TRANSIT_MAX_Z_ABOVE_BASE)
        if z_safe > cur[2] + 0.01:
            arm.goto([cur[0], cur[1], z_safe], yaw=yaw, tol=0.02, max_n=40, rtol=0.15)
        arm.goto([xy[0], xy[1], z_safe], yaw=yaw, tol=0.025, max_n=60, rtol=0.12)
        arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)   # callers finish precisely

    # -------- pick
    def pick(self, name, tries=2, insert_side=None):
        arm, geo = self.arm, self.geo
        if self.held and self.held["name"] == name:
            return
        if self.held:
            raise SkillError(f"already holding {self.held['name']}")
        blocked = []
        for attempt in range(tries):
            g = plan_grasp(geo, name, insert_side=insert_side, avoid=blocked)
            p = g["p"].copy()
            if attempt == 1 and not blocked:
                p[2] -= 0.008
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            if arm.grip > 0 or arm.opening() < 0.07:
                arm.set_grip(False, 5)
            want = None
            if g.get("kind") == "pinch" and g.get("width"):
                want = min(0.08, g["width"] + 0.024)              # fingers no wider than needed near neighbours
            elif g.get("kind") in ("rim",):
                want = 0.05                                       # a thin wall: no need to open fully
            if want is not None and g.get("kind") == "pinch":
                arm.set_opening(want)                         # narrow the fingers before going down among neighbours
            self.transit(p[:2], p[2] + 0.05, yaw, exclude=(name,))
            arm.goto(p, yaw=yaw, tol=0.004, max_n=40, vmax=0.6, settle=2, open_to=want)
            if g.get("kind") == "pinch" and 0.003 < np.linalg.norm(arm.pos()[:2] - p[:2]) < 0.012:
                arm.goto(p, yaw=yaw, tol=0.0025, max_n=10, vmax=0.25, open_to=want)   # centre before closing
            if np.linalg.norm(arm.pos() - p) > 0.012 and self.arm_contact():
                # the arm itself (not the hand) is pressing on something: come back up and try another side
                self.log(f"  grasp of {name}: arm blocked {np.linalg.norm(arm.pos() - p):.3f} m short, trying another side")
                blocked.append(float(g["yaw"]) if g.get("kind") == "rim" else float(g["yaw"]))
                cur = arm.pos()
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                continue
            arm.set_grip(True, 10, early=g.get("width") if g.get("kind") == "pinch" else None)
            z0 = arm.body(name)[2]
            cur = arm.pos()
            flat = "plate" in geo.kind(name).lower()
            lift = 0.10 if flat else 0.045
            arm.goto([cur[0], cur[1], cur[2] + lift], yaw=yaw, tol=0.01, max_n=25, vmax=0.6 if not flat else 0.4)
            need = 0.012 if flat else (0.017 if g.get("kind") == "rim" else 0.025)  # held by the rim, a bowl tilts a little
            if arm.body(name)[2] - z0 > need and arm.opening() > 0.0015:
                self.held = dict(name=name, yaw=yaw, grasp=g)
                return
            self.log(f"  grasp of {name} failed (try {attempt + 1}): rise {arm.body(name)[2] - z0:.3f} opening {arm.opening():.3f}")
            arm.set_grip(False, 6)
        raise SkillError(f"could not grasp {name}")

    def arm_contact(self):
        m, d = self.arm.m, self.arm.d
        for k in range(d.ncon):
            c = d.contact[k]
            b1 = m.body(m.geom_bodyid[c.geom1]).name
            b2 = m.body(m.geom_bodyid[c.geom2]).name
            if (b1.startswith("robot0_") or b2.startswith("robot0_")) and not (b1.startswith("robot0_") and b2.startswith("robot0_")):
                return True
        return False

    # -------- place
    def free_spot(self, center, half, surf, exclude, walls=None):
        """A spot for the held object's origin inside a box (center, half sizes) clear of what already stands there
        (and, for a container, of its walls)."""
        geo = self.geo
        hname = self.held["name"]
        H = cloud(geo, hname, 3)
        hb = self.arm.body(hname)
        foot = H[:, :2] - hb[:2]
        others = [geo.points(n) for n in self.E.objects_dict if n not in exclude and n != hname]
        hh = float(np.ptp(H[:, 2]))
        others = [P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.25)] for P in others]
        if walls is not None:          # fixtures only matter up to the held object's own height
            others.append(walls[(walls[:, 2] > surf + 0.004) & (walls[:, 2] < surf + hh + 0.02)])
        others = [P for P in others if len(P)]
        if not others:
            return center
        O = np.concatenate(others)[:, :2]
        O = O[np.all(np.abs(O - center) < half + 0.15, axis=1)]
        if not len(O):
            return center
        best, bkey = center, None
        tree = cKDTree(O)
        fs = foot[:: max(1, len(foot) // 400)]
        for dx in np.linspace(-half[0], half[0], 9):
            for dy in np.linspace(-half[1], half[1], 9):
                c = center + np.array([dx, dy])
                F = fs + c
                clear = float(np.min(tree.query(F, k=1)[0]))
                key = (clear > 0.012, -np.linalg.norm([dx, dy]) if clear > 0.012 else clear)
                if bkey is None or key > bkey:
                    best, bkey = c, key
        return best

    def enclosure(self, target):
        """For a place with a roof (microwave): the open side direction (xy), else None."""
        so = self.E.object_sites_dict.get(target)
        parent = getattr(so, "parent_name", None)
        if not parent or parent not in self.geo.names:
            return None
        pos, mat, tsize, size = self.geo.site(target)
        P = cloud(self.geo, parent, 9)
        inbox = np.all(np.abs(P[:, :2] - pos[:2]) < tsize[:2] * 0.8, axis=1)
        roof = P[inbox & (P[:, 2] > pos[2] + tsize[2] - 0.02)]
        if not len(roof) or "drawer" in target or target.endswith(("top_region", "middle_region", "bottom_region")):
            return None
        best, bcount = None, None
        for d in (np.array([1.0, 0]), np.array([-1.0, 0]), np.array([0, 1.0]), np.array([0, -1.0])):
            ax = 0 if d[0] else 1
            slab_c = pos[:2] + d * (tsize[ax] + 0.03)
            sel = np.all(np.abs(P[:, :2] - slab_c) < np.where(np.arange(2) == ax, 0.03, tsize[:2] * 0.7), axis=1) & (np.abs(P[:, 2] - pos[2]) < tsize[2] * 0.6)
            cnt = int(np.sum(sel))
            if bcount is None or cnt < bcount:
                best, bcount = d, cnt
        return best

    def target_spot(self, target, mode, slot=None):
        """xy where the held object's body origin should go, and the surface height under it."""
        geo = self.geo
        hname = self.held["name"]
        if target in self.E.object_sites_dict and slot is not None and slot[1] > 1 and mode == "on":
            pos, mat, tsize, size = geo.site(target)
            j, n = slot
            H = cloud(geo, hname, 3)
            ext = np.ptp(H[:, :2], axis=0)
            ax = int(np.argmin(ext))                          # line the objects up along their narrow side
            narrow = float(np.min(ext))
            a = max(min(tsize[ax] - 0.012, (narrow + 0.012) * (n - 1) / 2 / max(n - 1, 1)), 0.0)  # side by side, a gap between
            xy = pos[:2].copy()
            xy[ax] += np.linspace(-a, a, n)[j]
            surf = geo.surface_z(xy, 0.03, exclude=(hname,))
            return xy, (surf if surf is not None else pos[2]), pos, tsize
        if target in self.E.object_sites_dict:
            pos, mat, tsize, size = geo.site(target)
            xy = pos[:2].copy()
            if mode == "in":
                floor = pos[2] - tsize[2]
                surf = geo.surface_z(xy, 0.03, exclude=(hname,), zmax=pos[2] + tsize[2] - 0.01)
                surf = max(floor, surf if surf is not None else floor)
                par = getattr(self.E.object_sites_dict.get(target), "parent_name", None)
                walls = geo.dense(par, 0.012) if par in geo.names else None
                if walls is not None:
                    walls = walls[np.all(np.abs(walls[:, :2] - pos[:2]) < tsize[:2] + 0.06, axis=1)]
                xy = self.free_spot(xy, np.maximum(tsize[:2] - 0.02, 0.0), surf, exclude=(), walls=walls)
                return xy, surf, pos, tsize
            # the surface is the place's own owner (a stove's top, the table), not whatever stands next to it
            par = getattr(self.E.object_sites_dict.get(target), "parent_name", None)
            owners = [par] if par in geo.names else [n for n in geo.names if "table" in n.lower()]
            others_ex = tuple(n for n in geo.names if n not in owners) + (hname,)
            surf = geo.surface_z(xy, 0.03, exclude=others_ex) if owners else None
            if surf is None:
                surf = geo.surface_z(xy, 0.03, exclude=(hname,))
            surf = surf if surf is not None else pos[2]
            fx = [geo.dense(n, 0.012) for n in self.E.fixtures_dict if n not in owners and n in geo.names]
            walls = np.concatenate(fx) if fx else None
            if walls is not None:
                walls = walls[np.all(np.abs(walls[:, :2] - pos[:2]) < tsize[:2] + 0.15, axis=1)]
            xy = self.free_spot(xy, np.maximum(tsize[:2] - 0.012, 0.0), surf, exclude=(), walls=walls)
            return xy, surf, pos, tsize
        if target in self.E.objects_dict or target in self.E.fixtures_dict:
            body = self.arm.body(target)
            P = cloud(geo, target, 3)
            xy = body[:2].copy()
            near = P[np.linalg.norm(P[:, :2] - xy, axis=1) < 0.025]
            surf = near[:, 2].max() if len(near) else P[:, 2].max()
            return xy, surf, None, None
        raise SkillError(f"unknown target {target}")

    def turn_held(self, delta):
        """Turn the hand (and what it holds) about the vertical by delta, in place and high enough to swing
        freely, going round whichever way keeps the wrist joint inside its range."""
        arm = self.arm
        q7 = float(arm.d.qpos[self.E.robots[0]._ref_joint_pos_indexes[6]])
        alts = [delta, delta - np.sign(delta) * 2 * np.pi]
        rot = min(alts, key=lambda r: (abs(q7 - r) > arm.Q7_LIM, abs(r)))
        cur = arm.pos()
        hi = self.held_info()
        top = self.obstacle_top(cur[:2] - hi["radius"], cur[:2] + hi["radius"], hi["radius"] + 0.03, exclude=()) if hi else None
        z = max(cur[2], (top if top is not None else cur[2]) + (-hi["bottom"] if hi else 0) + 0.03)
        z = min(z, self.base_z + self.TRANSIT_MAX_Z_ABOVE_BASE)
        if z > cur[2] + 0.01:
            arm.goto([cur[0], cur[1], z], yaw=arm.yaw(), tol=0.02, max_n=30)
        n = int(np.ceil(abs(rot) / 0.9))
        y0 = arm.yaw()
        p = arm.pos()
        for k in range(1, n + 1):
            arm.goto(p, yaw=y0 + rot * k / n, tol=0.02, rtol=0.08 if k == n else 0.25, max_n=25)
        if self.held:
            self.held["yaw"] = arm.yaw()

    def insert(self, target, side):
        """Slide the held object into an enclosed place (microwave) through its open side and let go there.
        The held object is turned so the hand trails behind it, and the hand is kept clear of the box."""
        arm, geo = self.arm, self.geo
        name = self.held["name"]
        pos, mat, tsize, size = geo.site(target)
        floor = pos[2] - tsize[2]
        surf = geo.surface_z(pos[:2], 0.03, exclude=(name,), zmax=pos[2] + tsize[2] - 0.01)
        surf = max(floor, surf if surf is not None else floor)
        hi = self.held_info()
        side = np.asarray(side, float)
        din = -side
        ax = 0 if side[0] else 1
        lat = 1 - ax
        off = hi["off"]
        delta = np.arctan2(din[1], din[0]) - np.arctan2(off[1], off[0])
        delta = (delta + np.pi) % (2 * np.pi) - np.pi
        yaw = arm.yaw() + delta
        cd, sd = np.cos(delta), np.sin(delta)
        Rz = np.array([[cd, -sd], [sd, cd]])
        off2 = Rz @ off
        H = cloud(geo, name, 3)
        gp = arm.pos()
        foot = (H[:, :2] - gp[:2]) @ Rz.T                     # held footprint around the grip point after the turn
        hb_rel, ht_rel = hi["bottom"], hi["top"]
        S = scene_cloud(geo, exclude=(name,))
        S = S[np.linalg.norm(S[:, :2] - pos[:2], axis=1) < 0.55]
        # carry height: a little above the floor (a mug held by its handle sags a few mm), but under the roof
        inside = S[np.all(np.abs(S[:, :2] - pos[:2]) < 0.035, axis=1) & (S[:, 2] > surf + 0.01)]
        ceil = float(inside[:, 2].min()) if len(inside) else surf + 1.0
        room = ceil - surf - (ht_rel - hb_rel)
        clear = float(np.clip(room / 2, 0.004, 0.02))
        z = surf + clear - hb_rel
        self.log(f"  insert: floor {surf:.3f} roof {ceil:.3f} object {ht_rel - hb_rel:.3f} tall, carry {clear * 1000:.0f} mm up")
        u = np.array([np.cos(yaw), np.sin(yaw)])
        v = np.array([-u[1], u[0]])
        lv = np.array([-din[1], din[0]])
        Fd, Fl = foot @ din, foot @ lv
        vols = [  # (points, axis1, centre1, half1, axis2, centre2, half2) relative to the grip point
            (S[(S[:, 2] > z + 0.025) & (S[:, 2] < z + 0.13)], u, 0.0, 0.108, v, 0.0, 0.036),        # hand
            (S[(S[:, 2] > z - 0.016) & (S[:, 2] < z + 0.03)], u, 0.0, 0.056, v, 0.0, 0.014),        # fingers
            (S[(S[:, 2] > z + hb_rel + 0.003) & (S[:, 2] < z + ht_rel + 0.005)], din,
             (Fd.max() + Fd.min()) / 2, (Fd.max() - Fd.min()) / 2 + 0.006,
             lv, (Fl.max() + Fl.min()) / 2, (Fl.max() - Fl.min()) / 2 + 0.006),                    # held object
        ]
        front = float(pos @ np.append(din, 0)) - tsize[ax]                         # region box entry face (depth)
        def first_hit(bxy, t0):
            """Depth t (grip point = bxy + din * t) of the first contact when sliding in from t0."""
            tc = np.inf
            for Pv, a1, c1, h1, a2, c2, h2 in vols:
                if not len(Pv):
                    continue
                r = Pv[:, :2] - bxy
                lo = np.full(len(Pv), -np.inf)
                hi_ = np.full(len(Pv), np.inf)
                for axv, cc, hh in ((a1, c1, h1), (a2, c2, h2)):
                    av = r @ axv - cc
                    sv = float(din @ axv)
                    if abs(sv) < 1e-9:
                        bad = np.abs(av) >= hh
                        lo[bad], hi_[bad] = np.inf, -np.inf
                    else:
                        t1, t2 = (av - hh) / sv, (av + hh) / sv
                        lo = np.maximum(lo, np.minimum(t1, t2))
                        hi_ = np.minimum(hi_, np.maximum(t1, t2))
                live = (hi_ > lo) & (hi_ > t0)
                if np.any(live):
                    tc = min(tc, float(np.min(np.maximum(lo[live], t0))))
            return tc
        best = None
        for dl in np.arange(-0.12, 0.1201, 0.01):
            bxy = np.zeros(2)
            bxy[lat] = pos[lat] + dl
            t0 = front - float(Fd.max()) - 0.05                  # object (and hand behind it) just outside
            tc = first_hit(bxy, t0)
            if tc <= t0 + 0.01:
                continue
            tmax = min(tc - 0.004, front + 0.5)
            dep = bxy + din * tmax
            o = dep + off2
            o_depth = float(o @ din)
            ok = (o_depth > front + 0.004) and abs(o[lat] - pos[lat]) < tsize[lat] - 0.004
            # not deeper than needed: aim the origin ~3 cm past the entry face when there is room
            want = front + 0.03 - float(off2 @ din)
            if ok and tmax > want:
                dep = bxy + din * max(want, t0)
                o = dep + off2
                o_depth = float(o @ din)
            key = (ok, min(o_depth - front, 0.03) - 0.15 * abs(dl))
            if best is None or key > best[0]:
                best = (key, dep, o)
        if best is None:
            raise SkillError(f"no way into {target}")
        (ok, _), eg, o = best
        self.log(f"  insert {name}: hand to {np.round(eg, 3)}, object origin {np.round(o, 3)} (inside={ok}), turn {np.degrees(delta):.0f} deg")
        if abs(delta) > 0.3:
            self.turn_held(delta)
        stage = eg - din * 0.14
        self.transit(stage, z, yaw, exclude=(target,))
        arm.goto([stage[0], stage[1], z], yaw=yaw, tol=0.005, max_n=20, vmax=0.4)
        arm.goto([eg[0], eg[1], z], yaw=yaw, tol=0.004, max_n=60, vmax=0.4)
        arm.goto([eg[0], eg[1], z - clear + 0.004], yaw=yaw, tol=0.004, max_n=12, vmax=0.3)
        arm.set_grip(False, 7)
        self.held = None
        cur = arm.pos()
        out = cur[:2] - din * 0.14
        arm.goto([out[0], out[1], cur[2]], yaw=yaw, tol=0.012, max_n=30, vmax=0.5)
        # not far enough in (short handle, tall object)? push it the rest of the way with the end of the hand,
        # held low enough to pass under the roof
        o_depth = float(arm.body(name)[:2] @ din)
        Hc = cloud(geo, name, 3)
        rear = float(np.min(Hc[:, :2] @ din))
        # the box's own entry face (a door has to close in front of everything)
        par = getattr(self.E.object_sites_dict.get(target), "parent_name", None)
        face = None
        if par in geo.names:
            Pp = geo.dense(par)
            sel = (np.abs(Pp[:, :2] @ lv - float(pos[:2] @ lv)) < tsize[lat]) & (Pp[:, 2] > surf - 0.01) & (Pp[:, 2] < ceil + 0.03)
            if np.any(sel):
                face = float(np.min(Pp[sel, :2] @ din))
        need = front + 0.012 - o_depth
        if face is not None:
            need = max(need, face + 0.01 - rear)
        if need > 0:
            latc = float(np.mean(Hc[:, :2] @ lv))
            zp = surf + 0.016
            if ceil - (zp + 0.123) > 0.002:
                yawp = arm.best_yaw(np.arctan2(din[1], din[0]))
                e0 = din * (rear - 0.03 - 0.104) + lv * latc
                self.log(f"  pushing {name} {need * 100:.1f} cm further in")
                arm.set_grip(True, 3)
                cur = arm.pos()
                arm.goto([e0[0], e0[1], max(cur[2], zp + 0.06)], yaw=yawp, tol=0.01, max_n=30, rtol=0.1)
                arm.goto([e0[0], e0[1], zp], yaw=yawp, tol=0.005, max_n=25)
                e1 = e0 + din * (0.03 + need + 0.008)
                arm.goto([e1[0], e1[1], zp], yaw=yawp, tol=0.004, max_n=40, vmax=0.3)
                arm.goto([e0[0], e0[1], zp], yaw=yawp, tol=0.01, max_n=25)
                arm.set_grip(False, 3)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=arm.yaw(), tol=0.015, max_n=20)
        return name

    def drawer_sweep(self, target):
        """Points of a drawer once fully opened (None for anything that is not a drawer)."""
        try:
            J = self.joint_of(target)
        except Exception:
            return None
        if J["type"] != 2:
            return None
        P = self.moving_points(J)
        dopen = -J["axis"]
        return P + dopen * max(0.0, 0.16 + self.qpos(J))

    def under_sweep(self, name, target, margin=0.035):
        """True when an object sits where the opened drawer will hang over it (it could not be grasped then)."""
        S = self.drawer_sweep(target)
        if S is None:
            return False
        O = cloud(self.geo, name, 3)
        if O[:, 2].max() > S[:, 2].min() + 0.01:
            return False                      # not below the drawer: opening would push it, not cover it
        lo, hi = S[:, :2].min(0) - margin, S[:, :2].max(0) + margin
        return bool(np.any(np.all((O[:, :2] > lo) & (O[:, :2] < hi), axis=1)))

    def clear_sweep(self, name, target, margin=0.03):
        """Push an object out of the footprint a drawer will cover once open (cheaper than pick + place)."""
        arm, geo = self.arm, self.geo
        S = self.drawer_sweep(target)
        lo, hi = S[:, :2].min(0) - margin, S[:, :2].max(0) + margin
        O = cloud(geo, name, 3)
        b = arm.body(name)[:2]
        others = [geo.points(n) for n in geo.names if n != name]
        z0 = O[:, 2].min()
        others = [P[(P[:, 2] > z0 + 0.004) & (P[:, 2] < z0 + 0.12)][:, :2] for P in others]
        Oth = np.concatenate([P for P in others if len(P)] + [np.zeros((0, 2))])
        best = None
        for a in np.linspace(0, 2 * np.pi, 16, endpoint=False):
            v = np.array([np.cos(a), np.sin(a)])
            for dist in np.arange(0.02, 0.20, 0.01):
                F = O[:, :2] + v * dist
                if np.any(np.all((F > lo) & (F < hi), axis=1)):
                    continue
                c = b + v * dist
                if not (-0.33 < c[0] < 0.22 and abs(c[1]) < 0.32):
                    break
                # path and final spot clear of other things (the drawer's own body excluded)
                Oth2 = Oth[~np.all((Oth > lo) & (Oth < hi), axis=1)] if len(Oth) else Oth
                dmin = np.min(np.linalg.norm(Oth2[:, None] - F[None], axis=2)) if len(Oth2) else 1.0
                if dmin < 0.02:
                    break
                # room behind the object for the hand
                rad = float(np.max((O[:, :2] - b) @ -v))
                st = b - v * (rad + 0.035)
                if np.all((st > lo + margin) & (st < hi - margin)):
                    break
                key = dist + 0.03 * float(v @ np.array([1.0, 0.0]))      # prefer pushing toward the arm's base... slightly
                if best is None or key < best[0]:
                    best = (key, v, dist + 0.015)
                break
        if best is None:
            return self.set_aside(name, S)
        _, v, dist = best
        self.log(f"  pushing {name} {dist:.2f} m along {np.round(v, 2)} out of {target}'s way")
        P = O
        rad = float(np.max((P[:, :2] - b) @ -v))
        start = b - v * (rad + 0.02)
        z = P[:, 2].min() + 0.012
        yaw = arm.best_yaw(np.arctan2(v[1], v[0]) + np.pi / 2)      # hand's thin side faces the push
        arm.set_grip(True, 3)
        self.transit(start, z + 0.05, yaw, exclude=(name,))
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.6)
        end = start + v * dist
        arm.goto([end[0], end[1], z], yaw=yaw, tol=0.005, max_n=40, vmax=0.4)
        cur = arm.pos()
        arm.goto([cur[0] - v[0] * 0.02, cur[1] - v[1] * 0.02, cur[2] + 0.07], yaw=yaw, tol=0.02, max_n=15)
        arm.set_grip(False, 3)

    def drag_aside(self, name, avoid):
        """Cheaper than lifting: grip the object, slide it along the table to the nearest free spot clear of
        `avoid` (where a drawer will open), let go. Falls back to set_aside if the slide is not possible."""
        geo, arm = self.geo, self.arm
        H = geo.dense(name, 0.008)
        hb = arm.body(name)
        foot = H[:, :2] - hb[:2]
        surf = float(H[:, 2].min())
        A = avoid[:, :2]
        def band(P):
            return P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.3)][:, :2]
        O = [band(geo.dense(n, 0.01)) for n in geo.names if n != name]
        O = np.concatenate([P for P in O if len(P)] + [np.zeros((0, 2))])
        tO = cKDTree(O) if len(O) else None
        tA = cKDTree(A) if len(A) else None
        fs = foot[:: max(1, len(foot) // 250)]
        best = None
        for r in np.arange(0.04, 0.26, 0.015):
            for a in np.linspace(0, 2 * np.pi, 32, endpoint=False):
                v = np.array([np.cos(a), np.sin(a)])
                c = hb[:2] + r * v
                if not (-0.32 < c[0] < 0.22 and abs(c[1]) < 0.30):
                    continue
                dA = float(np.min(tA.query(fs + c)[0])) if tA else 1.0
                if dA < 0.035:
                    continue
                # the whole slide must be clear of everything else
                okp = True
                for f in np.linspace(0.25, 1.0, 4):
                    if tO is not None and float(np.min(tO.query(fs + hb[:2] + v * r * f)[0])) < 0.012:
                        okp = False
                        break
                if okp:
                    best = (r, v, c)
                    break
            if best:
                break
        if best is None:
            self.log(f"  no clear slide for {name}: lifting it aside")
            return self.set_aside(name, avoid)
        r, v, c = best
        self.log(f"  sliding {name} {r * 100:.0f} cm along {np.round(v, 2)} out of the drawer's way")
        g = plan_grasp(geo, name)
        p = g["p"].copy()
        yaw = arm.best_yaw(g["yaw"], at=p[:2])
        if arm.grip > 0 or arm.opening() < 0.07:
            arm.set_grip(False, 5)
        self.transit(p[:2], p[2] + 0.05, yaw, exclude=(name,))
        arm.goto(p, yaw=yaw, tol=0.004, max_n=40, vmax=0.6, settle=1, open_to=0.05 if g.get("kind") == "rim" else None)
        arm.set_grip(True, 10)
        if arm.opening() < 0.0015:
            self.log("  slide grip failed, lifting instead")
            arm.set_grip(False, 5)
            return self.set_aside(name, avoid)
        cur = arm.pos()
        end = cur[:2] + v * r
        arm.goto([end[0], end[1], cur[2] + 0.004], yaw=yaw, tol=0.006, max_n=40, vmax=0.45)
        arm.set_grip(False, 6)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)

    def set_aside(self, name, avoid):
        """Move an object to a nearby free table spot clear of the given points (e.g. where a drawer will open)."""
        geo, arm = self.geo, self.arm
        self.pick(name)
        H = cloud(geo, name, 3)
        hb = arm.body(name)
        foot = H[:, :2] - hb[:2]
        surf = H[:, 2].min() - 0.0                     # it was standing on this surface
        A = avoid[:, :2]
        others = [geo.points(n) for n in self.E.objects_dict if n != name]
        others = [P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.3)][:, :2] for P in others]
        O = np.concatenate([P for P in others if len(P)] + [np.zeros((0, 2))])
        fix = [geo.points(n) for n in geo.names if n not in self.E.objects_dict and n != name]
        fix = [P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.3)][:, :2] for P in fix]
        Fx = np.concatenate([P for P in fix if len(P)] + [np.zeros((0, 2))])
        home = self.held["grasp"]["p"][:2] if self.held else hb[:2]
        best, bkey = None, None
        for r in np.arange(0.08, 0.34, 0.02):
            for a in np.linspace(0, 2 * np.pi, 24, endpoint=False):
                c = hb[:2] + r * np.array([np.cos(a), np.sin(a)])
                if not (-0.32 < c[0] < 0.22 and abs(c[1]) < 0.30):
                    continue
                F = foot + c
                dA = np.min(np.linalg.norm(A[:, None] - F[None], axis=2)) if len(A) else 1
                dO = np.min(np.linalg.norm(O[:, None] - F[None], axis=2)) if len(O) else 1
                dF = np.min(np.linalg.norm(Fx[:, None] - F[None], axis=2)) if len(Fx) else 1
                ok = dA > 0.04 and dO > 0.025 and dF > 0.03
                key = (ok, -r)
                if bkey is None or key > bkey:
                    best, bkey = c, key
        self.log(f"  set aside {name} at {np.round(best, 3)} (ok={bkey[0]})")
        hi = self.held_info()
        yaw = self.held["yaw"]
        goal_xy = best - hi["off"]
        z_release = surf + 0.012 - hi["bottom"]
        self.transit(goal_xy, z_release + 0.05, yaw)
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.005, max_n=40, vmax=0.5, settle=2)
        arm.set_grip(False, 7)
        self.held = None
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.08], yaw=yaw, tol=0.012, max_n=25)

    def place_lying(self, target, h, room):
        """An object too tall to stand in a drawer (a bottle): stand it at one end of the drawer, then tip it over
        along the drawer's width so it lies flat and the drawer can shut over it."""
        arm, geo = self.arm, self.geo
        name = self.held["name"]
        J = self.joint_of(target)
        dopen = -J["axis"]
        lat = np.array([-dopen[1], dopen[0]])
        pos, mat, tsize, size = geo.site(target)
        Hc = cloud(geo, name, 3)
        rad = float(np.max(np.linalg.norm(Hc[:, :2] - Hc[:, :2].mean(0), axis=1)))
        half_lat = float(abs(np.array([abs(lat[0]), abs(lat[1])]) @ tsize[:2]))
        end = pos[:2] - lat * max(half_lat - rad - 0.012, 0.0)
        self.log(f"  {name} is {h * 100:.0f} cm tall, the drawer has {room * 100:.0f} cm: standing it at one end to tip it over")
        self.place(target, mode="in", xy_override=end)
        # tip it: push near its top toward the far end of the drawer
        b = arm.body(name)
        top = float(cloud(geo, name, 3)[:, 2].max())
        yaw = arm.best_yaw(np.arctan2(lat[1], lat[0]) + np.pi / 2)
        arm.set_grip(True, 4)
        st = b[:2] - lat * (rad + 0.03)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], max(cur[2], top + 0.05)], yaw=yaw, tol=0.02, max_n=20)
        arm.goto([st[0], st[1], top + 0.05], yaw=yaw, tol=0.01, max_n=30)
        arm.goto([st[0], st[1], top - 0.03], yaw=yaw, tol=0.008, max_n=20)
        en = st + lat * 0.12
        arm.goto([en[0], en[1], top - 0.05], yaw=yaw, tol=0.01, max_n=30, vmax=0.5)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], top + 0.06], yaw=yaw, tol=0.015, max_n=20)
        arm.set_grip(False, 3)
        Hn = cloud(geo, name, 3)
        self.log(f"  after tipping: {np.ptp(Hn[:, 2]) * 100:.1f} cm tall")
        return name

    def _too_tall_for_drawer(self, target):
        """For a drawer: the held object's height and the free height above the drawer floor once it is shut."""
        try:
            J = self.joint_of(target)
        except Exception:
            return None
        if J["type"] != 2:
            return None
        pos, mat, tsize, size = self.geo.site(target)
        Hc = cloud(self.geo, self.held["name"], 3)
        h = float(np.ptp(Hc[:, 2]))
        room = 2 * float(tsize[2])
        return (h, room) if h > room + 0.01 else None

    def place(self, target, mode="on", drop=0.012, slot=None, xy_override=None):
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        if mode == "in":
            side = self.enclosure(target)
            if side is not None:
                return self.insert(target, side)
            tall = self._too_tall_for_drawer(target) if xy_override is None else None
            if tall is not None:
                return self.place_lying(target, *tall)
        if xy_override is not None:
            pos_, mat_, tsize_, size_ = self.geo.site(target)
            xy = np.asarray(xy_override, float)
            surf = self.geo.surface_z(xy, 0.03, exclude=(self.held["name"],), zmax=pos_[2] + tsize_[2] - 0.005)
            surf = surf if surf is not None else pos_[2] - tsize_[2]
            spos, tsize = pos_, tsize_
        else:
            xy, surf, spos, tsize = self.target_spot(target, mode, slot=slot)
        hi = self.held_info()
        yaw = arm.yaw()
        rots = [0.0]
        if not str(target).endswith("contain_region") or "basket" in str(target):
            rots += [np.pi / 2, -np.pi / 2]
        best = None
        for rot in rots:
            cr, sr = np.cos(rot), np.sin(rot)
            off = np.array([[cr, -sr], [sr, cr]]) @ hi["off"]
            q = abs(arm.q7_pred(yaw + rot, xy - off))
            key = (q > arm.Q7_LIM, abs(rot) > 0, q)
            if best is None or key < best[0]:
                best = (key, rot, off)
        _, rot, off = best
        if rot:
            self.log(f"  turning {self.held['name']} by {np.degrees(rot):.0f} deg so the wrist can reach")
            yaw = yaw + rot
            self.held["yaw"] = yaw
        goal_xy = xy - off
        z_release = surf + drop - hi["bottom"]
        # what is really under the held object and under the fingers there (a bowl's floor curves up)
        try:
            hname = self.held["name"]
            Hc = cloud(self.geo, hname, 3)
            gp = arm.pos()
            cr, sr = np.cos(rot), np.sin(rot)
            Rr = np.array([[cr, -sr], [sr, cr]])
            F = (Hc[:, :2] - gp[:2]) @ Rr.T + goal_xy
            u = np.array([np.cos(yaw), np.sin(yaw)])
            fingers = np.array([goal_xy + u * (arm.opening() / 2 + 0.006), goal_xy - u * (arm.opening() / 2 + 0.006)])
            T = np.concatenate([self.geo.dense(n, 0.01) for n in self.geo.names if n != hname])
            T = T[(T[:, 2] < gp[2] + 0.02)]
            if len(T):
                ft = cKDTree(F)
                dd, _ = ft.query(T[:, :2], k=1)
                under = T[dd < 0.007]                       # only what is right under the held object's own outline
                if len(under):
                    z_release = max(z_release, float(under[:, 2].max()) + 0.006 - hi["bottom"])
                fz = [T[np.linalg.norm(T[:, :2] - f, axis=1) < 0.014][:, 2] for f in fingers]
                fz = [z.max() for z in fz if len(z)]
                if fz:
                    z_release = max(z_release, max(fz) + 0.0095 + 0.006)
        except Exception:
            pass
        self.transit(goal_xy, z_release + 0.05, yaw, exclude=() if target in self.E.objects_dict else (target,),
                     clearance=0.025 if mode == "in" else 0.035)
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.004, max_n=40, vmax=0.5, settle=2)
        # correct the xy once more using the object's actual position (only if it is off)
        hi = self.held_info()
        goal_xy = xy - hi["off"]
        if np.linalg.norm(arm.pos()[:2] - goal_xy) > 0.004:
            arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.003, max_n=20, vmax=0.3)
        arm.set_grip(False, 7)
        name = self.held["name"]
        self.held = None
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.07], yaw=yaw, tol=0.012, max_n=25)
        return name

    # -------- articulated parts
    def joint_of(self, target):
        """Joint driving a drawer region / door / knob: name, id, current qpos, world axis, anchor, moving body."""
        E, m, d = self.E, self.arm.m, self.arm.d
        if target in E.object_sites_dict and getattr(E.object_sites_dict[target], "joints", None):
            jn = E.object_sites_dict[target].joints[0]
        else:
            obj = E.get_object(target)
            js = [j for j in getattr(obj, "joints", []) if mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j) >= 0
                  and m.jnt_type[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j)] in (2, 3)]
            if not js:
                raise SkillError(f"{target} has no moving part")
            jn = js[0]
        j = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, jn)
        return dict(name=jn, id=j, adr=m.jnt_qposadr[j], type=int(m.jnt_type[j]), axis=d.xaxis[j].copy(), anchor=d.xanchor[j].copy(),
                    body=m.jnt_bodyid[j], range=m.jnt_range[j].copy())

    def qpos(self, J):
        return float(self.arm.d.qpos[J["adr"]])

    def moving_points(self, J):
        m, d = self.arm.m, self.arm.d
        bodies = set(body_subtree(m, J["body"]))
        out = []
        for g in range(m.ngeom):
            if m.geom_bodyid[g] in bodies and (m.geom_contype[g] or m.geom_conaffinity[g]):
                out.append(box_cloud(d.geom_xpos[g], d.geom_xmat[g].reshape(3, 3), m.geom_size[g], 3) if m.geom_type[g] == mujoco.mjtGeom.mjGEOM_BOX
                           else geom_points(m, d, g))
        return np.concatenate(out)

    def drawer_handle(self, J):
        dopen = -J["axis"]
        P = self.moving_points(J)
        proj = P @ dopen
        H = P[proj > proj.max() - 0.012]
        return H.mean(0), H.min(0), H.max(0), dopen

    def release_and_clear(self, back=None, up=0.06, down_after=False):
        arm = self.arm
        arm.set_grip(False, 6)
        cur = arm.pos()
        if back is not None:
            arm.goto(cur + back, R=arm.rot(), tol=0.01, max_n=20)
            cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + up], R=arm.rot(), tol=0.015, max_n=20)
        if down_after:                                  # point the hand down again (top-down skills follow)
            x = arm.rot()[:, 0]
            yaw = np.arctan2(arm.rot()[1, 1], arm.rot()[0, 1]) if abs(x[2]) > 0.7 else arm.yaw()
            cur = arm.pos()
            arm.goto(cur, R=rdown(yaw), tol=0.02, rtol=0.06, max_n=30)

    def is_open(self, target):
        st = self.E.object_states_dict[target]
        return st.is_open()

    def _side_R(self, dopen):
        zx = -dopen
        xx = np.array([0.0, 0.0, 1.0])
        R = np.stack([xx, np.cross(zx, xx), zx], axis=1)
        R, _ = self._twin(R, 1)
        return R

    def _twin(self, R, axis_keep):
        """The gripper is symmetric under a half turn about its approach axis: of R and its twin, pick the one
        reachable from the current top-down yaw by a pure tilt about the column `axis_keep` (0 = x, 1 = y)."""
        arm = self.arm
        T = R @ np.diag([-1.0, -1.0, 1.0])
        def parent_yaw(Q):
            v = Q[:, axis_keep]
            # rdown(yaw): x col = (c, s, 0), y col = (s, -c, 0)
            return np.arctan2(v[1], v[0]) if axis_keep == 0 else np.arctan2(v[0], -v[1])
        cy = arm.yaw()
        def dist(a):
            return abs((a - cy + np.pi) % (2 * np.pi) - np.pi)
        yR, yT = parent_yaw(R), parent_yaw(T)
        return (R, yR) if dist(yR) <= dist(yT) else (T, yT)

    def _side_approach(self, c, dopen, R, back=0.07):
        arm = self.arm
        start = c + dopen * back
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start[:2], 0.06, exclude=())
        zs = max(c[2] + 0.06, min(top + 0.05, c[2] + 0.12))
        if cur[2] < zs - 0.01:
            arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
        # line the hand up top-down first, then tilt it over: one smooth rotation instead of a tumble
        v = R[:, 1]
        yaw0 = np.arctan2(v[0], -v[1])
        if abs((yaw0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > 1.0:
            arm.goto([start[0], start[1], zs], R=rdown(yaw0), tol=0.05, max_n=25, rtol=0.35)
        arm.goto([start[0], start[1], zs], R=R, tol=0.03, max_n=50, rtol=0.28)
        arm.goto(start, R=R, tol=0.012, max_n=25, rtol=0.08)

    def _side_leave(self, dopen, R):
        arm = self.arm
        cur = arm.pos()
        arm.goto(cur + dopen * 0.03, R=R, tol=0.015, max_n=6)
        # back toward the arm's base (the pull leaves it stretched), turning the hand down on the way
        cur = arm.pos()
        yaw = np.arctan2(-dopen[1], -dopen[0]) + np.pi / 2
        arm.goto(cur + np.array([-0.10, 0.0, 0.08]), R=rdown(arm.best_yaw(yaw)), tol=0.04, rtol=0.35, max_n=14)

    def open(self, target):
        """Open a drawer (grasp the handle bar from the front with a sideways gripper, then pull)."""
        if self.held:
            raise SkillError("hands are full")
        J = self.joint_of(target)
        if J["type"] != 2:
            return self.swing(target, opening=True)
        if self.is_open(target):
            return                                   # already open: nothing to do
        arm = self.arm
        for attempt in range(3):
            c, lo, hi, dopen = self.drawer_handle(J)
            R = self._side_R(dopen)
            arm.set_grip(False, 3)
            self._side_approach(c, dopen, R, back=0.055)
            arm.goto(c + dopen * 0.004, R=R, tol=0.007, max_n=30, vmax=0.7, settle=1)
            arm.set_grip(True, 8)
            for _ in range(4):
                need = 0.165 + self.qpos(J)                    # cabinets: open below -0.14 (limit -0.16)
                q_before = self.qpos(J)
                cur = arm.pos()
                arm.goto(cur + dopen * max(need, 0.03), R=R, tol=0.01, max_n=40, vmax=0.8)
                if self.is_open(target) or abs(self.qpos(J) - q_before) < 0.01:
                    break
            arm.set_grip(False, 5)
            if self.is_open(target):
                break
            self.log(f"  open {target}: slipped at qpos {self.qpos(J):.3f}, regrasping")
            cur = arm.pos()
            arm.goto(cur + dopen * 0.05, R=R, tol=0.01, max_n=15)
        self._side_leave(dopen, R)
        if not self.is_open(target):
            raise SkillError(f"could not open {target} (qpos {self.qpos(J):.3f})")

    def _pitched_R(self, dopen, theta):
        """Fingers point down and into the cabinet at angle theta from vertical; closing axis horizontal across the drawer."""
        din = -np.asarray(dopen, float)
        din[2] = 0
        din /= np.linalg.norm(din) + 1e-9
        zc = np.array([din[0] * np.sin(theta), din[1] * np.sin(theta), -np.cos(theta)])
        xc = np.array([-din[1], din[0], 0.0])
        yc = np.cross(zc, xc)
        R = np.stack([xc, yc, zc], axis=1)
        if np.linalg.det(R) < 0:
            xc = -xc
            R = np.stack([xc, np.cross(zc, xc), zc], axis=1)
        return R

    def close(self, target):
        """Close a drawer: push its handle with closed fingers pitched toward the cabinet, so the hand
        stays clear of the drawers above (and of the table for a bottom drawer). Doors swing shut."""
        if self.held:
            raise SkillError("hands are full")
        J = self.joint_of(target)
        if J["type"] != 2:
            return self.swing(target, opening=False)
        arm = self.arm
        st = self.E.object_states_dict[target]
        if st.is_close():
            return                                   # already closed
        c, lo, hi, dopen = self.drawer_handle(J)
        theta = np.radians(55)
        R = self._pitched_R(dopen, theta)
        arm.set_grip(True, 4)
        # grip site sits a little behind and above the fingertip contact point
        tip_back = 0.016
        start = c + dopen * (tip_back + 0.05)
        # of the two equivalent hand orientations (half turn about the fingers), take the one the wrist can reach
        T = R @ np.diag([-1.0, -1.0, 1.0])
        def wcost(Q):
            y0 = np.arctan2(Q[1, 0], Q[0, 0])
            r = abs((y0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi)
            q = abs(arm.q7_pred(y0, start[:2]))
            return q > arm.Q7_LIM
        if wcost(R) and not wcost(T):
            R = T
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start[:2], 0.06, exclude=())
        zs = max(c[2] + 0.07, min(top + 0.06, c[2] + 0.14))
        arm.goto([start[0], start[1], max(zs, cur[2])], yaw=arm.yaw(), tol=0.02, max_n=30, rtol=0.5)
        arm.goto([start[0], start[1], zs], R=R, tol=0.015, max_n=40, rtol=0.1)
        rerr = np.linalg.norm(Rot.from_matrix(R @ arm.rot().T).as_rotvec())
        if rerr > 0.25:                                # the wrist ran out of travel: use the twin orientation
            self.log(f"  close: wrist could not reach the tilt (err {rerr:.2f} rad), trying the twin")
            R = R @ np.diag([-1.0, -1.0, 1.0])
            cur = arm.pos()
            arm.goto([cur[0], cur[1], cur[2]], R=rdown(np.arctan2(R[1, 0], R[0, 0])), tol=0.03, max_n=30, rtol=0.2)
            arm.goto([start[0], start[1], zs], R=R, tol=0.015, max_n=40, rtol=0.1)
        arm.goto([start[0], start[1], c[2] + 0.004], R=R, tol=0.008, max_n=30, rtol=0.08)
        for _ in range(5):
            c, lo, hi, dopen = self.drawer_handle(J)
            q = self.qpos(J)
            push = -q + 0.03
            tgt = c + dopen * tip_back - dopen * push
            tgt[2] = c[2] + 0.004
            arm.goto(tgt, R=R, tol=0.006, max_n=40, vmax=0.5, rtol=0.1)
            arm.hold(2)
            if st.is_close():
                break
        cur = arm.pos()
        arm.goto(cur + dopen * 0.05 + np.array([0, 0, 0.03]), R=R, tol=0.012, max_n=20, rtol=0.15)
        cur = arm.pos()
        yaw = np.arctan2(dopen[1], dopen[0]) + np.pi / 2
        arm.goto(cur + np.array([-0.06, 0, 0.06]), R=rdown(arm.best_yaw(yaw)), tol=0.02, rtol=0.08, max_n=30)
        arm.set_grip(False, 3)
        if not st.is_close():
            raise SkillError(f"could not close {target} (qpos {self.qpos(J):.4f})")

    def swing(self, target, opening):
        """Hinged door (microwave): push the door near its free edge along its arc."""
        arm = self.arm
        J = self.joint_of(target)
        st = self.E.object_states_dict[target]
        axis, hinge = J["axis"], J["anchor"]
        sign = 1.0 if not opening else -1.0                 # microwave: closing raises qpos toward 0
        arm.set_grip(True, 3)
        P = self.moving_points(J)
        zmid = (P[:, 2].min() + P[:, 2].max()) / 2
        for it in range(60):
            P = self.moving_points(J)
            r = P[:, :2] - hinge[:2]
            dist = np.linalg.norm(r, axis=1)
            far = P[np.argmax(dist)]
            rv = far[:2] - hinge[:2]
            L = np.linalg.norm(rv)
            rh = rv / L
            tdir = sign * np.array([-rh[1], rh[0]]) * np.sign(axis[2])   # direction the push point moves
            push_pt = hinge[:2] + rh * (L - 0.04)
            src = push_pt - tdir * 0.035
            if it == 0:
                yaw = arm.best_yaw(np.arctan2(rh[1], rh[0]))
                self.transit(src, zmid + 0.06, yaw)
                arm.goto([src[0], src[1], zmid], yaw=yaw, tol=0.008, max_n=40)
            done = st.is_close() if not opening else st.is_open()
            if done:
                break
            # aim ahead along the arc
            ang = 0.25 * sign * np.sign(axis[2])
            ca, sa = np.cos(ang), np.sin(ang)
            ahead = hinge[:2] + (L - 0.04) * np.array([ca * rh[0] - sa * rh[1], sa * rh[0] + ca * rh[1]])
            tgt = ahead - tdir * 0.012
            arm.goto([tgt[0], tgt[1], zmid], yaw=yaw, tol=0.01, max_n=6, vmax=0.6)
        cur = arm.pos()
        back = -tdir * 0.05
        arm.goto([cur[0] + back[0], cur[1] + back[1], cur[2] + 0.04], yaw=yaw, tol=0.015, max_n=15)
        arm.set_grip(False, 3)
        if not (st.is_close() if not opening else st.is_open()):
            raise SkillError(f"could not {'open' if opening else 'close'} {target} (qpos {self.qpos(J):.3f})")

    # -------- knobs
    def turn(self, target, on=True):
        if self.held:
            raise SkillError("hands are full")
        arm = self.arm
        J = self.joint_of(target)
        st = self.E.object_states_dict[target]
        if (on and st.turn_on()) or (not on and st.turn_off()):
            return
        P = self.moving_points(J)
        top = P[P[:, 2] > P[:, 2].max() - 0.02]
        c = top[:, :2].mean(0)
        # the raised bar of the dial: pinch across its thinnest direction
        best = None
        for ang in np.linspace(0, np.pi, 18, endpoint=False):
            n = np.array([np.cos(ang), np.sin(ang)])
            w = np.ptp((top[:, :2] - c) @ n)
            if best is None or w < best[0]:
                best = (w, ang)
        zg = P[:, 2].max() - 0.01
        yaw0 = arm.best_yaw(best[1])
        arm.set_grip(False, 3)
        self.transit(c, zg + 0.06, yaw0)
        arm.goto([c[0], c[1], zg], yaw=yaw0, tol=0.004, max_n=40, vmax=0.5, settle=2)
        arm.set_grip(True, 8)
        target_q = 0.85 if on else -0.004
        for _ in range(3):
            dq = target_q - self.qpos(J)
            yaw1 = arm.yaw() + dq * np.sign(J["axis"][2])
            arm.goto([c[0], c[1], zg], yaw=yaw1, tol=0.006, max_n=30, rtol=0.03)
            if (on and st.turn_on()) or (not on and st.turn_off()):
                break
        self.release_and_clear(up=0.06)
        if not ((on and st.turn_on()) or (not on and st.turn_off())):
            raise SkillError(f"could not turn {'on' if on else 'off'} {target} (qpos {self.qpos(J):.3f})")

    def turn_on(self, target):
        return self.turn(target, True)

    def turn_off(self, target):
        return self.turn(target, False)

    # -------- push a flat object along the table
    def push(self, name, target):
        """Slide a plate or bowl to a spot on the same surface by pushing its outer edge (the hand's long side
        along the push, so it fits between obstacles). Other objects: pick and place (same end state)."""
        if self.held:
            raise SkillError("hands are full")
        kind = self.geo.kind(name).lower()
        if not any(k in kind for k in ("plate", "bowl")) or not getattr(self, "PUSH_FLAT", False):
            # same end state as a push, and far more reliable around clutter: lift it over and set it down
            self.pick(name)
            return self.place(target, mode="on")
        arm, geo = self.arm, self.geo
        pos = geo.site(target)[0] if target in self.E.object_sites_dict else self.arm.body(target)
        goal = pos[:2]
        for it in range(3):
            P = cloud(geo, name, 3)
            lo, hi = P.min(0), P.max(0)
            b = arm.body(name)[:2]
            v = goal - b
            dist = np.linalg.norm(v)
            if dist < 0.012:
                break
            v = v / dist
            rad = float(np.max((P[:, :2] - b) @ -v))
            start = b - v * (rad + 0.022)
            z = lo[2] + 0.014                                     # fingertips ~5 mm above the support
            yaw = arm.best_yaw(np.arctan2(v[1], v[0]))            # closing axis (hand's long side) along the push
            arm.set_grip(True, 3)
            self.transit(start, z + 0.05, yaw, exclude=(name,))
            arm.goto([start[0], start[1], z], yaw=yaw, tol=0.005, max_n=40, vmax=0.5)
            end = b + v * (dist - rad - 0.012) - v * 0.0
            end = start + v * dist
            arm.goto([end[0], end[1], z], yaw=yaw, tol=0.004, max_n=70, vmax=0.35)
            cur = arm.pos()
            arm.goto([cur[0] - v[0] * 0.02, cur[1] - v[1] * 0.02, cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=20)
        arm.set_grip(False, 3)


class Slipped(SkillError):
    """The fingers closed on nothing while carrying: what was held fell out on the way."""
