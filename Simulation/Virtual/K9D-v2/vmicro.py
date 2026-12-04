"""K9D-V microwave skills, from the cameras only. A microwave is a box open on one side, with a door hinged at one
front edge. A mug goes in body first: the hand holds the mug's handle from the side (level, pointing at the mug), so it
stays outside the box while the mug slides in over the floor. The door is then swung shut by pushing its outer face
along its arc with the closed fingers, near its top edge (the hand stays above the door)."""
import os
import numpy as np
from scipy.spatial import cKDTree

from skills import SkillError, rdown


def _side_R(approach, pitch=0.0):
    """Hand pointing along `approach` (horizontal), tipped down by `pitch`, fingers closing sideways (level)."""
    from scipy.spatial.transform import Rotation as Rot
    z = np.array([approach[0], approach[1], 0.0])
    z /= np.linalg.norm(z)
    y = np.array([0.0, 0.0, -1.0])
    R = np.stack([np.cross(y, z), y, z], axis=1)
    if pitch:
        for sgn in (1.0, -1.0):
            Rp = Rot.from_rotvec(R[:, 0] * sgn * pitch).as_matrix() @ R
            if Rp[2, 2] < 0:
                return Rp
    return R


class MicrowaveSkills:
    def micro_geom(self, mw, door=None, fresh=False):
        """The microwave's opening from the cameras: outward normal n (xy), the opening plane (offset along n), its
        side edges along t, the floor and ceiling heights, the door's hinge and free end."""
        from vfixtures import group_of
        T = self.ent[mw].P
        seeds = [T] + ([self.ent[door].P] if door and door in self.ent else [])
        src = self.S if fresh else np.vstack([self.scene.P, self.S])     # fresh: only what the last look saw
        G = group_of(src, np.vstack(seeds), eps=0.015, box=0.45)
        G = G[G[:, 2] > self.table_z + 0.01]
        # the roof: the highest densely seen flat layer (a few stray points above it, e.g. from the arm, do not count)
        hz, ez = np.histogram(G[:, 2], bins=np.arange(G[:, 2].min(), G[:, 2].max() + 0.006, 0.003))
        dense = np.where(hz >= max(20, 0.12 * hz.max()))[0]
        top = float(min(np.percentile(G[:, 2], 99.5), ez[dense.max() + 1] if len(dense) else 9.0))
        G = G[G[:, 2] < top + 0.006]
        # the door: an upright panel standing out of the box (when open). The box: the part with the wide flat top
        roof = G[G[:, 2] > top - 0.012]
        # the box's roof is wide; the open door's top edge is a thin strip at about the same height: wear it away
        from scipy import ndimage
        cell = 0.01
        lo_r = roof[:, :2].min(0) - 0.02
        ij = ((roof[:, :2] - lo_r) / cell).astype(int)
        occ = np.zeros(ij.max(0) + 3, bool)
        occ[ij[:, 0], ij[:, 1]] = True
        occ = ndimage.binary_closing(occ, iterations=1)
        core = ndimage.binary_erosion(occ, iterations=2)
        labr, kr = ndimage.label(core)
        if kr:
            big = np.argmax(ndimage.sum(core, labr, range(1, kr + 1))) + 1
            keep = ndimage.binary_dilation(labr == big, iterations=2) & occ
            roof = roof[keep[ij[:, 0], ij[:, 1]]]
        rtree = cKDTree(roof[:, :2])
        bc = roof[:, :2].mean(0)
        outside = rtree.query(G[:, :2], k=1)[0] > 0.025          # not under the box's roof (as far as it is seen)
        D = G[outside & (G[:, 2] > self.table_z + 0.03)]
        if len(D) > 30:                                           # the door: the biggest connected piece out there
            import vscene
            labd = vscene._components(len(D), cKDTree(D).query_pairs(0.02, output_type="ndarray"))
            D = D[labd == np.bincount(labd).argmax()]
        if len(D) < 30:
            raise SkillError("microwave: door not seen")
        door_top = float(np.percentile(D[:, 2], 97))
        # the door panel seen from above is a thin straight strip: the line through most of its points (RANSAC)
        rng = np.random.default_rng(3)
        xy = D[:, :2]
        best = (0, None)
        for _ in range(300):
            i, j = rng.choice(len(xy), 2, replace=False)
            v = xy[j] - xy[i]
            L = np.linalg.norm(v)
            if L < 0.05:
                continue
            v /= L
            nrm = np.array([-v[1], v[0]])
            k = int(np.sum(np.abs((xy - xy[i]) @ nrm) < 0.015))
            if k > best[0]:
                best = (k, (xy[i].copy(), v))
        if best[1] is not None:
            p0, v = best[1]
            inl = np.abs((xy - p0) @ np.array([-v[1], v[0]])) < 0.015
            D = D[inl]
        dc = D[:, :2].mean(0)
        Xd = D[:, :2] - dc
        w, V = np.linalg.eigh(Xd.T @ Xd)
        dd = V[:, 1]                                    # the door panel's horizontal direction
        s = Xd @ dd
        e1, e2 = dc + dd * s.min(), dc + dd * s.max()
        # the hinge is the panel end nearer the box
        def box_dist(p):
            return float(rtree.query(p, k=1)[0])
        hinge, free = (e1, e2) if box_dist(e1) < box_dist(e2) else (e2, e1)
        ndoor = free - hinge
        ndoor /= np.linalg.norm(ndoor)                  # the opening faces roughly where the open door points
        n = ndoor
        thb = self._box_yaw(G, D, top) if os.environ.get("K9D_MW_BOXAXES", "1") != "0" else None
        if thb is not None:
            # v2 (general, any box with a door): the door seen only in part gives its direction poorly (38 deg off,
            # seen). The box's own turn comes from its walls (the directions its flat upright faces look, door left
            # out); the door only tells which of the four sides is the front: the one nearest the door's direction
            axes = [np.array([np.cos(thb + k * np.pi / 2), np.sin(thb + k * np.pi / 2)]) for k in range(4)]
            nb = max(axes, key=lambda a: float(a @ ndoor))
            if np.degrees(np.arccos(np.clip(nb @ ndoor, -1, 1))) > 8:
                self.log(f"  microwave {mw}: front from the box's walls ({nb[0]:.2f},{nb[1]:.2f}); the door seen points ({ndoor[0]:.2f},{ndoor[1]:.2f})")
            ndoor = nb
            n = nb.copy()                               # (not the same object: the roof-edge fallback below is not needed)
        # the box's front face itself: the upright plane of the box (not the door) facing most nearly that way
        Bw = G[~outside & (G[:, 2] > self.table_z + 0.07) & (G[:, 2] < top - 0.03)]
        if len(Bw) > 40:
            rng2 = np.random.default_rng(5)
            bxy = Bw[:, :2]
            bestf = (0, None)
            # the front face runs through the hinge corner: lines through the hinge and one box point each
            near = np.linalg.norm(bxy - hinge, axis=1)
            cand = np.where((near > 0.06) & (near < 0.40))[0]
            for i in (rng2.choice(cand, min(400, len(cand)), replace=False) if len(cand) else []):
                v = bxy[i] - hinge
                v /= np.linalg.norm(v)
                nrm = np.array([v[1], -v[0]])
                if nrm @ ndoor < 0:
                    nrm = -nrm
                if nrm @ ndoor < np.cos(np.radians(8 if os.environ.get("K9D_MW_BOXAXES", "1") != "0" else 35)):
                    continue
                k = int(np.sum(np.abs((bxy - hinge) @ nrm) < 0.008))
                if k > bestf[0]:
                    bestf = (k, nrm)
            if bestf[1] is not None and bestf[0] >= 15:
                n = bestf[1]
                fpts = bxy[np.abs((bxy - hinge) @ n) < 0.008]
                plane_f = float(np.median((fpts - hinge) @ n)) if len(fpts) else None
        # no front face seen (a steep view from above): the roof's front edge gives the box's turn. Among directions
        # near the open door's, the one whose front slab of the roof holds the most points is square to that edge
        if n is ndoor and len(roof) > 40:
            base = float(np.arctan2(ndoor[1], ndoor[0]))
            bestr = (0, None)
            for dth in np.radians(np.arange(-40, 41, 1.0)):
                nr = np.array([np.cos(base + dth), np.sin(base + dth)])
                pr = roof[:, :2] @ nr
                k = int(np.sum(pr > np.percentile(pr, 99.5) - 0.01))
                if k > bestr[0]:
                    bestr = (k, nr)
            if bestr[1] is not None:
                n = bestr[1]
                self.log(f"  microwave {mw}: no front face seen; roof's front edge faces ({n[0]:.2f},{n[1]:.2f})")
        tvec = np.array([-n[1], n[0]])
        # the box's face along n: its extent along n, from the roof
        ext_n = (roof[:, :2] - hinge) @ n
        plane = float(np.percentile(ext_n, 98))         # front face of the box along n (relative to the hinge)
        if locals().get("plane_f") is not None and abs(locals()["plane_f"] - plane) < 0.03:
            plane = locals()["plane_f"]
        B = G[~outside]
        lat = (B[:, :2] - hinge) @ tvec
        dep = (B[:, :2] - hinge) @ n
        front = B[(dep > plane - 0.03) & (dep < plane + 0.01) & (B[:, 2] < top - 0.03) & (B[:, 2] > self.table_z + 0.075)]
        # the opening: the widest gap along t in the front face (its frame: wall at the hinge side, panel at the other)
        latf = np.sort((front[:, :2] - hinge) @ tvec) if len(front) else np.array([])
        lo_box, hi_box = float(np.percentile(lat, 1)), float(np.percentile(lat, 99))
        gap = (lo_box, hi_box)
        if len(latf) > 10:
            pts = np.concatenate([[lo_box], latf, [hi_box]])
            k = int(np.argmax(np.diff(pts)))
            if pts[k + 1] - pts[k] > 0.10:
                gap = (float(pts[k]), float(pts[k + 1]))
        inside = B[(dep < plane - 0.03) & (lat > gap[0] + 0.02) & (lat < gap[1] - 0.02) & (B[:, 2] < top - 0.04)]
        floor = float(np.percentile(inside[:, 2], 50)) if len(inside) > 20 else self.table_z + 0.045
        if len(inside) > 20 and os.environ.get("K9D_MW_FLOOR", "1") == "1":
            # v2: not the other things standing in front of or in the microwave (a mug's rim is a flat level too)
            oth = [e.P for k, e in self.ent.items() if k not in (mw, door) and len(e.P)]
            if oth:
                from scipy.spatial import cKDTree as _T
                dd, _ = _T(np.vstack(oth)).query(inside, k=1, distance_upper_bound=0.015)
                if np.sum(~np.isfinite(dd)) > 20:
                    inside = inside[~np.isfinite(dd)]
            # v2: the floor is the densest flat level in the lower half of the points seen inside (a turned microwave
            # lets its inner walls into this set, and their median put the floor 5 cm too high)
            # the lowest point of each 1 cm column (a wall then counts only at its foot); the floor is their median
            key = np.floor(inside[:, :2] / 0.01).astype(np.int64)
            _, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
            inv = inv.ravel()
            mins = np.full(cnt.shape, np.inf)
            np.minimum.at(mins, inv, inside[:, 2])
            mins = mins[cnt >= 3]
            if len(mins) >= 8:
                floor = float(np.median(mins))
        ceiling = top - 0.021
        # v2: a door that closes the opening is about as wide as the opening; a door seen only in part (its far end
        # hidden) measured much shorter, and the push then went close to the hinge, where it cannot swing the door
        gw = float(gap[1] - gap[0])
        dl = float(np.linalg.norm(free - hinge))
        if os.environ.get("K9D_MW_DOORLEN", "1") == "1" and dl < 0.75 * gw and dl > 1e-6:
            free = hinge + (free - hinge) / dl * gw
            self.log(f"  microwave {mw}: door seen {dl:.3f} m long, shorter than the opening ({gw:.3f} m): taking the opening's width")
        g = dict(n=n, t=tvec, hinge=hinge, free=free, plane=plane, gap=gap, floor=floor, ceiling=ceiling, top=top,
                 door_len=float(np.linalg.norm(free - hinge)), box_c=bc, door_top=door_top, roof_xy=roof[:, :2].copy(),
                 door_seen=dl)
        self.log(f"  microwave {mw}: opening faces ({n[0]:.2f},{n[1]:.2f}), hinge ({hinge[0]:.3f},{hinge[1]:.3f}), "
                 f"free end ({free[0]:.3f},{free[1]:.3f}), front {plane:.3f} m out, gap {gap[0]:.3f}..{gap[1]:.3f} along the face, "
                 f"floor {floor:.3f} ceiling {ceiling:.3f}, roof {top:.3f}, door top {door_top:.3f}")
        return g

    def mug_handle(self, name):
        from vskills import circle_fit
        P = self.ent[name].P
        top, bot = float(P[:, 2].max()), float(P[:, 2].min())
        rim = P[P[:, 2] > top - 0.012]
        cb, R = circle_fit(rim[:, :2])
        if not 0.02 < R < 0.08:
            raise SkillError(f"{name}: rim not round")
        r = np.linalg.norm(P[:, :2] - cb, axis=1)
        H = P[(r > R + 0.008) & (P[:, 2] > bot + 0.012) & (P[:, 2] < top - 0.004)]
        if len(H) < 8:
            raise SkillError(f"{name}: handle not seen")
        hdir = np.median(H[:, :2], axis=0) - cb
        hdir /= np.linalg.norm(hdir)
        along = (H[:, :2] - cb) @ hdir
        r_out = float(np.percentile(along, 97))
        Hb = H[along > r_out - 0.015]
        zlo, zhi = float(Hb[:, 2].min()), float(Hb[:, 2].max())
        return dict(c=cb, R=float(R), dir=hdir, r_out=r_out, zlo=zlo, zhi=zhi, top=top, bottom=bot)

    def mug_turn(self, name, want, to=None):
        """Turn a mug in place about its own upright axis so that its handle points along `want` (xy): pinch its
        rim from above (one finger inside the cup, one outside), lift it a little, carry the pinched rim point around
        the cup's middle while the hand turns with it, and set it down."""
        from skills import gripper_hits
        arm = self.arm
        h = self.mug_handle(name)
        c, R, hd = h["c"], h["R"], h["dir"]
        turn = float((np.arctan2(want[1], want[0]) - np.arctan2(hd[1], hd[0]) + np.pi) % (2 * np.pi) - np.pi)
        zg = h["top"] - 0.016                            # finger pads 1.6 cm down over the rim
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.006] if len(O) else O
        b = np.asarray(arm.sense.calib.base_pos[:2], float)
        q7_now = float(arm.qnow()[6])
        p_now = arm.pos()[:2]

        def q7_at(total_turn, at):
            da = np.arctan2(at[1] - b[1], at[0] - b[0]) - np.arctan2(p_now[1] - b[1], p_now[0] - b[0])
            return q7_now + da - total_turn

        def rot(v, a):
            ca, sa = np.cos(a), np.sin(a)
            return np.array([ca * v[0] - sa * v[1], sa * v[0] + ca * v[1]])

        # the hand's turn for the grasp by the handle that follows (from outside, toward the cup's middle)
        Rn = _side_R(-np.asarray(want, float), np.radians(float(os.environ.get("K9D_MUG_PITCH", "40"))))
        y_next = float(np.arctan2(Rn[1, 0], Rn[0, 0]))
        best = None
        for side in (1.0, -1.0, 0.0):                    # rim point a quarter turn from the handle (either way) or opposite
            u = rot(hd, np.pi / 2 * side) if side else -hd
            p = c + u * R
            for s0 in (float(np.arctan2(u[1], u[0])), float(np.arctan2(u[1], u[0])) + np.pi):
                for tr in (turn, turn - np.sign(turn) * 2 * np.pi):
                    y0 = (s0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi
                    c_to0 = c if to is None else np.asarray(to, float)
                    qs = [abs(q7_at(y0 + tr * f, c + (c_to0 - c) * f + rot(p - c, tr * f))) for f in (0.0, 0.5, 1.0)]
                    nh = gripper_hits(O, np.array([p[0], p[1], zg]), s0, opening=0.04) if len(O) else 0
                    if to is not None and len(O):              # v2: and where it sets the mug down
                        pe = c_to0 + rot(p - c, tr)
                        nh += gripper_hits(O, np.array([pe[0], pe[1], zg]), s0 + tr, opening=0.04)
                    yend = abs((s0 + tr - y_next + np.pi) % (2 * np.pi) - np.pi)
                    cost = 10.0 * (max(qs) > arm.Q7_LIM) + 5.0 * (nh > 0) + 0.3 * abs(tr) + 0.1 * max(qs) + 0.5 * yend
                    if best is None or cost < best[0]:
                        best = (cost, p, s0, tr, max(qs), nh)
        _, p, s0, tr, qmax, nh = best
        self.log(f"  turn {name}: handle ({hd[0]:.2f},{hd[1]:.2f}) to ({want[0]:.2f},{want[1]:.2f}): "
                 f"{np.degrees(tr):.0f} deg, holding the rim at ({p[0]:.3f},{p[1]:.3f}), wrist up to {qmax:.2f}")
        arm.set_grip(False, 3)
        cur = arm.pos()
        z_hi = max(h["top"] + 0.07, cur[2])
        arm.goto([cur[0], cur[1], z_hi], tol=0.02, max_n=20, rtol=0.4)
        arm.goto([p[0], p[1], z_hi], yaw=s0, tol=0.012, max_n=50, rtol=0.08)
        arm.set_opening(0.036)
        arm.goto([p[0], p[1], zg], yaw=s0, tol=0.005, max_n=35, rtol=0.05, vmax=0.5, open_to=0.036, xy_first=True)
        arm.set_grip(True, 8)
        self.log(f"    turn: rim pinched t={arm.t}")
        if arm.opening() < 0.002:
            arm.set_grip(False, 3)
            raise SkillError(f"could not pinch {name}'s rim to turn it")
        zl = zg + 0.015
        c_to = c if to is None else np.asarray(to, float)
        if to is not None and len(O):                  # carried over to `to`: high enough to pass over what is between
            seg = c_to - c
            L2 = float(seg @ seg) + 1e-9
            f = np.clip(((O[:, :2] - c) @ seg) / L2, 0.0, 1.0)
            dd = np.linalg.norm(O[:, :2] - (c + f[:, None] * seg), axis=1)
            on = O[dd < R + 0.05]
            if len(on):
                zl = max(zl, float(on[:, 2].max()) + 0.02 + (zg - h["bottom"]))
        # v2 (general): a long carry (to a spot found anywhere on the table, maybe over the box) gets steps in
        # proportion to its length, and the mug goes down only once the hand is above the spot (it was let down on
        # the way, onto the box's back edge, when the hand lagged behind)
        arm.goto([p[0], p[1], zl], yaw=s0, tol=0.008, max_n=20 + int(120 * max(0.0, zl - zg)), rtol=0.06, vmax=0.5)
        dist = float(np.linalg.norm(c_to - c))
        k = max(3, int(np.ceil(abs(tr) / np.radians(30))), int(np.ceil(dist / 0.06)))
        for i in range(1, k + 1):
            th = tr * i / k
            q = c + (c_to - c) * (i / k) + rot(p - c, th)
            arm.goto([q[0], q[1], zl], yaw=s0 + th, tol=0.008, max_n=8 if i < k else 12, rtol=0.08, vmax=0.6)
        q = c_to + rot(p - c, tr)
        if float(np.linalg.norm(arm.pos()[:2] - q)) > 0.012:
            arm.goto([q[0], q[1], zl], yaw=s0 + tr, tol=0.008, max_n=40, rtol=0.06, vmax=0.5)
        arm.goto([q[0], q[1], zg + 0.003], yaw=s0 + tr, tol=0.005, max_n=20 + int(60 * max(0.0, zl - zg - 0.03)),
                 rtol=0.06, vmax=0.4)
        arm.set_grip(False, 5)
        self.log(f"    turn: set down t={arm.t}")
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.07]), tol=0.02, max_n=15, rtol=0.3)
        # the cup is where it was, turned: read its points anew around its middle (its handle is elsewhere now)
        self.refresh()
        S = self.S
        E = [e.P for k2, e in self.ent.items() if k2 != name and len(e.P)]
        sel = ((np.linalg.norm(S[:, :2] - c_to, axis=1) < h["r_out"] + 0.02) & (S[:, 2] > self.table_z + 0.004)
               & (S[:, 2] < h["top"] + 0.012))
        P = S[sel]
        if E and len(P):
            P = P[~np.isfinite(cKDTree(np.vstack(E)).query(P, k=1, distance_upper_bound=0.008)[0])]
        if len(P) > 60:
            self.ent[name].P = P
        self.ent[name].moved = True

    def _mug_spot(self, mg, h, name):
        """A free spot on the table to set the mug down at, turned with its handle facing out of the opening, from
        which the hand can then take it by its handle. Spots in front of the opening come first (the shortest carry).
        v2 (general): every spot is checked with the arm's own kinematics (the grasp by the handle and the way to it
        within easy reach) and against what the cameras see (nothing in the hand's way, there and where the hand sets
        the mug down); when nothing in front of the opening will do (out of reach, or where the open door stands),
        anywhere else on the table the arm reaches well, the cheapest first: the shortest carries there and on to the
        opening, with the least lifting over what stands between (microwave_put carries it over). None: no such spot."""
        from skills import gripper_hits
        n, tv = mg["n"], mg["t"]
        lat_c = 0.5 * (mg["gap"][0] + mg["gap"][1])
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.01] if len(O) else O
        tree = cKDTree(O[:, :2]) if len(O) else None
        b = np.asarray(self.arm.sense.calib.base_pos[:2], float)
        general = os.environ.get("K9D_MUG_SPOT_ANY", "1") != "0"
        R_, c0 = h["R"], np.asarray(h["c"], float)
        zr = h["top"] - 0.016                              # the rim pinch's height
        zg = 0.5 * (h["zlo"] + h["zhi"])
        hang = zg - h["bottom"]
        z_in = mg["floor"] + 0.012 + hang

        def top_along(a, e, w):
            if not len(O):
                return self.table_z
            ab = e - a
            L2 = float(ab @ ab) + 1e-9
            f = np.clip((O[:, :2] - a) @ ab / L2, 0.0, 1.0)
            d = np.linalg.norm(O[:, :2] - (a + f[:, None] * ab), axis=1)
            sel = d < w
            return float(O[sel, 2].max()) if np.any(sel) else self.table_z

        cands = []
        for d in (0.22, 0.28, 0.34, 0.40):
            for off in (0.0, -0.08, 0.08, -0.16, 0.16, -0.24, 0.24):
                q = mg["hinge"] + tv * (lat_c + off) + n * (mg["plane"] + d)
                if np.linalg.norm(q - mg["hinge"]) < mg["door_len"] + h["r_out"] + 0.03:
                    continue                               # where the door swings
                cands.append((d + 0.6 * abs(off), q))
        if general:
            body_end = mg["hinge"] + tv * lat_c + n * (mg["plane"] + R_ + 0.04)
            hd, he = np.asarray(mg["hinge"], float), np.asarray(mg["free"], float)
            seg = he - hd
            L2 = float(seg @ seg) + 1e-9
            for x in np.arange(b[0] + 0.20, b[0] + 0.801, 0.04):
                for y in np.arange(b[1] - 0.60, b[1] + 0.601, 0.04):
                    q = np.array([x, y])
                    if not 0.30 < float(np.linalg.norm(q - b)) < 0.68:
                        continue
                    f = float(np.clip((q - hd) @ seg / L2, 0.0, 1.0))
                    if np.linalg.norm(q - (hd + f * seg)) < h["r_out"] + 0.04:
                        continue                           # by the open door as it stands
                    if tree is not None and tree.query(q, k=1)[0] < h["r_out"] + 0.025:
                        continue
                    lift1 = max(0.0, top_along(c0, q, R_ + 0.05) + 0.02 + (zr - h["bottom"]) - (zr + 0.015))
                    lift2 = max(0.0, top_along(q, body_end, R_ + 0.03) + hang + 0.03 - (z_in + 0.01))
                    cost = (float(np.linalg.norm(q - c0)) + float(np.linalg.norm(q - body_end))
                            + 3.0 * (lift1 + lift2))
                    cands.append((10.0 + cost, q))
        cands.sort(key=lambda c: c[0])
        pitch = np.radians(float(os.environ.get("K9D_MUG_PITCH", "40")))
        Rs = _side_R(-n, pitch)
        back = -Rs[:, 2]
        yaw0 = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        gin = h["r_out"] - 0.006
        z_hi = max(h["top"] + 0.06, zg + 0.08)

        def rot(v, a):
            ca, sa = np.cos(a), np.sin(a)
            return np.array([ca * v[0] - sa * v[1], sa * v[0] + ca * v[1]])

        checked = 0
        for cost, q in cands:
            r = float(np.linalg.norm(q - b))
            if not 0.30 < r < 0.68:
                continue
            if tree is not None and tree.query(q, k=1)[0] < h["r_out"] + 0.025:
                continue
            if general:
                if checked >= 80:
                    break
                checked += 1
                # the hand that sets the mug down there (pinching its rim from above) must have room too
                if len(O) and min(gripper_hits(O, np.array([*(q + u * R_), zr]), float(np.arctan2(u[1], u[0])), opening=0.04)
                                  for u in (rot(n, np.pi / 2), rot(n, -np.pi / 2), -n)) > 0:
                    continue
                g = np.array([*(q + n * gin), zg])
                pre = g + back * 0.12
                above = np.array([pre[0], pre[1], max(z_hi, pre[2])])
                if not (self.reach_ok(g, Rs) and self.reach_ok(pre, Rs) and self.reach_ok(above, rdown(yaw0))):
                    continue
                if not self.approach_clear(name, [(above, rdown(yaw0)), (pre, Rs), (g, Rs)], quiet=True, O=O):
                    continue
            where = "in front of the opening" if cost < 10.0 else "elsewhere on the table (nothing in front of the opening will do)"
            self.log(f"  {name}: will set it down turned at ({q[0]:.3f},{q[1]:.3f}), {where}")
            return q
        self.log(f"  {name}: no free spot from which its handle can be taken")
        return None

    def door_widen(self, mw, door, mg, want=np.radians(100.0)):
        """v2 (general): a door opened only part way stands across part of the box's front, where the hand that puts
        something in has to pass (seen: a door at 61 degrees stopped the mug 15 cm short of the opening). Push it
        further open first: closed fingers press its inner face (the side toward the opening) near its top edge and
        follow its arc outward, as closing it does the other way. Updates mg's free end. Returns True if it pushed."""
        arm = self.arm
        hinge, L = np.asarray(mg["hinge"], float), float(mg["door_len"])
        a0 = float(np.arctan2(*(np.asarray(mg["free"], float) - hinge)[::-1]))
        a_now = self._door_now(mg, mw, door, a0)
        if a_now is not None:
            a0 = a_now
            mg["free"] = hinge + L * np.array([np.cos(a0), np.sin(a0)])
            mg["door_fresh"] = True                            # its angle read in a fresh look (not a partial early view)
        across = mg["t"] if np.mean(mg["gap"]) >= 0 else -mg["t"]
        a1 = float(np.arctan2(across[1], across[0]))           # the door shut: across the opening
        open_ = (a0 - a1 + np.pi) % (2 * np.pi) - np.pi        # how far open now (signed, from shut)
        sgn = 1.0 if open_ >= 0 else -1.0
        # open far enough that the hand's way in can keep clear of it (see _mw_lateral): left as it is
        if abs(open_) >= np.radians(float(os.environ.get("K9D_DOOR_WIDEN_BELOW", "72"))):
            return False
        a_t = a1 + sgn * want
        da = (a_t - a0 + np.pi) % (2 * np.pi) - np.pi
        r = 0.62 * L
        zt = min(mg["top"], mg["door_top"]) - 0.03
        def at(a, off):
            d = np.array([np.cos(a), np.sin(a)])
            o = np.array([d[1], -d[0]]) * np.sign(da)          # the face the push comes from (here the inner one)
            return hinge + d * r + o * off
        self.log(f"  {door or mw}: the door stands {np.degrees(abs(open_)):.0f} deg open, partly across the front: "
                 f"pushing it open to {np.degrees(want):.0f} deg first")
        arm.set_grip(True, 5)
        yaw = float(a0 % np.pi)                                # the hand's long side along the door (room between door and box)
        p0 = at(a0, 0.035)
        cur = arm.pos()
        zs = max(zt + 0.06, mg["top"] + 0.05)
        arm.goto([cur[0], cur[1], max(cur[2], zs)], yaw=yaw, tol=0.02, max_n=25)
        arm.goto([p0[0], p0[1], zs], yaw=yaw, tol=0.012, max_n=60, rtol=0.08)
        arm.goto([p0[0], p0[1], zt], yaw=yaw, tol=0.008, max_n=30, rtol=0.06)
        stp = np.radians(8)
        steps = max(3, int(np.ceil(abs(da) / stp)))
        for k in range(1, steps + 1):
            a = a0 + da * k / steps
            q = at(a, 0.012)
            arm.goto([q[0], q[1], zt], yaw=float(a % np.pi), tol=0.008, max_n=10, rtol=0.1, vmax=0.6)
        q = at(a_t, 0.05)                                      # off the door, then up
        arm.goto([q[0], q[1], zt], yaw=float(a_t % np.pi), tol=0.012, max_n=12, rtol=0.1, vmax=0.6)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20)
        arm.set_grip(False, 4)
        a_end = self._door_now(mg, mw, door, a_t)
        a_end = a_t if a_end is None else a_end
        mg["free"] = hinge + L * np.array([np.cos(a_end), np.sin(a_end)])
        mg["door_fresh"] = True                                # where it is now is known (it was pushed there)
        self.log(f"  {door or mw}: the door now stands {np.degrees(abs((a_end - a1 + np.pi) % (2 * np.pi) - np.pi)):.0f} deg open")
        return True

    def microwave_put(self, name, mw, door=None):
        arm = self.arm
        mg = self.micro_geom(mw, door)
        if os.environ.get("K9D_DOOR_WIDEN", "1") != "0" and not getattr(self, "_micro_in", 0):
            self.door_widen(mw, door, mg)
        h = self.mug_handle(name)
        n, tv = mg["n"], mg["t"]
        self.log(f"  {name}: body ({h['c'][0]:.3f},{h['c'][1]:.3f}) r {h['R']:.3f}, handle toward ({h['dir'][0]:.2f},{h['dir'][1]:.2f}) "
                 f"out to {h['r_out']:.3f}, z {h['zlo']:.3f}..{h['zhi']:.3f}")
        if h["dir"] @ n < 0.6 and getattr(self, "_micro_in", 0):
            raise SkillError(f"{name}'s handle does not face out of the microwave (one thing is in already: not turning it)")
        if h["dir"] @ n < 0.6:
            self.log(f"  {name}: its handle faces ({h['dir'][0]:.2f},{h['dir'][1]:.2f}), not out of the opening: turning it first")
            self.mug_turn(name, n, to=self._mug_spot(mg, h, name))
            h = self.mug_handle(name)
            self.log(f"  {name}: body ({h['c'][0]:.3f},{h['c'][1]:.3f}) r {h['R']:.3f}, handle toward ({h['dir'][0]:.2f},{h['dir'][1]:.2f}) "
                     f"out to {h['r_out']:.3f}, z {h['zlo']:.3f}..{h['zhi']:.3f}")
            if h["dir"] @ n < 0.6:
                raise SkillError(f"{name}'s handle does not face out of the microwave (turning it did not work)")
        # v2: what stands in front of the box (the open door, other things), seen before the mug is taken: the hand's
        # way in is chosen clear of it (_mw_lateral). The mug itself is left out (it will be in the hand).
        self._mw_free = None
        S0 = self.S
        if len(S0) and len(self.ent[name].P):
            dm, _ = cKDTree(self.ent[name].P).query(S0, k=1, distance_upper_bound=0.02)
            self._mw_free = S0[~np.isfinite(dm)]
        # grasp the handle's outer bar from outside, hand level
        gin = h["r_out"] - 0.006
        g = np.array([*(h["c"] + h["dir"] * gin), 0.5 * (h["zlo"] + h["zhi"])])
        pitch = np.radians(float(os.environ.get("K9D_MUG_PITCH", "40")))     # the wrist rides high, over things behind
        Rs = _side_R(-h["dir"], pitch)
        back = -Rs[:, 2]                               # from the grip back toward the hand
        pre = g + back * 0.12
        yaw0_ = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        z_hi_ = max(h["top"] + 0.06, g[2] + 0.08)
        above_pre = np.array([pre[0], pre[1], max(z_hi_, pre[2])])
        if os.environ.get("K9D_DEBUG_IK"):
            for nm_, p_, R_ in (("above", above_pre, rdown(yaw0_)), ("pre", pre, Rs), ("grip", g, Rs)):
                print("   IK", nm_, np.round(p_, 3), [np.round(x, 3) for x in self.arm.ik(p_, R_)[:3]], "q4", round(float(self.arm.ik(p_, R_)[3][3]), 2))
        if (os.environ.get("K9D_MW_REACH", "1") != "0" and not getattr(self, "_mw_moved", False)
                and not (self.reach_ok(g, Rs) and self.reach_ok(pre, Rs) and self.reach_ok(above_pre, rdown(yaw0_))
                         and self.approach_clear(name, [(above_pre, rdown(yaw0_)), (pre, Rs), (g, Rs)]))):
            # v2 (general): the arm's own kinematics say it cannot take the handle from outside where the mug stands
            # (seen: the arm went straight to its elbow stop 18 cm short, then closed its fingers on air). Carry the
            # mug by its rim to a spot in front of the opening first (an easy reach), its handle facing out
            spot = self._mug_spot(mg, h, name)
            if spot is not None:
                self.log(f"  {name}: its handle cannot be reached from outside where it stands (arm's reach or something in "
                         f"the hand's way): moving it in front of the opening first")
                self._mw_moved = True
                self.mug_turn(name, n, to=spot)
                h = self.mug_handle(name)
                gin = h["r_out"] - 0.006
                g = np.array([*(h["c"] + h["dir"] * gin), 0.5 * (h["zlo"] + h["zhi"])])
                Rs = _side_R(-h["dir"], pitch)
                back = -Rs[:, 2]
                pre = g + back * 0.12
        arm.set_grip(False, 4)
        z_hi = max(h["top"] + 0.06, g[2] + 0.08)
        cur = arm.pos()
        z_tr = z_hi
        if os.environ.get("K9D_MW_CARRY_OVER", "1") != "0":
            # v2 (general): the empty hand's way across clears what stands on it (it ran into the box's back edge)
            z_tr = max(z_hi, self.obstacle_top(cur[:2], pre[:2], 0.07, (name,)) + 0.012 + 0.035)
        if cur[2] < z_tr - 0.01:
            arm.goto([cur[0], cur[1], z_tr], tol=0.02, max_n=25, rtol=0.3)
        yaw0 = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        arm.goto([pre[0], pre[1], max(z_tr, pre[2])], R=rdown(yaw0), tol=0.03, max_n=45, rtol=0.3)
        arm.goto([pre[0], pre[1], max(z_hi, pre[2])], R=Rs, tol=0.02, max_n=60, rtol=0.1)
        arm.set_opening(0.045)
        arm.goto(pre, R=Rs, tol=0.01, max_n=40, rtol=0.06, open_to=0.045)
        arm.goto(g - back * 0.002, R=Rs, tol=0.005, max_n=45, rtol=0.05, vmax=0.5, open_to=0.045)
        at_grip = float(np.linalg.norm(arm.pos() - g))
        arm.set_grip(True, 10)
        self.log(f"    put: handle grasped t={arm.t}")
        if arm.opening() < 0.003 or (os.environ.get("K9D_MW_REACH", "1") != "0" and at_grip > 0.03):
            # v2: the fingers must have closed AT the handle (they were still closing on air 18 cm short of it, seen)
            arm.set_grip(False, 4)
            raise SkillError(f"could not grasp {name}'s handle (hand stopped {100 * at_grip:.0f} cm from it)")
        self.held = dict(name=name, local=np.zeros((1, 3)), side=True)
        hang = g[2] - h["bottom"]                      # how far the mug's bottom hangs below the grip
        gp = arm.pos()
        lift = max(0.07, mg["floor"] + 0.02 - h["bottom"])
        arm.goto(gp + np.array([0, 0, lift]), R=Rs, tol=0.015, max_n=35, rtol=0.08, vmax=0.6)
        # where the mug's body goes: in the middle of the opening, well inside its front
        lat_c = 0.5 * (mg["gap"][0] + mg["gap"][1]) + 0.012
        # deep enough that the handle is inside the front too (the door must shut in front of it), short of the back
        depth_in = min(max(h["r_out"] + 0.018, h["R"] + 0.03), 0.165 - h["R"] - 0.012)
        z_in = mg["floor"] + 0.012 + hang
        Ri_ = _side_R(-n, pitch)

        def ins_ok(L):
            # v2 (general): the arm reaches the hand's poses for going in at L along the opening (its own kinematics)
            gt = mg["hinge"] + tv * L + n * (mg["plane"] - depth_in) + n * gin
            return (self.reach_ok(np.array([*gt, z_in + 0.006]), Ri_)
                    and self.reach_ok(np.array([*(gt + n * 0.13), z_in + 0.006]), Ri_))
        if os.environ.get("K9D_MW_CORRIDOR", "1") != "0" and getattr(self, "_mw_free", None) is not None:
            lat_c = self._mw_lateral(mg, h, lat_c, mg["floor"] + 0.012 + (g[2] - h["bottom"]), self._mw_free,
                                     ok=ins_ok if os.environ.get("K9D_MW_INS_REACH", "1") != "0" else None)
        body_t = mg["hinge"] + tv * lat_c + n * (mg["plane"] - depth_in)
        ne = n.copy()                                  # the way the hand goes in (straight in, unless out of reach)
        if os.environ.get("K9D_MW_ANGLE", "0") != "0":
            # v2 (general): straight in, the hand (pointing in, level) and the wrist behind it stand out in front of
            # the opening; with the box far out at the side the arm cannot reach there (seen: stuck 17 cm short, the
            # mug left lying on the box's roof, every layout of one task). Then in at a slant, the hand turned toward
            # the arm's base, as far as the opening's width allows (the arm's own kinematics decide)
            def poses_ok(nv):
                Rv = _side_R(-nv, pitch)
                gt = body_t + nv * gin
                return (self.reach_ok(np.array([*gt, z_in + 0.006]), Rv)
                        and self.reach_ok(np.array([*(gt + nv * 0.13), z_in + 0.006]), Rv)
                        and self.reach_ok(np.array([*(gt + nv * 0.20), z_in + 0.006]), Rv))
            if not poses_ok(n):
                for phi in (15.0, -15.0, 25.0, -25.0, 35.0, -35.0):
                    c_, s_ = np.cos(np.radians(phi)), np.sin(np.radians(phi))
                    nv = np.array([c_ * n[0] - s_ * n[1], s_ * n[0] + c_ * n[1]])
                    # the mug's body keeps inside the opening's sides on the slanted way in (13 cm of it)
                    lat_in = float((body_t - mg["hinge"]) @ tv)
                    lat_out = lat_in + float(nv @ tv) * (0.13 + gin)
                    if not (mg["gap"][0] + h["R"] + 0.015 <= lat_out <= mg["gap"][1] - h["R"] - 0.015):
                        continue
                    if poses_ok(nv):
                        ne = nv
                        self.log(f"  {name}: straight in is out of the arm's reach; in at a slant, {phi:.0f} deg")
                        break
        grip_t = body_t + ne * gin
        if z_in - hang + (h["top"] - h["bottom"]) > mg["ceiling"] - 0.004:
            raise SkillError(f"{name} is too tall for the microwave")
        Ri = _side_R(-ne, pitch)
        pre_in = grip_t + ne * 0.13
        self.log(f"  {name} into {mw}: body to ({body_t[0]:.3f},{body_t[1]:.3f}), grip ({grip_t[0]:.3f},{grip_t[1]:.3f},{z_in:.3f})")
        cur = arm.pos()
        z_car = max(cur[2], z_in + 0.01)
        if os.environ.get("K9D_MW_CARRY_OVER", "1") != "0":
            # v2 (general): the mug's way to the front of the opening must not pass through what stands between (the
            # box itself when the mug was taken behind or beside it, the open door): carried high enough that its
            # bottom (`hang` under the grip) clears all of it, then down a little further out than usual
            out_ = pre_in + ne * max(0.0, h["R"] + 0.015 - (0.13 - depth_in))
            # (checked up to 2 cm further out than where it comes down, so the box's own front does not count)
            top_ = self.obstacle_top(cur[:2] - ne * gin, out_[:2] - ne * gin + ne * 0.02, h["R"] + 0.03, (name,))
            z_need = top_ + hang + 0.03
            if z_need > z_car + 0.005:
                self.log(f"    put: carried over what stands on the way (up to z {top_:.3f}) at z {z_need:.3f}")
                arm.goto([cur[0], cur[1], z_need], R=Ri, tol=0.015, max_n=30, rtol=0.08, vmax=0.5)
                arm.goto([out_[0], out_[1], z_need], R=Ri, tol=0.015, max_n=70, rtol=0.06, vmax=0.5)
                for _ in range(3):
                    # v2 (general): all the way out in front of the box before going down. A long carry used up its
                    # 70 steps 22 cm short; the way down then went on toward the front diagonally and the mug, still
                    # over the box, caught on its roof's front edge and turned over in the hand (seen)
                    left_ = float(np.linalg.norm(arm.pos()[:2] - out_[:2]))
                    if left_ <= 0.03 or arm.max_steps - arm.t < 80:
                        break
                    self.log(f"    put: {100 * left_:.0f} cm still to go in front of {mw} before going down")
                    arm.goto([out_[0], out_[1], z_need], R=Ri, tol=0.015, max_n=40, rtol=0.06, vmax=0.6)
                arm.goto([out_[0], out_[1], z_in + 0.006], R=Ri, tol=0.012, max_n=40, rtol=0.05, vmax=0.5)
                cur = arm.pos()
                z_car = max(cur[2], z_in + 0.01)
        arm.goto([pre_in[0], pre_in[1], z_car], R=Ri, tol=0.015, max_n=70, rtol=0.06, vmax=0.6)
        arm.goto([pre_in[0], pre_in[1], z_in + 0.006], R=Ri, tol=0.008, max_n=30, rtol=0.05, vmax=0.5)
        arm.goto([grip_t[0], grip_t[1], z_in + 0.006], R=Ri, tol=0.007, max_n=60, rtol=0.05, vmax=0.4)
        arm.goto([grip_t[0], grip_t[1], z_in - 0.008], R=Ri, tol=0.005, max_n=15, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.log(f"    put: let go inside t={arm.t}")
        self.held = None
        self.ent[name].moved = True
        cur = arm.pos()
        arm.goto(cur + np.array([*ne, 0.0]) * 0.10, R=Ri, tol=0.015, max_n=25, rtol=0.1)
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.06]), R=Ri, tol=0.02, max_n=15, rtol=0.2)
        cur = arm.pos()                       # hand back to pointing down, here in the open, before anything else
        arm.goto(cur, R=rdown(float(np.arctan2(Ri[1, 0], Ri[0, 0]))), tol=0.02, max_n=30, rtol=0.15)

    def _mw_lateral(self, mg, h, lat0, z_in, S, ok=None):
        """v2: where along the opening (t) the mug goes in, so that the hand, about 21 cm across along t (its fingers
        close along the opening), passes clear of what stands in front of the box: an open door sticks out of the
        front next to the hinge and stopped the hand short of the opening. Kept inside the gap for the mug's body."""
        hinge, n, tv = mg["hinge"], mg["n"], mg["t"]
        half = float(os.environ.get("K9D_HAND_HALF", "0.105"))
        rel = S[:, :2] - hinge
        dep, lat = rel @ n, rel @ tv
        front = (dep > mg["plane"] + 0.005) & (dep < mg["plane"] + 0.30) & (S[:, 2] > z_in - 0.02) & (S[:, 2] < z_in + 0.20)
        Q = lat[front]
        if os.environ.get("K9D_MW_DOOR_MODEL", "1") != "0":
            # v2 (general): the open door as a board of its full length turning about its hinge; seen only in part its
            # angle is uncertain (19 degrees off, seen), so the hand's way keeps clear of every angle it may stand at
            t_d = tv if (mg["gap"][0] + mg["gap"][1]) > 0 else -tv
            ds = np.asarray(mg["free"], float) - hinge
            ds = ds / (np.linalg.norm(ds) + 1e-9)
            phi = float(np.arctan2(ds @ n, ds @ t_d))
            unc = np.radians(8.0 if mg.get("door_fresh") else
                             10.0 if mg.get("door_seen", 1.0) >= 0.75 * (mg["gap"][1] - mg["gap"][0]) else 25.0)
            L_d = float(mg["door_len"])
            add = []
            for ph in np.arange(max(0.0, phi - unc), min(np.pi, phi + unc) + 1e-9, np.radians(5.0)):
                dv = np.cos(ph) * t_d + np.sin(ph) * n
                for sd in np.arange(0.02, L_d + 1e-9, 0.01):
                    pt = hinge + dv * sd
                    add.append(((pt - hinge) @ n, (pt - hinge) @ tv))
            if add:
                A = np.array(add)
                inf = (A[:, 0] > mg["plane"] + 0.005) & (A[:, 0] < mg["plane"] + 0.30)
                Q = np.concatenate([Q, A[inf, 1]])
        if os.environ.get("K9D_DEBUG_LAT"):
            hz_, ed_ = np.histogram(Q, bins=np.arange(-0.2, 0.6, 0.02))
            print("   LAT front points by lat:", [(round(float(e), 2), int(c)) for e, c in zip(ed_, hz_) if c],
                  "dep range", np.round([dep[front].min(), dep[front].max()], 3) if front.any() else None, flush=True)
        # v2: the mug's body keeps 2.5 cm from the opening's sides (at 1.2 cm it caught the far side going in, swung
        # about the handle and stayed out: seen)
        mrg = float(os.environ.get("K9D_MW_SIDE_MARGIN", "0.025"))
        lo, hi = mg["gap"][0] + h["R"] + mrg, mg["gap"][1] - h["R"] - mrg
        if hi < lo:
            return lat0
        best = None
        reach = {}
        for L in np.arange(lo, hi + 1e-9, 0.005):
            k = int(np.sum(np.abs(Q - L) < half + 0.012))
            far = 0
            if ok is not None:
                Lr = round(float(L) / 0.01) * 0.01             # (the arm's reach checked every cm)
                if Lr not in reach:
                    reach[Lr] = bool(ok(Lr))
                far = 0 if reach[Lr] else 1
            cost = (far, k, abs(L - lat0))
            if best is None or cost < best[0]:
                best = (cost, float(L))
        k0 = int(np.sum(np.abs(Q - lat0) < half + 0.012))
        if ok is not None and best[0][0] == 0 and not ok(lat0):
            self.log(f"  way in: at {lat0:.3f} along the opening the arm would not reach well: in at {best[1]:.3f}")
            return best[1]
        if best[1] != lat0 and best[0][1] < k0:
            self.log(f"  way in: {k0} points stand where the hand would pass (the open door?): in at {best[1]:.3f} along the "
                     f"opening, not {lat0:.3f} ({best[0][1]} points)")
            return best[1]
        return lat0

    @staticmethod
    def _box_yaw(G, D, top):
        """v2: the turn of a box from its upright walls: the facing directions of small flat upright patches (door and
        roof left out), folded onto a quarter turn; the most common one (radians, 0..pi/2), or None."""
        from scipy.spatial import cKDTree as _T
        W = G[(G[:, 2] < top - 0.02)]
        if len(D):
            dd, _ = _T(D).query(W, k=1, distance_upper_bound=0.012)
            W = W[~np.isfinite(dd)]
        if len(W) < 200:
            return None
        tree = _T(W)
        rs = np.random.RandomState(0)
        idx = rs.choice(len(W), min(2500, len(W)), replace=False)
        angs = []
        for i in idx:
            nb = tree.query_ball_point(W[i], 0.015)
            if len(nb) < 8:
                continue
            Q = W[nb] - W[nb].mean(0)
            ev, V = np.linalg.eigh(Q.T @ Q)
            nrm = V[:, 0]
            if abs(nrm[2]) > 0.3 or ev[0] > 0.2 * ev[1]:      # not a flat upright patch
                continue
            angs.append(float(np.arctan2(nrm[1], nrm[0]) % (np.pi / 2)))
        if len(angs) < 100:
            return None
        a = np.array(angs) * 4.0                            # a quarter turn folded onto a full circle
        c, s_ = np.cos(a), np.sin(a)
        best = None
        for k in range(36):                                 # densest 20-degree window (on the folded circle)
            ctr = k * np.pi / 18
            m = np.cos(a - ctr) > np.cos(np.radians(20) * 4 / 2)
            if best is None or m.sum() > best[0]:
                best = (int(m.sum()), m)
        m = best[1]
        mean = np.arctan2(s_[m].mean(), c[m].mean())
        return float((mean / 4.0) % (np.pi / 2))

    def microwave_close(self, door, mw=None, retry=True):
        """Swing the door shut: closed fingers press its outer face near the top edge and follow its arc."""
        arm = self.arm
        mwn = mw or next((k for k, e in self.ent.items() if e.kind.lower() == "microwave"), None)
        if retry or getattr(self, "_mg_close", None) is None:
            self._mg_close = self.micro_geom(mwn if mwn else door, door)   # the box from every view so far (it does not move)
        mg = self._mg_close
        hinge, free, n = mg["hinge"], mg["free"], mg["n"]
        L = mg["door_len"]
        a0 = float(np.arctan2(*(free - hinge)[::-1]))
        # the door may have moved since it was seen (putting something in can nudge it): where it is now
        a_now = self._door_now(mg, mwn if mwn else door, door, a0)
        if a_now is not None:
            if abs((a_now - a0 + np.pi) % (2 * np.pi) - np.pi) > np.radians(4):
                self.log(f"  close {door}: the door has moved to {np.degrees(a_now):.0f} deg")
            a0 = a_now
        # closed: the door lies along the box's front, pointing from the hinge across the opening
        tv = mg["t"]
        side = 1.0 if (np.array([np.mean(mg["gap"]), 0.0]) @ np.array([1.0, 0.0])) >= 0 else -1.0
        across = tv if np.mean(mg["gap"]) >= 0 else -tv
        a1 = float(np.arctan2(across[1], across[0]))
        da = (a1 - a0 + np.pi) % (2 * np.pi) - np.pi
        r = 0.62 * L
        zt = min(mg["top"], mg["door_top"]) - 0.03            # fingers well onto the door panel, below its top edge
        def at(a, off):
            d = np.array([np.cos(a), np.sin(a)])
            o = np.array([d[1], -d[0]]) * np.sign(da)          # the door's outer face (the side the push comes from)
            return hinge + d * r + o * off
        self.log(f"  close {door}: door at {np.degrees(a0):.0f} deg, shut at {np.degrees(a1):.0f} deg; pushing at {r:.2f} m from the hinge")
        arm.set_grip(True, 5)
        yaw = arm.yaw()                       # keep the hand's turn as it is: the hand rides above the door's top
        p0 = at(a0, 0.035)
        cur = arm.pos()
        zs = max(zt + 0.06, mg["top"] + 0.05)
        arm.goto([cur[0], cur[1], max(cur[2], zs)], yaw=yaw, tol=0.02, max_n=25)
        arm.goto([p0[0], p0[1], zs], yaw=yaw, tol=0.012, max_n=60, rtol=0.08)
        arm.goto([p0[0], p0[1], zt], yaw=yaw, tol=0.008, max_n=30, rtol=0.06)
        # follow the arc past where the door should shut (the face estimate may be a little off): a shut door stops
        # the fingers, and then this stops
        stp = np.radians(8)
        steps = max(4, int(abs(da) / stp))
        extra = int(np.radians(40) / stp)
        stuck = 0
        for k in range(1, steps + extra + 1):
            a = a0 + da * min(1.0, k / steps) + np.sign(da) * stp * max(0, k - steps)
            q = at(a, 0.012)
            before = arm.pos()
            arm.goto([q[0], q[1], zt], yaw=yaw, tol=0.008, max_n=10, rtol=0.1, vmax=0.6)
            moved = float(np.linalg.norm((arm.pos() - before)[:2]))
            stuck = stuck + 1 if (k > steps and moved < 0.004) else 0
            if stuck >= 3:                     # the door is shut against the box: nothing more moves
                break
        # a last firm press straight at the box's front, near the door's free end: the latch needs it fully home
        dfin = np.array([np.cos(a1), np.sin(a1)])
        ofin = np.array([dfin[1], -dfin[0]]) * np.sign(da)
        for rr in (0.85 * L, 0.6 * L):
            q = hinge + dfin * rr + ofin * 0.03
            arm.goto([q[0], q[1], zt], yaw=yaw, tol=0.01, max_n=12, rtol=0.1, vmax=0.5)
            q2 = hinge + dfin * rr - ofin * 0.02
            arm.goto([q2[0], q2[1], zt], yaw=yaw, tol=0.006, max_n=10, rtol=0.1, vmax=0.4)
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.06]), yaw=arm.yaw(), tol=0.02, max_n=15)
        arm.hold(8)
        # check with a fresh look: a door still standing out of the box gets one more go
        if retry and arm.max_steps - arm.t > 110:
            a_end = self._door_now(mg, mwn if mwn else door, door, a0)
            if a_end is not None:
                left = abs((a_end - a1 + np.pi) % (2 * np.pi) - np.pi)
                if left > np.radians(8):
                    self.log(f"  close {door}: door still {np.degrees(left):.0f} deg open, once more")
                    return self.microwave_close(door, mw, retry=False)

    def _door_now(self, mg, mw, door, a_prev):
        """The door's angle about its hinge in a fresh look, or None when it is not seen standing out of the box.
        The box does not move, so its roof and the hinge come from all views; only the door is read anew."""
        from vfixtures import group_of
        try:
            self.refresh()
            seeds = [self.ent[mw].P] + ([self.ent[door].P] if door and door in self.ent else [])
            G = group_of(self.S, np.vstack(seeds), eps=0.015, box=0.45)
        except Exception:
            return None
        if len(G) < 30:
            return None
        hinge, L = mg["hinge"], mg["door_len"]
        G = G[(G[:, 2] > self.table_z + 0.03) & (G[:, 2] < mg["top"] + 0.006)]
        D = G[cKDTree(mg["roof_xy"]).query(G[:, :2], k=1)[0] > 0.025]
        rel = D[:, :2] - hinge
        r = np.linalg.norm(rel, axis=1)
        rel = rel[(r > 0.3 * L) & (r < 1.1 * L)]
        if len(rel) < 25:
            return None
        d = (np.arctan2(rel[:, 1], rel[:, 0]) - a_prev + np.pi) % (2 * np.pi) - np.pi
        d = d[np.abs(d) < np.radians(70)]
        if len(d) < 25:
            return None
        hist, edges = np.histogram(d, bins=np.radians(np.arange(-70, 71, 4)))
        k = int(np.argmax(hist))
        if hist[k] < 15:
            return None
        mid = (edges[k] + edges[k + 1]) / 2
        return float(a_prev + np.median(d[np.abs(d - mid) < np.radians(6)]))
