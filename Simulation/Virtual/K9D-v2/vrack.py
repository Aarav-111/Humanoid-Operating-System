"""K9D-V rack skills, from the cameras only: a wine rack holds bottles lying on a tilted top shelf, against a small lip
along the shelf's lower edge. A bottle is taken by its neck from the side (hand level, pointing up the slope), lifted,
tipped over by the shelf's slope and laid on the shelf, bottom first near the lip. A flat box is held from above,
tipped by the slope and set down flat on the shelf."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as Rot

from skills import SkillError, rdown


def _tilt_planes(Q, rng, iters=700, tol=0.005, tilt=(15.0, 55.0)):
    """Best plane through Q (RANSAC) whose normal leans tilt[0]..tilt[1] degrees from vertical: (normal up, centre, inliers)."""
    best = (0, None)
    if len(Q) < 30:
        return None
    for _ in range(iters):
        i = rng.choice(len(Q), 3, replace=False)
        nv = np.cross(Q[i[1]] - Q[i[0]], Q[i[2]] - Q[i[0]])
        L = np.linalg.norm(nv)
        if L < 1e-7:
            continue
        nv /= L
        if nv[2] < 0:
            nv = -nv
        ang = np.degrees(np.arccos(np.clip(nv[2], -1, 1)))
        if not tilt[0] < ang < tilt[1]:
            continue
        inl = np.abs((Q - Q[i[0]]) @ nv) < tol
        k = int(inl.sum())
        if k > best[0]:
            best = (k, inl)
    if best[1] is None:
        return None
    X = Q[best[1]]
    c = X.mean(0)
    _, _, vt = np.linalg.svd(X - c)
    nv = vt[2] if vt[2][2] > 0 else -vt[2]
    inl = np.abs((Q - c) @ nv) < tol + 0.002
    return nv, c, inl


class RackSkills:
    def rack_shelf(self, rack):
        """The rack's top shelf: a board tilted 15..55 degrees (its boards are parallel; the top one holds the bottle).
        Returns the board's upward normal n, its in-plane up-slope direction u, its level edge direction e, the middle
        of its lower edge, its half length along e, or None."""
        from vfixtures import group_of
        T = self.ent[rack].P
        S = np.vstack([self.scene.P, self.S])
        lo, hi = T.min(0) - 0.35, T.max(0) + 0.35
        W = S[np.all(S > lo, axis=1) & np.all(S < hi, axis=1) & (S[:, 2] > self.table_z + 0.012)]
        oth = [e.P for k, e in self.ent.items() if k != rack and len(e.P)]
        if oth and len(W):
            d, _ = cKDTree(np.vstack(oth)).query(W, k=1, distance_upper_bound=0.012)
            W = W[~np.isfinite(d)]
        if len(W) < 60:
            return None
        G = group_of(W, T, eps=0.02, box=0.35)
        rng = np.random.default_rng(7)
        planes, Q = [], G.copy()
        for _ in range(4):
            r = _tilt_planes(Q, rng)
            if r is None:
                break
            nv, c, inl = r
            if inl.sum() < 40:
                break
            if not planes or np.degrees(np.arccos(np.clip(nv @ planes[0][0], -1, 1))) < 12:
                planes.append((nv, c, Q[inl]))
            far = np.abs((Q - c) @ nv) > 0.012
            Q = Q[far]
        if not planes:
            return None
        n0 = planes[0][0]
        # the top board: highest along the shared normal, among boards wide enough to hold a bottle
        good = [p for p in planes if np.ptp(p[2] @ np.cross(n0, [0, 0, 1.0]) / max(np.linalg.norm(np.cross(n0, [0, 0, 1.0])), 1e-6)) > 0.08]
        nv, c, X = max(good or planes, key=lambda p: p[1] @ n0)
        import vscene
        lab = vscene._components(len(X), cKDTree(X).query_pairs(0.025, output_type="ndarray"))
        big = np.bincount(lab).argmax()
        if np.sum(lab == big) >= 0.5 * len(X):
            X = X[lab == big]                          # the board itself, not stray points on its plane
        import os
        if os.environ.get("K9D_SHELF_BLOB", "1") != "0" and len(X) > 60:
            # v2 (general): a tilted plane also cuts through any flat surface next to it (a cabinet's top, the table)
            # in a thin strip of points that fit it. The board is the wide solid part: in the plane's own 2-D grid,
            # wear away strips narrower than ~4 cm and keep the biggest piece left
            from scipy import ndimage
            hh = -nv[:2] / (np.linalg.norm(nv[:2]) + 1e-9)
            h3_ = np.array([hh[0], hh[1], 0.0])
            u_ = h3_ - (h3_ @ nv) * nv
            u_ /= np.linalg.norm(u_)
            e_ = np.cross(nv, u_)
            uv = np.c_[(X - X.mean(0)) @ u_, (X - X.mean(0)) @ e_]
            cell = 0.01
            lo2 = uv.min(0) - 0.03
            ij = ((uv - lo2) / cell).astype(int)
            occ = np.zeros(ij.max(0) + 4, bool)
            occ[ij[:, 0], ij[:, 1]] = True
            occ = ndimage.binary_closing(occ, iterations=1)
            core = ndimage.binary_erosion(occ, iterations=2)
            labc, kc = ndimage.label(core)
            if kc:
                bigc = np.argmax(ndimage.sum(core, labc, range(1, kc + 1))) + 1
                keep = ndimage.binary_dilation(labc == bigc, iterations=2) & occ
                sel = keep[ij[:, 0], ij[:, 1]]
                if sel.sum() >= 40 and sel.sum() < len(X):
                    self.log(f"  rack {rack}: board kept {int(sel.sum())} of {len(X)} plane points (thin strips of other "
                             f"surfaces dropped)")
                    X = X[sel]
        h = -nv[:2] / (np.linalg.norm(nv[:2]) + 1e-9)
        h3 = np.array([h[0], h[1], 0.0])
        u = h3 - (h3 @ nv) * nv
        u /= np.linalg.norm(u)
        e = np.cross(nv, u)
        a = (X - c) @ u
        ee = (X - c) @ e
        a_lo, a_hi = np.percentile(a, 2), np.percentile(a, 98)
        e_lo, e_hi = np.percentile(ee, 2), np.percentile(ee, 98)
        edge = c + a_lo * u + 0.5 * (e_lo + e_hi) * e
        tilt = float(np.degrees(np.arccos(np.clip(nv[2], -1, 1))))
        self.log(f"  rack {rack}: top shelf tilt {tilt:.0f} deg, lower edge ({edge[0]:.3f},{edge[1]:.3f},{edge[2]:.3f}) "
                 f"up-slope ({u[0]:.2f},{u[1]:.2f},{u[2]:.2f}) length {e_hi - e_lo:.2f} depth {a_hi - a_lo:.2f} m, {len(X)} points")
        return dict(n=nv, u=u, e=e, edge=edge, half=0.5 * (e_hi - e_lo), depth=a_hi - a_lo, tilt=tilt)

    def _rack_side(self, sh, along):
        """Offset along the shelf's edge for the bottle: off the middle (racks have a post there), toward the arm."""
        c = sh["edge"][:2]
        e = sh["e"][:2]
        d1 = np.linalg.norm(c + along * e - self.base_xy)
        d2 = np.linalg.norm(c - along * e - self.base_xy)
        return along if d1 < d2 else -along

    def rack_place(self, name, rack):
        sh = self.rack_shelf(rack)
        if sh is None:
            self.log(f"  rack {rack}: no tilted shelf seen; plain pick and place")
            self.pick(name)
            return self.place(rack, mode="on")
        P = self.ent[name].P
        top = float(P[:, 2].max())
        h = top - self.table_z
        w = float(np.max(np.ptp(P[:, :2], axis=0)))
        if h > 0.10 and h > 2.0 * w:
            return self._rack_bottle(name, sh)
        self.pick(name)
        return self._rack_flat(name, sh)

    # ---------------------------------------------------------------- a bottle, laid down
    def _rack_bottle(self, name, sh):
        from vskills import circle_fit
        arm = self.arm
        P = self.ent[name].P
        top = float(P[:, 2].max())
        bot = float(self.table_z)
        body = P[(P[:, 2] > bot + 0.015) & (P[:, 2] < bot + 0.065)]
        neck = P[(P[:, 2] > top - 0.05) & (P[:, 2] < top - 0.012)]
        rb = 0.021
        if len(body) >= 12:
            cb, rb = circle_fit(body[:, :2])
            if not 0.012 < rb < 0.05 or (len(neck) >= 5 and np.linalg.norm(cb - np.median(neck[:, :2], axis=0)) > 0.02):
                cb = np.median(neck[:, :2], axis=0) if len(neck) >= 5 else P[:, :2].mean(0)
                rb = float(np.clip(np.median(np.linalg.norm(body[:, :2] - cb, axis=1)) + 0.004, 0.015, 0.04))
        else:
            cb = np.median(neck[:, :2], axis=0) if len(neck) >= 5 else P[:, :2].mean(0)
        rb = float(np.clip(rb, 0.015, 0.04))
        zg = top - 0.032                               # the neck, a little below the top
        gz = zg - bot                                  # grip height above the bottle's bottom
        u, nv, e = sh["u"], sh["n"], sh["e"]
        hz = np.array([u[0], u[1], 0.0])
        hz /= np.linalg.norm(hz)
        ydn = np.array([0.0, 0.0, -1.0])
        Rs = np.stack([np.cross(ydn, hz), ydn, hz], axis=1)          # hand level, pointing up the slope, closing sideways
        k = np.cross([0.0, 0.0, 1.0], u)
        k /= np.linalg.norm(k)
        Rk = Rot.from_rotvec(k * np.arccos(np.clip(u[2], -1, 1))).as_matrix()   # turns upright into up-slope
        Rt = Rk @ Rs
        g = np.array([cb[0], cb[1], zg])
        # the hand comes in level from the downhill side: anything in its way there?
        O = self.others(exclude=(name,))
        rel = O - g
        along = rel @ hz
        side = rel @ Rs[:, 0]
        hit = (along > -0.24) & (along < -0.02) & (np.abs(side) < 0.11) & (np.abs(rel[:, 2]) < 0.045)
        self.log(f"  lay {name} on the rack: neck grip at ({g[0]:.3f},{g[1]:.3f},{g[2]:.3f}) body r {rb:.3f}, "
                 f"hand from ({-hz[0]:.2f},{-hz[1]:.2f}) side" + (f", {int(hit.sum())} points in its way" if hit.sum() else ""))
        pre = g - hz * 0.13
        arm.set_grip(False, 4)
        z_hi = max(zg + 0.07, top + 0.04)
        cur = arm.pos()
        if cur[2] < z_hi - 0.01:
            arm.goto([cur[0], cur[1], z_hi], tol=0.02, max_n=25, rtol=0.3)
        yaw0 = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        arm.goto([pre[0], pre[1], z_hi], R=rdown(yaw0), tol=0.03, max_n=45, rtol=0.3)
        arm.goto([pre[0], pre[1], z_hi], R=Rs, tol=0.02, max_n=60, rtol=0.1)
        arm.goto([pre[0], pre[1], zg], R=Rs, tol=0.01, max_n=40, rtol=0.06)
        arm.goto(g + hz * 0.003, R=Rs, tol=0.006, max_n=45, rtol=0.05, vmax=0.6)
        arm.set_grip(True, 10)
        if arm.opening() < 0.004:
            raise SkillError(f"could not grasp {name}'s neck")
        self.held = dict(name=name, local=np.zeros((1, 3)), side=True)
        cur = arm.pos()
        arm.goto(cur + np.array([0.0, 0.0, 0.17]), R=Rs, tol=0.02, max_n=40, rtol=0.1)
        arm.goto(arm.pos(), R=Rt, tol=0.02, max_n=60, rtol=0.06)
        e_off = self._rack_side(sh, min(0.05, max(0.0, sh["half"] - rb - 0.02)))
        bottom_t = sh["edge"] + 0.045 * u + (rb + 0.003) * nv + e_off * e
        grip_t = bottom_t + gz * u
        self.log(f"  lay {name}: bottom to ({bottom_t[0]:.3f},{bottom_t[1]:.3f},{bottom_t[2]:.3f}), grip ({grip_t[0]:.3f},{grip_t[1]:.3f},{grip_t[2]:.3f})")
        arm.goto(grip_t + 0.09 * nv + np.array([0, 0, 0.03]), R=Rt, tol=0.015, max_n=80, rtol=0.06)
        arm.goto(grip_t + 0.015 * nv, R=Rt, tol=0.008, max_n=50, rtol=0.05, vmax=0.5)
        arm.goto(grip_t, R=Rt, tol=0.006, max_n=20, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.held = None
        self.ent[name].moved = True
        arm.goto(arm.pos() + 0.08 * nv, R=Rt, tol=0.02, max_n=30)
        arm.hold(10)

    # ---------------------------------------------------------------- a flat thing, set down tilted
    def _rack_flat(self, name, sh):
        arm = self.arm
        u, nv, e = sh["u"], sh["n"], sh["e"]
        hz = np.array([u[0], u[1], 0.0])
        hz /= np.linalg.norm(hz)
        yaw = arm.best_yaw(float(np.arctan2(e[1], e[0])))           # fingers along the shelf's edge: clear of the board
        cur = arm.pos()
        z0 = max(cur[2], sh["edge"][2] + 0.16)
        arm.goto([cur[0], cur[1], z0], yaw=yaw, tol=0.02, max_n=35, rtol=0.08)
        hi = self.held_info()
        H = self.held_points()
        g = arm.pos()
        au = (H - g)[:, :2] @ hz[:2]
        half_u = 0.5 * float(au.max() - au.min())
        v0 = np.array([hi["off"][0], hi["off"][1], hi["bottom"]])
        k = np.cross([0.0, 0.0, 1.0], nv)
        k /= np.linalg.norm(k)
        Rk = Rot.from_rotvec(k * np.arccos(np.clip(nv[2], -1, 1))).as_matrix()
        Rt = Rk @ rdown(yaw)
        e_off = self._rack_side(sh, min(0.04, max(0.0, sh["half"] - 0.06)))
        target_b = sh["edge"] + (half_u + 0.015) * u + 0.004 * nv + e_off * e
        grip_t = target_b - Rk @ v0
        self.log(f"  set {name} on the rack shelf: bottom centre to ({target_b[0]:.3f},{target_b[1]:.3f},{target_b[2]:.3f}), half length {half_u:.3f}")
        above = grip_t + 0.10 * nv + np.array([0, 0, 0.03])
        arm.goto([above[0], above[1], max(above[2], z0)], yaw=yaw, tol=0.02, max_n=70, rtol=0.08)
        arm.goto(above, R=Rt, tol=0.015, max_n=50, rtol=0.06)
        arm.goto(grip_t + 0.012 * nv, R=Rt, tol=0.008, max_n=50, rtol=0.05, vmax=0.5)
        arm.goto(grip_t + 0.002 * nv, R=Rt, tol=0.006, max_n=20, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.held = None
        self.ent[name].moved = True
        arm.goto(arm.pos() + 0.08 * nv, R=Rt, tol=0.02, max_n=30)
        arm.hold(10)
