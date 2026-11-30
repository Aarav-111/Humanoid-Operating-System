"""K9D-V skills for fixtures, from perceived points only: drawers (open, close, put into), stove knob, burner.
The way a drawer opens is read from the handle: it sticks out of the cabinet face along the opening direction."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as Rot

from skills import SkillError, rdown
import vscene


def group_of(S, seed, eps=0.012, box=0.6):
    """Scene points connected to the seed points (the fixture the seed belongs to)."""
    lo, hi = seed.min(0) - box, seed.max(0) + box
    W = S[np.all(S > lo, axis=1) & np.all(S < hi, axis=1)]
    if not len(W):
        return seed
    pairs = cKDTree(W).query_pairs(eps, output_type="ndarray")
    comp = vscene._components(len(W), pairs)
    d, j = cKDTree(W).query(seed, k=1, distance_upper_bound=eps)
    ids = np.unique(comp[j[np.isfinite(d)]])
    return W[np.isin(comp, ids)] if len(ids) else seed


class FixtureSkills:
    # ---------------------------------------------------------------- drawers
    def drawer_geom(self, name):
        e = self.ent[name]
        c, n, face, vertical, bar = self._drawer_geom(name)
        if getattr(e, "face", None) is not None:          # face and direction as first seen (before any pulling)
            n, face = e.normal, e.face
            proj = e.P[:, :2] @ n
            bar = e.P[proj > proj.max() - 0.012]
            c = bar.mean(0)
        return c, n, face, vertical, bar

    def _drawer_geom(self, name):
        """(handle centre, outward unit normal (xy), cabinet face position along n, handle bar is vertical, bar points).
        The cabinet's lid (its highest big flat layer) gives the cabinet's axes and front face; the handle sticks out
        of the face along the opening direction (by more than 12 cm when the drawer is open)."""
        D = self.ent[name].P
        G = group_of(self.S, D)
        z = G[:, 2]
        bins = np.arange(z.min(), z.max() + 0.012, 0.006)
        h, e = np.histogram(z, bins=bins)
        big = np.where(h > 0.3 * h.max())[0]
        topz = (e[big[-1]] + e[big[-1] + 1]) / 2 if len(big) else z.max()
        lid = G[np.abs(z - topz) < 0.008]
        if len(lid) < 30:
            lid = G
        import cv2
        (_, _), (_, _), ang = cv2.minAreaRect((lid[:, :2] * 1000).astype(np.float32))   # the lid's rectangle
        th = np.radians(ang)
        ev = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        best = None
        for col in (0, 1):
            for sg in (1.0, -1.0):
                a = ev[:, col] * sg
                out = np.max(D[:, :2] @ a) - np.percentile(lid[:, :2] @ a, 99)
                if best is None or out > best[0]:
                    best = (out, a)
        n = best[1] / np.linalg.norm(best[1])
        projD = D[:, :2] @ n
        bar0 = D[projD > projD.max() - 0.012]
        if len(bar0) > 10:
            Q = bar0[:, :2] - bar0[:, :2].mean(0)
            w, v = np.linalg.eigh(Q.T @ Q)
            if w[1] > 6.0 * max(w[0], 1e-9) and np.ptp(bar0[:, 2]) < np.sqrt(w[1]) * 2:
                nb = np.array([-v[1, 1], v[0, 1]])
                nb = nb if nb @ n > 0 else -nb
                if nb @ n > np.cos(np.radians(35)):
                    n = nb
        face = float(np.percentile(lid[:, :2] @ n, 99))
        proj = D[:, :2] @ n
        bar = D[proj > proj.max() - 0.012]
        if len(bar) > 6:                       # several handles in the outer layer: the one nearest the entity's middle
            pairs = cKDTree(bar).query_pairs(0.012, output_type="ndarray")
            comp = vscene._components(len(bar), pairs)
            ids, cnt = np.unique(comp, return_counts=True)
            ids = ids[cnt >= max(4, 0.15 * cnt.max())]
            if len(ids) > 1:
                zc = D[:, 2].mean()
                k = min(ids, key=lambda i: abs(bar[comp == i, 2].mean() - zc))
                bar = bar[comp == k]
        t = np.array([-n[1], n[0]])
        vertical = np.ptp(bar[:, 2]) > np.ptp(bar[:, :2] @ t)
        return bar.mean(0), n, face, vertical, bar

    def _side_R(self, dopen, vertical=False):
        dopen = np.array([dopen[0], dopen[1], 0.0])
        zx = -dopen
        xx = np.array([0.0, 0.0, 1.0]) if not vertical else np.array([-dopen[1], dopen[0], 0.0])
        R = np.stack([xx, np.cross(zx, xx), zx], axis=1)
        return self._twin(R, 1)[0] if not vertical else R

    def _twin(self, R, axis_keep):
        arm = self.arm
        T = R @ np.diag([-1.0, -1.0, 1.0])

        def parent_yaw(Q):
            v = Q[:, axis_keep]
            return np.arctan2(v[1], v[0]) if axis_keep == 0 else np.arctan2(v[0], -v[1])
        cy = arm.yaw()

        def dist(a):
            return abs((a - cy + np.pi) % (2 * np.pi) - np.pi)
        yR, yT = parent_yaw(R), parent_yaw(T)
        return (R, yR) if dist(yR) <= dist(yT) else (T, yT)

    def _side_approach(self, c, dopen, R, back=0.07):
        arm = self.arm
        d3 = np.array([dopen[0], dopen[1], 0.0])
        start = c + d3 * back
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start[:2], 0.06, exclude=())
        zs = max(c[2] + 0.06, min(top + 0.05, c[2] + 0.12))
        v = R[:, 1]
        yaw0 = np.arctan2(v[0], -v[1])
        if cur[2] < zs - 0.01 and not self._line_clear(cur[:2], cur[2] + 0.02, start[:2], zs, 0.03, 0.06, ()):
            arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
        if abs((yaw0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > 1.0:
            arm.goto([start[0], start[1], zs], R=rdown(yaw0), tol=0.05, max_n=25, rtol=0.35)
        arm.goto([start[0], start[1], zs], R=R, tol=0.03, max_n=50, rtol=0.28)
        arm.goto(start, R=R, tol=0.012, max_n=25, rtol=0.08)

    def _side_leave(self, dopen, R):
        arm = self.arm
        d3 = np.array([dopen[0], dopen[1], 0.0])
        cur = arm.pos()
        arm.goto(cur + d3 * 0.03 + np.array([0, 0, 0.03]), R=R, tol=0.015, max_n=8)
        cur = arm.pos()
        yaw = np.arctan2(-dopen[1], -dopen[0]) + np.pi / 2
        arm.goto(cur + np.array([-0.05, 0.0, 0.05]), R=rdown(arm.best_yaw(yaw)), tol=0.04, rtol=0.4, max_n=12)

    def open(self, name):
        if self.held:
            raise SkillError("hands are full")
        e = self.ent[name]
        if "microwave" in e.kind:
            raise SkillError("microwave doors are not supported")
        if getattr(e, "opened", 0) > 0.12:
            return
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(name)
        e.face, e.normal = face, n                 # the cabinet face does not move: keep it from this first look
        already = float(c[:2] @ n - face)          # how far the handle stands out of the cabinet face
        self.log(f"  drawer {name}: handle ({c[0]:.3f},{c[1]:.3f},{c[2]:.3f}) n=({n[0]:.2f},{n[1]:.2f}) out {already:.3f} bar n={len(bar)} ext {np.ptp(bar, axis=0).round(3)}")
        if already > 0.12:
            e.opened = already
            return
        d3 = np.array([n[0], n[1], 0.0])
        bar0, c0 = bar.copy(), c.copy()
        moved = 0.0
        # come at the handle from straight in front, or slanted if something stands in the way of the hand
        S = self.others(exclude=(name,))
        cab = group_of(self.S, self.ent[name].P, box=0.4)
        if len(S) and len(cab):
            S = S[~np.isfinite(cKDTree(cab).query(S, k=1, distance_upper_bound=0.01)[0])]
        best = None
        for th in (0.0, 0.5, -0.5, 0.8, -0.8):
            nt = np.array([np.cos(th) * n[0] - np.sin(th) * n[1], np.sin(th) * n[0] + np.cos(th) * n[1]])
            k = 0
            if len(S):
                q = S[:, :2] - c[:2]
                along = q @ nt
                across = np.abs(q @ np.array([-nt[1], nt[0]]))
                # only things standing up to near the handle's height block the hand (a plate on the table does not)
                k = int(np.sum((along > 0.01) & (along < 0.32) & (across < 0.06) & (S[:, 2] > c[2] - 0.07) & (S[:, 2] < c[2] + 0.12)
                               & (S[:, 2] > self.table_z + 0.03)))    # a plate lying flat in front is under the hand
                k = k if k >= 15 else 0
            if best is None or (k, abs(th)) < best[0]:
                best = ((k, abs(th)), th, nt)
        (_, _), th_app, n_app = best
        if th_app:
            self.log(f"    open: something stands in front of {name}: coming in at {np.degrees(th_app):.0f} deg")
        R = self._side_R(n_app, vertical)
        for attempt in range(3):
            if attempt == 1 and moved < 0.02 and th_app:
                # coming in slanted did not catch the handle: straight in this time
                self.log(f"    open: the slanted way did not move {name}; straight in now")
                th_app, n_app = 0.0, n.copy()
                R = self._side_R(n_app, vertical)
            c = c0 + d3 * moved
            arm.set_grip(False, 3)
            self.log(f"    open: approach from t={arm.t}")
            self._side_approach(c, n_app, R, back=0.055)
            self.log(f"    open: at handle t={arm.t}")
            arm.goto(c + np.array([n_app[0], n_app[1], 0.0]) * 0.004, R=R, tol=0.007, max_n=30, vmax=0.7, settle=1)
            arm.set_grip(True, 8)
            cur = arm.pos()
            arm.goto(cur + d3 * max(0.03, 0.175 - moved), R=R, tol=0.012, max_n=40, vmax=0.8)
            arm.set_grip(False, 5)
            self.log(f"    open: pulled t={arm.t}")
            self._side_leave(n, R)
            self.refresh()
            moved = self.handle_shift(bar0, n)          # where the handle really is now (cameras)
            self.log(f"  open {name}: handle now {moved:.3f} out (attempt {attempt + 1})")
            if moved > 0.13:
                break
        e.P = e.P + d3 * moved
        e.opened = moved
        e.normal = n
        if moved < 0.10:
            raise SkillError(f"could not open {name} (moved {moved:.3f})")

    def handle_shift(self, bar0, n):
        """How far a drawer handle has slid out along n since bar0 was seen (best fit of its points in the new view)."""
        d3 = np.array([n[0], n[1], 0.0])
        S = self.S
        lo, hi = bar0.min(0) - 0.03, bar0.max(0) + 0.03 + np.abs(d3) * 0.25
        W = S[np.all(S > np.minimum(lo, lo + d3 * 0.25), axis=1) & np.all(S < np.maximum(hi, hi + d3 * 0.25), axis=1)]
        if len(W) < 5:
            return 0.0
        tree = cKDTree(W)
        best = (0, 0.0)
        for sft in np.arange(0.0, 0.23, 0.005):
            d, _ = tree.query(bar0 + d3 * sft, k=1, distance_upper_bound=0.006)
            k = int(np.isfinite(d).sum())
            if k > best[0]:
                best = (k, float(sft))
        return best[1]

    def _pitched_R(self, dopen, theta):
        din = -np.array([dopen[0], dopen[1], 0.0])
        din /= np.linalg.norm(din) + 1e-9
        zc = np.array([din[0] * np.sin(theta), din[1] * np.sin(theta), -np.cos(theta)])
        xc = np.array([-din[1], din[0], 0.0])
        R = np.stack([xc, np.cross(zc, xc), zc], axis=1)
        if np.linalg.det(R) < 0:
            xc = -xc
            R = np.stack([xc, np.cross(zc, xc), zc], axis=1)
        return R

    def close(self, name):
        if self.held:
            raise SkillError("hands are full")
        e = self.ent[name]
        if "microwave" in e.kind:
            return self.close_door(name)
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(name)
        out = float(c[:2] @ n - face) - 0.03         # the handle itself stands ~3 cm out of a closed drawer
        if getattr(e, "opened", None) is not None:
            out = max(out, e.opened)
        self.log(f"  close {name}: handle stands out {out:.3f}")
        if out < 0.025:
            return
        d3 = np.array([n[0], n[1], 0.0])
        # closed fingers in front of the handle, tilted 30 deg so the hand leans away from the drawers above it,
        # then push the drawer home along the face normal
        yaw = arm.best_yaw(float(np.arctan2(n[1], n[0])) + np.pi / 2)
        R = self._pitched_R(n, np.radians(30))
        T = R @ np.diag([-1.0, -1.0, 1.0])
        if abs((np.arctan2(T[1, 0], T[0, 0]) - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) < abs((np.arctan2(R[1, 0], R[0, 0]) - arm.yaw() + np.pi) % (2 * np.pi) - np.pi):
            R = T
        arm.set_grip(True, 4)
        zp = c[2] + 0.004
        start = c + d3 * 0.05
        self.transit(start[:2], zp + 0.06, yaw, exclude=(name,))
        arm.goto([start[0], start[1], zp + 0.06], R=R, tol=0.01, max_n=40, rtol=0.08)
        arm.goto([start[0], start[1], zp], R=R, tol=0.006, max_n=40, vmax=0.6, rtol=0.08)
        p0 = arm.pos()
        tgt = c - d3 * (out + 0.01)
        tgt[2] = zp
        for _ in range(3):
            arm.goto(tgt, R=R, tol=0.006, max_n=50, vmax=0.5, rtol=0.1)
            arm.hold(2)
            if float((p0 - arm.pos())[:2] @ n) > out + 0.01:
                break
        pushed = float((p0 - arm.pos())[:2] @ n) - 0.05 + 0.012
        self.log(f"  close {name}: start {np.round(p0, 3)} target {np.round(tgt, 3)} reached {np.round(arm.pos(), 3)} pushed {pushed:.3f}")
        cur = arm.pos()
        arm.goto(cur + d3 * 0.04 + np.array([0, 0, 0.05]), R=R, tol=0.012, max_n=20)
        cur = arm.pos()
        arm.goto(cur, yaw=yaw, tol=0.03, rtol=0.1, max_n=20)
        arm.set_grip(False, 3)
        e.P = e.P - d3 * min(pushed, out)
        e.opened = max(0.0, out - pushed)
        self.refresh()

    def drawer_inside(self, name):
        """Centre, half extents and floor height of the open part of a drawer (in front of the cabinet face)."""
        c, n, face, vertical, bar = self.drawer_geom(name)
        t = np.array([-n[1], n[0]])
        S = self.S
        rel = S[:, :2] - c[:2]
        along = S[:, :2] @ n
        lat = rel @ t
        box = (along > face + 0.005) & (along < c[:2] @ n - 0.02) & (np.abs(lat) < 0.14) & (S[:, 2] < c[2] + 0.08) & (S[:, 2] > c[2] - 0.15)
        Q = S[box]
        if len(Q) > 20:
            floor = float(np.percentile(Q[:, 2], 10))
            lw = np.percentile(Q[:, :2] @ t, [5, 95])
        else:
            floor, lw = c[2] - 0.05, np.array([c[:2] @ t - 0.08, c[:2] @ t + 0.08])
        inner = float(c[:2] @ n) - 0.045                 # inside of the drawer front (behind the handle)
        mid_along = (face + inner) / 2
        ctr = n * mid_along + t * float(c[:2] @ t)        # drawers are centred on their handle
        half_along = 0.008
        half_lat = 0.02
        half = np.abs(n) * half_along + np.abs(t) * half_lat
        self.log(f"  drawer inside: face {face:.3f} handle {float(c[:2] @ n):.3f} centre ({ctr[0]:.3f},{ctr[1]:.3f}) floor {floor:.3f} n=({n[0]:.2f},{n[1]:.2f})")
        return ctr, half, floor, Q

    def sweep_blocked(self, dname, oname):
        """Does object oname lie under where drawer dname will slide out?"""
        if dname not in self.ent or oname not in self.ent or "drawer" not in self.ent[dname].kind:
            return False
        c, n, face, vertical, bar = self.drawer_geom(dname)
        if float(c[:2] @ n - face) > 0.12:                 # already open: it will not move
            return False
        P = self.ent[oname].P
        t = np.array([-n[1], n[0]])
        along = P[:, :2] @ n
        lat = (P[:, :2] - c[:2]) @ t
        # how wide the drawer is: the cabinet's front at the handle's height, as far out to either side as it is seen
        band = 0.16
        cab = group_of(self.S, self.ent[dname].P, box=0.4)
        if len(cab):
            q = cab[np.abs(cab[:, 2] - c[2]) < 0.04]
            q = q[np.abs(q[:, :2] @ n - face) < 0.05]
            if len(q) > 30:
                lq = (q[:, :2] - c[:2]) @ t
                band = min(0.16, max(abs(float(np.percentile(lq, 2))), abs(float(np.percentile(lq, 98)))) + 0.025)
        under = (along > face - 0.01) & (along < face + 0.23) & (np.abs(lat) < band) & (P[:, 2] < c[2] - 0.02)
        return bool(under.mean() > 0.05)

    def set_aside(self, oname, dname):
        """Slide an object sideways along the table, out from under a drawer's path (closed fingers push it)."""
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(dname)
        t = np.array([-n[1], n[0]])
        e = self.ent[oname]
        P = e.P
        ctr = P[:, :2].mean(0)
        r = float(np.percentile(np.linalg.norm(P[:, :2] - ctr, axis=1), 95))
        lat0 = float((ctr - c[:2]) @ t)
        best = None
        for side in (1.0, -1.0):
            d = t * side
            dist = 0.16 + r + 0.02 - side * lat0
            end = ctr + d * dist
            reach = np.linalg.norm(end - self.base_xy)
            O = self.others(exclude=(oname, dname))
            O = O[O[:, 2] > self.table_z + 0.006]
            seg = np.linspace(0.0, 1.0, 12)[:, None] * (end - ctr) + ctr
            blocked = len(O) and np.min(np.linalg.norm(O[:, None, :2] - seg[None], axis=2)) < r + 0.01
            key = (bool(blocked), reach > 0.8, dist)
            if best is None or key < best[0]:
                best = (key, d, dist)
        _, d, dist = best
        self.log(f"  {oname} lies under {dname}'s path: sliding it {dist:.2f} m aside")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = self.table_z + 0.022
        start = ctr - d * (r + 0.03)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(oname,))
        zs = max(top + 0.05, z + 0.04)
        zs2 = max(zs, min(cur[2], zs + 0.1))
        z_over = max(z + 0.02, float(P[:, 2].max()) + 0.03)     # just above the object's top, beside it
        if self._line_clear(cur[:2], cur[2], start, z_over, 0.03, 0.05, (oname,)):
            arm.goto([start[0], start[1], z_over], yaw=yaw, tol=0.015, max_n=50, rtol=0.2)     # straight there
        else:
            arm.goto([start[0], start[1], zs2], yaw=yaw, tol=0.03, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.008, max_n=30, vmax=0.8)
        self.log(f"    slide: at start t={arm.t}")
        p0 = arm.pos()
        endp = start + d * (dist + 0.005)
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.008, max_n=50, vmax=0.7)
        moved = float((arm.pos() - p0)[:2] @ d)
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.02, cur[1] - d[1] * 0.02, cur[2] + 0.05], yaw=yaw, tol=0.02, max_n=12)
        arm.set_grip(False, 3)
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(oname,))
        self.log(f"    slide: done t={arm.t}")

    # ---------------------------------------------------------------- stove knob
    TURN_ON_DYAW = 1.0           # the knob turns on counter-clockwise seen from above (hand yaw +, radians)

    def turn(self, name, on=True):
        if self.held:
            raise SkillError("hands are full")
        arm = self.arm
        K = self.ent[name].P
        top = K[K[:, 2] > K[:, 2].max() - 0.02]
        c = top[:, :2].mean(0)
        best = None
        for ang in np.linspace(0, np.pi, 18, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            w = np.ptp((top[:, :2] - c) @ u)
            if best is None or w < best[0]:
                best = (w, ang)
        zg = K[:, 2].max() - 0.01
        yaw0 = arm.best_yaw(best[1])
        arm.set_grip(False, 3)
        self.transit(c, zg + 0.06, yaw0, exclude=(name,))
        arm.goto([c[0], c[1], zg], yaw=yaw0, tol=0.004, max_n=40, vmax=0.5, settle=2)
        arm.set_grip(True, 8)
        dy = self.TURN_ON_DYAW if on else -self.TURN_ON_DYAW
        yaw1 = arm.yaw() + dy
        arm.goto([c[0], c[1], zg], yaw=yaw1, tol=0.006, max_n=30, rtol=0.03)
        arm.set_grip(False, 6)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=arm.yaw(), tol=0.015, max_n=20)

    def turn_on(self, name):
        return self.turn(name, True)

    def turn_off(self, name):
        return self.turn(name, False)

    def close_door(self, name):
        raise SkillError("microwave doors are not supported yet")
