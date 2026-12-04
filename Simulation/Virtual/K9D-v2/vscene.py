"""Scene from the robot's cameras: table plane, segments of what stands on it, and set-of-marks images for the VLM."""
import os
import numpy as np
import cv2
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

import perceive as pc

VOX = 0.004


def lab(C):
    return cv2.cvtColor(C.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_RGB2LAB).reshape(-1, 3)


def color_name(rgb):
    r, g, b = rgb
    hsv = cv2.cvtColor(np.uint8([[np.clip(np.asarray(rgb) * 255, 0, 255)]]), cv2.COLOR_RGB2HSV)[0, 0]
    h, s, v = int(hsv[0]) * 2, hsv[1] / 255.0, hsv[2] / 255.0
    if v < 0.18:
        return "black"
    if s < 0.18:
        return "white" if v > 0.8 else ("light gray" if v > 0.55 else ("gray" if v > 0.3 else "dark gray"))
    if s < 0.35 and 20 <= h < 50 and v > 0.6:
        return "beige"
    names = [(15, "red"), (40, "orange"), (65, "yellow"), (160, "green"), (195, "cyan"), (255, "blue"), (290, "purple"), (340, "pink"), (361, "red")]
    for lim, nm in names:
        if h < lim:
            if nm in ("orange", "red") and v < 0.55:
                return "brown" if nm == "orange" else "dark red"
            if nm == "orange" and s < 0.55:
                return "tan"
            return nm
    return "red"


from numba import njit


@njit(cache=True)
def _find(par, a):
    r = a
    while par[r] != r:
        r = par[r]
    while par[a] != r:
        nx = par[a]
        par[a] = r
        a = nx
    return r


@njit(cache=True)
def _felz(n, ea, eb, w, k):
    """Graph segmentation (Felzenszwalb-Huttenlocher) over voxels; edges must be sorted by weight."""
    par = np.arange(n)
    size = np.ones(n)
    internal = np.zeros(n)
    for i in range(len(w)):
        ra = _find(par, ea[i])
        rb = _find(par, eb[i])
        if ra == rb:
            continue
        if w[i] <= min(internal[ra] + k / size[ra], internal[rb] + k / size[rb]):
            if size[ra] < size[rb]:
                ra, rb = rb, ra
            par[rb] = ra
            size[ra] += size[rb]
            internal[ra] = w[i]
    out = np.empty(n, np.int64)
    for i in range(n):
        out[i] = _find(par, i)
    return out


def _components(n, pairs):
    if not len(pairs):
        return np.arange(n)
    A = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    return connected_components(A, directed=False)[1]


class Scene:
    """Built from one observation (list of captured views). Points are in world coordinates (m)."""

    def __init__(self, sim, views, table_z=None, bounds=None, keep_robot=False, extra=None):
        self.views = views
        Ps, Cs, Vs, UVs = [], [], [], []
        for vi, v in enumerate(views):
            P, C, uv = pc.backproject(v, stride=v.get("stride", 1))
            Ps.append(P); Cs.append(C); UVs.append(uv); Vs.append(np.full(len(P), vi))
        if extra is not None and len(extra[0]):
            # K9D-v2-RGB: points measured earlier by the hand camera (the fused map), as an extra "view"
            Ps.append(np.asarray(extra[0], float)); Cs.append(np.asarray(extra[1], np.float32))
            UVs.append(np.full((len(extra[0]), 2), -1)); Vs.append(np.full(len(extra[0]), len(views)))
        P, C, V, UV = np.concatenate(Ps), np.concatenate(Cs), np.concatenate(Vs), np.concatenate(UVs)
        self.table_z = pc.table_height(P) if table_z is None else table_z
        tz = self.table_z
        if bounds is None:
            onp = P[np.abs(P[:, 2] - tz) < 0.004]
            lo, hi = np.percentile(onp[:, :2], 0.5, axis=0), np.percentile(onp[:, :2], 99.5, axis=0)
            bounds = (lo - 0.12, hi + 0.12)
        self.bounds = bounds
        keep = (P[:, 2] > tz + 0.004) & (P[:, 2] < tz + 0.75)
        keep &= np.all(P[:, :2] > bounds[0], axis=1) & np.all(P[:, :2] < bounds[1], axis=1)
        # only what the arm can reach: within 0.95 m of its own base, in front of it. v2: 3 cm in front of the base
        # (was 12 cm, which cut away objects close to the robot where the robot stands nearer the table, as in the
        # Env scenes); the robot's own body, gripper and mount are removed by the robot mask below
        if pc.SENSE is None and pc.STRICT:
            raise RuntimeError("K9D-v2: scene built before the sensors were set up")
        b = (np.asarray(pc.SENSE.calib.base_pos[:2]) if pc.SENSE is not None       # where the robot stands (setup fact)
             else np.asarray(sim.data.body_xpos[sim.model.body_name2id("robot0_base")][:2]))
        clear = float(os.environ.get("K9D_BASE_CLEAR", "0.03"))
        keep &= (np.linalg.norm(P[:, :2] - b, axis=1) < 0.95) & (P[:, 0] > b[0] + clear)
        idx = np.where(keep)[0]
        if not keep_robot and len(idx):
            idx = idx[~pc.robot_mask(sim, P[idx])]
        self.raw = dict(P=P[idx], C=C[idx], V=V[idx], UV=UV[idx])
        # voxel grid
        key = np.floor(P[idx] / VOX).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        inv = inv.ravel()
        nv = len(first)
        cnt = np.bincount(inv, minlength=nv).astype(float)
        self.P = np.stack([np.bincount(inv, P[idx][:, k], nv) for k in range(3)], 1) / cnt[:, None]
        self.C = np.stack([np.bincount(inv, C[idx][:, k], nv) for k in range(3)], 1) / cnt[:, None]
        self.inv = inv
        self.lab = np.full(nv, -1)
        self.segs = {}

    # ---------------------------------------------------------- segmentation
    def segment(self, eps=0.0075, kfelz=200.0, min_seg=40, min_keep=12):
        P, C = self.P, self.C
        n = len(P)
        if n == 0:
            return self
        tree = cKDTree(P)
        pairs = tree.query_pairs(eps, output_type="ndarray")
        L = lab(C)
        dL = np.abs(L[pairs[:, 0], 0] - L[pairs[:, 1], 0]) * 0.3
        dab = np.linalg.norm(L[pairs[:, 0], 1:] - L[pairs[:, 1], 1:], axis=1)
        w = np.hypot(dL, dab)
        o = np.argsort(w, kind="stable")
        reg = _felz(n, pairs[o, 0].astype(np.int64), pairs[o, 1].astype(np.int64), w[o].astype(np.float64), float(kfelz))
        reg = np.unique(reg, return_inverse=True)[1].ravel()
        for _ in range(4):
            sizes = np.bincount(reg)
            small = sizes[reg] < min_seg
            if not small.any():
                break
            a, b = reg[pairs[:, 0]], reg[pairs[:, 1]]
            m = (a != b) & (small[pairs[:, 0]] | small[pairs[:, 1]])
            if not m.any():
                break
            # for each small region, the neighbour region it shares most edges with (prefer bigger neighbours)
            src = np.where(sizes[a[m]] < sizes[b[m]], a[m], b[m])
            dst = np.where(sizes[a[m]] < sizes[b[m]], b[m], a[m])
            ok = sizes[src] < min_seg
            src, dst = src[ok], dst[ok]
            if not len(src):
                break
            M = coo_matrix((np.ones(len(src)), (src, dst)), shape=(len(sizes), len(sizes))).tocsr()
            best = np.asarray(M.argmax(axis=1)).ravel()
            has = np.asarray(M.sum(axis=1)).ravel() > 0
            remap = np.arange(len(sizes))
            remap[has] = best[has]
            # resolve chains
            for _ in range(5):
                remap = remap[remap]
            reg = remap[reg]
        reg = np.unique(reg, return_inverse=True)[1].ravel()
        sizes = np.bincount(reg)
        # number segments: large first, front to back
        order = [r for r in np.argsort(-sizes) if sizes[r] >= min_keep]
        self.lab[:] = -1
        self.segs = {}
        cents = {r: P[reg == r].mean(0) for r in order}
        order.sort(key=lambda r: (-cents[r][0], cents[r][1]))
        for k, r in enumerate(order, start=1):
            m = reg == r
            self.lab[m] = k
        self._stats()
        return self

    def _stats(self):
        self.segs = {}
        for k in np.unique(self.lab[self.lab > 0]):
            m = self.lab == k
            Q, Cq = self.P[m], self.C[m]
            self.segs[int(k)] = dict(n=int(m.sum()), center=Q.mean(0), lo=Q.min(0), hi=Q.max(0),
                                     rgb=np.median(Cq, axis=0), cname=color_name(np.median(Cq, axis=0)))

    def points(self, ids):
        ids = [ids] if np.isscalar(ids) else list(ids)
        return self.P[np.isin(self.lab, ids)]

    def colors(self, ids):
        ids = [ids] if np.isscalar(ids) else list(ids)
        return self.C[np.isin(self.lab, ids)]

    # ---------------------------------------------------------- set-of-marks
    def label_image(self, vi):
        v = self.views[vi]
        img = np.zeros((v["H"], v["W"]), np.int32)
        sel = self.raw["V"] == vi
        uv = self.raw["UV"][sel]
        img[uv[:, 1], uv[:, 0]] = self.lab[self.inv[sel]]
        return img

    def som(self, vi, ids=None, scale=1.5, bg=None):
        """The view's image with each segment outlined and numbered. bg: the same camera's picture taken at a higher
        resolution at the same moment (drawn under the marks instead of the enlarged camera picture)."""
        v = self.views[vi]
        lab_img = self.label_image(vi)
        st = v.get("stride", 1)
        if st > 1:
            lab_img = cv2.dilate(lab_img.astype(np.float32), np.ones((st + 1, st + 1))).astype(np.int32)
        H, W = int(v["H"] * scale), int(v["W"] * scale)
        img = cv2.resize(v["rgb"] if bg is None else bg, (W, H), interpolation=cv2.INTER_CUBIC if bg is None else cv2.INTER_AREA)
        lab_up = cv2.resize(lab_img.astype(np.float32), (W, H), interpolation=cv2.INTER_NEAREST).astype(np.int32)
        out = img.copy()
        rng = np.random.RandomState(7)
        pal = (rng.rand(512, 3) * 200 + 55).astype(np.uint8)
        ids = sorted(self.segs) if ids is None else ids
        labels = []
        for k in ids:
            m = (lab_up == k).astype(np.uint8)
            if m.sum() < 12:
                continue
            col = tuple(int(c) for c in pal[k])
            tint = out.copy()
            tint[m > 0] = (0.78 * out[m > 0] + 0.22 * np.array(col)).astype(np.uint8)
            out = tint
            cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(out, cs, -1, col, 1)
            dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
            y, x = np.unravel_index(np.argmax(dt), dt.shape)
            labels.append((k, x, y, col))
        for k, x, y, col in labels:
            t = str(k)
            fs = 0.5
            (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
            x0, y0 = int(np.clip(x - tw / 2, 0, W - tw - 2)), int(np.clip(y + th / 2, th + 2, H - 2))
            cv2.rectangle(out, (x0 - 2, y0 - th - 2), (x0 + tw + 1, y0 + 2), (0, 0, 0), -1)
            cv2.putText(out, t, (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255), 1, cv2.LINE_AA)
        return out

    def table_text(self):
        """One line per segment: what the cameras measured (for the planner)."""
        lines = []
        for k, s in sorted(self.segs.items()):
            lo, hi = s["lo"], s["hi"]
            c = s["center"]
            ext = hi - lo
            shape = ""
            if ext[2] < 0.015 and max(ext[0], ext[1]) > 0.06 and min(ext[0], ext[1]) > 0.04:
                shape = "flat horizontal surface, "
            elif ext[2] < 0.015 and min(ext[0], ext[1]) < 0.02:
                shape = "thin edge or strip, "
            elif min(ext[0], ext[1]) < 0.015 and ext[2] > 0.04:
                shape = "vertical face, "
            lines.append(f"{k}: {s['cname']}, {shape}center ({c[0]*100:.0f},{c[1]*100:.0f}) cm, top {(hi[2]-self.table_z)*100:.1f} cm,"
                         f" spans x {lo[0]*100:.0f}..{hi[0]*100:.0f} y {lo[1]*100:.0f}..{hi[1]*100:.0f} z {(lo[2]-self.table_z)*100:.1f}..{(hi[2]-self.table_z)*100:.1f}")
        return "\n".join(lines)


def observe(sim, cams=pc.CAMS, H=512, stride=1, obs=None):
    if obs is not None:
        views = []
        for c in cams:
            vw = pc.from_obs(sim, obs, c)
            vw["stride"] = stride
            views.append(vw)
        return views
    views = []
    for c in cams:
        v = pc.capture(sim, c, H, H)
        v["stride"] = stride
        views.append(v)
    return views
