"""K9D-v2-RGB: the colour-only version's "depth camera" (no depth sensor anywhere).

* Hand camera: depth by multi-view stereo (rgbstereo) from its own recent colour pictures. Each picture's camera pose
  comes from the arm's joint angles (forward kinematics) and the camera's mount (calibration). The arm moves anyway;
  where it has not moved enough to the side, it makes a short scan movement (scan()).
* Fixed camera: it never moves, so it cannot see depth by itself. Its depth is what the hand camera has already
  measured (the fused point map, drawn into the fixed camera's picture nearest-first), and, where nothing was
  measured, the table plane (found by the hand camera) - table points are only used to know the table's height.
* The point map forgets what a new hand-camera look shows to be gone (seen through) and keeps what it cannot see.
* The robot's own arm, hand and fingers are masked out of every picture with the robot's own model and joint
  angles; what the hand holds is masked with its own held model.
"""
import os
import numpy as np
import cv2
import perceive as pc
import rgbstereo as rs
import rgbmarks

WRIST, AGENT = "robot0_eye_in_hand", "agentview"
VOX = 0.003


def render_rgb(env, cam):
    E = env.env
    H, W = getattr(E, "_cam_res", (E.camera_heights[0], E.camera_widths[0]))
    rgb = E.sim.render(camera_name=cam, width=W, height=H, depth=False)
    return rgb


def view_of(env, cam, rgb_raw=None):
    """A colour view: picture top-row-first, calibration K, T (camera-to-world, OpenCV axes)."""
    sim = env.env.sim
    rgb = (render_rgb(env, cam) if rgb_raw is None else rgb_raw)[::-1].copy()
    H, W = rgb.shape[:2]
    K, T = pc._intrinsics(sim, cam, H, W)
    return dict(cam=cam, rgb=rgb, K=K, T=T, H=H, W=W)


class RGBDepth:
    def __init__(self, env, log=None):
        self.env, self.sim = env, env.env.sim
        self.log = log or (lambda *a: None)
        self.frames = []            # hand-camera views of the current epoch (since the hand last opened or closed)
        self.epoch = 0
        self._grip = None
        self.P = np.zeros((0, 3))   # fused point map (world) and colours
        self.C = np.zeros((0, 3))
        self.table_z = None
        self.bounds = None
        self.held_fn = None         # () -> held object's points (world) or None
        self.max_frames = int(os.environ.get("K9D_RGB_FRAMES", "160"))

    # ---------------------------------------------------------------- pictures while the arm moves
    def mask_robot(self, v):
        m = rgbmarks.robot_pixels(self.sim, v)
        if self.held_fn is not None:
            H = self.held_fn()
            if H is not None and len(H):
                m |= self._project_mask(v, H, 3)
        return m

    def _project_mask(self, v, P, rad):
        Ti = np.linalg.inv(v["T"])
        Pc = (Ti[:3, :3] @ P.T).T + Ti[:3, 3]
        ok = Pc[:, 2] > 0.01
        m = np.zeros((v["H"], v["W"]), np.uint8)
        if ok.any():
            u = (v["K"][0, 0] * Pc[ok, 0] / Pc[ok, 2] + v["K"][0, 2]).astype(int)
            w = (v["K"][1, 1] * Pc[ok, 1] / Pc[ok, 2] + v["K"][1, 2]).astype(int)
            inb = (u >= 0) & (u < v["W"]) & (w >= 0) & (w < v["H"])
            m[w[inb], u[inb]] = 1
            m = cv2.dilate(m, np.ones((2 * rad + 1, 2 * rad + 1), np.uint8))
        return m.astype(bool)

    def on_step(self, arm, obs=None):
        """Called after every simulator step: keep a hand-camera picture whenever the camera has moved."""
        g = arm.grip > 0
        if self._grip is not None and g != self._grip:
            self.new_epoch()
        self._grip = g
        pos = pc._intrinsics(self.sim, WRIST, 256, 256)[1][:3, 3]     # sensed end-effector pose times the mount
        if self.frames and np.linalg.norm(pos - self.frames[-1]["T"][:3, 3]) < 0.004:
            return
        self.add(arm.t)

    def add(self, t=0):
        v = view_of(self.env, WRIST)
        v["rob"] = self.mask_robot(v)
        v["t"] = t
        v["epoch"] = self.epoch
        self.frames.append(v)
        if len(self.frames) > self.max_frames:
            # keep the first one of the epoch (often the reference) and thin the rest
            self.frames = self.frames[:1] + self.frames[-(self.max_frames - 1):]
        return v

    def new_epoch(self):
        self.epoch += 1
        self.frames = []

    # ---------------------------------------------------------------- depth for one hand-camera picture
    def _range(self, v):
        cz = float(v["T"][2, 3])
        if self.table_z is None:
            return 0.10, 1.0
        h = max(cz - self.table_z, 0.05)
        # things stand at most ~0.65 of the camera's height above the table between it and the table (closer is the
        # robot's own hand, masked); depth samples nearer than that are wasted
        return max(0.04, 0.35 * h, h - 0.42), min(1.4, h * 1.6 + 0.08)

    def sources(self, ref, ns=6, pool=None):
        pool = self.frames if pool is None else pool
        dmin, dmax = self._range(ref)
        h = max((float(ref["T"][2, 3]) - self.table_z) if self.table_z is not None else 0.3, 0.06)
        bmin, bmax = max(0.012, 0.09 * h), min(0.16, 0.5 * h)
        c0 = ref["T"][:3, 3]
        z0 = ref["T"][:3, 2]
        cand = []
        for v in pool:
            if v is ref:
                continue
            b = v["T"][:3, 3] - c0
            lat = b - (b @ z0) * z0                      # sideways part of the baseline (what gives depth)
            if bmin < np.linalg.norm(lat) < bmax and float(v["T"][:3, 2] @ z0) > 0.97:
                cand.append((np.arctan2(lat[1], lat[0]), np.linalg.norm(lat), v))
        sel = []
        for k in range(ns):
            lo = -np.pi + 2 * np.pi * k / ns
            grp = [c for c in cand if lo <= c[0] < lo + 2 * np.pi / ns]
            if grp:
                sel.append(max(grp, key=lambda c: c[1])[2])
        if len(sel) < min(ns, 4):
            # pictures along one line (the hand came straight across): several distances along it still give depth
            rest = sorted([c for c in cand if not any(c[2] is v for v in sel)], key=lambda c: -c[1])
            for c in rest:
                if all(np.linalg.norm(c[2]["T"][:3, 3] - v["T"][:3, 3]) > 0.4 * bmin for v in sel):
                    sel.append(c[2])
                if len(sel) >= min(ns, 4):
                    break
        return sel

    def has_baseline(self, ref, need=2):
        return len(self.sources(ref)) >= need

    def depth(self, ref, strict=True):
        srcs = self.sources(ref)
        if len(srcs) < 2:
            return None
        dmin, dmax = self._range(ref)
        n = int(os.environ.get("K9D_RGB_NDEPTH", "128"))
        if os.environ.get("K9D_RGB_SGM", "1") != "0":
            # semi-global matching + speckle removal (scored on 4 scenes against the simulator's depth, dev only:
            # objects 43-67% of their pixels measured, 2-5% more than 1 cm off; plain winner-take-all: 10-18% off)
            d, _ = rs.depth_sgm(ref, srcs, dmin, dmax, n=n, win=5, kbest=min(3, len(srcs)))
            return d
        d, _ = rs.depth_from(ref, srcs, dmin, dmax, n=n, win=5, kbest=min(3, len(srcs)))
        if strict and len(srcs) >= 3:
            # a second reference (the farthest source, with the others as its sources): keep what both agree on
            ref2 = max(srcs, key=lambda v: np.linalg.norm(v["T"][:3, 3] - ref["T"][:3, 3]))
            s2 = [v for v in self.sources(ref2) if v is not ref2]
            if len(s2) >= 2:
                d2, _ = rs.depth_from(ref2, s2, *self._range(ref2), n=n, win=5, kbest=min(3, len(s2)))
                d = rs.consistent(ref, d, [(ref2, d2)], need=1)
        return d

    # ---------------------------------------------------------------- the point map
    def fuse(self, v, d, margin=0.006):
        """Add a hand-camera depth map to the map; points it shows to be gone (seen through) are dropped."""
        P, vs, us = rs.backproject_view(v, d)
        C = v["rgb"][vs, us].astype(np.float32) / 255.0
        if self.table_z is None and len(P) > 500:
            self.table_z = pc.table_height(P)
        if len(self.P):
            Ti = np.linalg.inv(v["T"])
            Pc = (Ti[:3, :3] @ self.P.T).T + Ti[:3, 3]
            z = Pc[:, 2]
            ok = z > 0.02
            u = np.full(len(z), -1)
            w = np.full(len(z), -1)
            u[ok] = np.round(v["K"][0, 0] * Pc[ok, 0] / z[ok] + v["K"][0, 2]).astype(int)
            w[ok] = np.round(v["K"][1, 1] * Pc[ok, 1] / z[ok] + v["K"][1, 2]).astype(int)
            inb = ok & (u >= 0) & (u < v["W"]) & (w >= 0) & (w < v["H"])
            dm = np.zeros(len(z))
            dm[inb] = d[w[inb], u[inb]]
            # in view and measured there: in front of the measured surface = seen through (gone); at it = replaced
            drop = inb & (dm > 0) & (z < dm + margin)
            self.P, self.C = self.P[~drop], self.C[~drop]
        self.P = np.vstack([self.P, P])
        self.C = np.vstack([self.C, C])
        key = np.floor(self.P / VOX).astype(np.int64)
        # newest wins inside a voxel: unique keeps the first occurrence, so look at the reversed list
        rk = key[::-1]
        _, fr = np.unique(rk, axis=0, return_index=True)
        idx = len(self.P) - 1 - fr
        self.P, self.C = self.P[idx], self.C[idx]

    def zbuffer(self, v, P=None, rad=1):
        """Depth of the map as the view would see it (nearest point per pixel, splatted rad pixels)."""
        P = self.P if P is None else P
        H, W = v["H"], v["W"]
        D = np.zeros((H, W))
        if not len(P):
            return D
        Ti = np.linalg.inv(v["T"])
        Pc = (Ti[:3, :3] @ P.T).T + Ti[:3, 3]
        ok = Pc[:, 2] > 0.02
        Pc = Pc[ok]
        u = np.round(v["K"][0, 0] * Pc[:, 0] / Pc[:, 2] + v["K"][0, 2]).astype(int)
        w = np.round(v["K"][1, 1] * Pc[:, 1] / Pc[:, 2] + v["K"][1, 2]).astype(int)
        z = Pc[:, 2]
        order = np.argsort(-z)                          # far first: near ones overwrite
        u, w, z = u[order], w[order], z[order]
        for dy in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                uu, ww = u + dx, w + dy
                inb = (uu >= 0) & (uu < W) & (ww >= 0) & (ww < H)
                cur = D[ww[inb], uu[inb]]
                zz = z[inb]
                take = (cur == 0) | (zz < cur)
                D[ww[inb][take], uu[inb][take]] = zz[take]
        return D

    def plane_depth(self, v):
        """Depth of the table plane along every pixel's ray (0 where the ray misses it or points away)."""
        if self.table_z is None:
            return np.zeros((v["H"], v["W"]))
        H, W = v["H"], v["W"]
        vs, us = np.mgrid[0:H, 0:W].astype(np.float64)
        K = v["K"]
        rc = np.stack([(us - K[0, 2]) / K[0, 0], (vs - K[1, 2]) / K[1, 1], np.ones_like(us)], -1)   # z = 1
        R, c = v["T"][:3, :3], v["T"][:3, 3]
        rz = rc @ R[2]                                   # world z change per unit camera depth
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (self.table_z - c[2]) / rz
        t[~np.isfinite(t) | (t <= 0)] = 0
        return t

    def agent_depth(self, v):
        D = self.zbuffer(v, rad=1)
        Dp = self.plane_depth(v)
        D = np.where(D > 0, D, Dp)
        return D

    # ---------------------------------------------------------------- a short sideways scan
    def scan(self, arm, radius=0.035, n=4, max_n=3):
        """Move the hand round a small circle in its own horizontal plane (pictures are taken on the way)."""
        p0 = arm.pos()
        for k in range(n + 1):
            a = 2 * np.pi * k / n
            arm.goto(p0 + np.array([radius * np.cos(a), radius * np.sin(a), 0.0]), tol=0.015, max_n=max_n)
        arm.goto(p0, tol=0.01, max_n=max_n + 2)
