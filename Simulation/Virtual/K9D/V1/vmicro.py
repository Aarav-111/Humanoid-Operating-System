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
                if nrm @ ndoor < np.cos(np.radians(35)):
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
        ceiling = top - 0.021
        g = dict(n=n, t=tvec, hinge=hinge, free=free, plane=plane, gap=gap, floor=floor, ceiling=ceiling, top=top,
                 door_len=float(np.linalg.norm(free - hinge)), box_c=bc, door_top=door_top, roof_xy=roof[:, :2].copy())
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
        b = np.asarray(arm.E.robots[0].base_pos[:2], float)
        q7_now = float(arm.d.qpos[arm.E.robots[0]._ref_joint_pos_indexes[6]])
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
        arm.goto([p[0], p[1], zl], yaw=s0, tol=0.008, max_n=20, rtol=0.06, vmax=0.5)
        k = max(3, int(np.ceil(abs(tr) / np.radians(30))))
        for i in range(1, k + 1):
            th = tr * i / k
            q = c + (c_to - c) * (i / k) + rot(p - c, th)
            arm.goto([q[0], q[1], zl], yaw=s0 + th, tol=0.008, max_n=8 if i < k else 12, rtol=0.08, vmax=0.6)
        q = c_to + rot(p - c, tr)
        arm.goto([q[0], q[1], zg + 0.003], yaw=s0 + tr, tol=0.005, max_n=20, rtol=0.06, vmax=0.4)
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
        """A free spot on the table in front of the microwave's opening, within easy reach, to set a mug down at after
        turning it (so the grasp by its handle and the way in are short). None: no such spot, turn it where it is."""
        n, tv = mg["n"], mg["t"]
        lat_c = 0.5 * (mg["gap"][0] + mg["gap"][1])
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.01] if len(O) else O
        tree = cKDTree(O[:, :2]) if len(O) else None
        b = np.asarray(self.arm.E.robots[0].base_pos[:2], float)
        cands = []
        for d in (0.22, 0.28, 0.34, 0.40):
            for off in (0.0, -0.08, 0.08, -0.16, 0.16, -0.24, 0.24):
                q = mg["hinge"] + tv * (lat_c + off) + n * (mg["plane"] + d)
                if np.linalg.norm(q - mg["hinge"]) < mg["door_len"] + h["r_out"] + 0.03:
                    continue                               # where the door swings
                r = float(np.linalg.norm(q - b))
                if not 0.30 < r < 0.68:
                    continue
                if tree is not None and tree.query(q, k=1)[0] < h["r_out"] + 0.025:
                    continue
                cands.append((d + 0.6 * abs(off), q))
        if not cands:
            self.log(f"  {name}: no free spot in front of the opening: turning it where it is")
            return None
        q = min(cands, key=lambda x: x[0])[1]
        self.log(f"  {name}: will set it down turned at ({q[0]:.3f},{q[1]:.3f}), in front of the opening")
        return q

    def microwave_put(self, name, mw, door=None):
        arm = self.arm
        mg = self.micro_geom(mw, door)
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
        # grasp the handle's outer bar from outside, hand level
        gin = h["r_out"] - 0.006
        g = np.array([*(h["c"] + h["dir"] * gin), 0.5 * (h["zlo"] + h["zhi"])])
        pitch = np.radians(float(os.environ.get("K9D_MUG_PITCH", "40")))     # the wrist rides high, over things behind
        Rs = _side_R(-h["dir"], pitch)
        back = -Rs[:, 2]                               # from the grip back toward the hand
        pre = g + back * 0.12
        arm.set_grip(False, 4)
        z_hi = max(h["top"] + 0.06, g[2] + 0.08)
        cur = arm.pos()
        if cur[2] < z_hi - 0.01:
            arm.goto([cur[0], cur[1], z_hi], tol=0.02, max_n=25, rtol=0.3)
        yaw0 = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        arm.goto([pre[0], pre[1], max(z_hi, pre[2])], R=rdown(yaw0), tol=0.03, max_n=45, rtol=0.3)
        arm.goto([pre[0], pre[1], max(z_hi, pre[2])], R=Rs, tol=0.02, max_n=60, rtol=0.1)
        arm.set_opening(0.045)
        arm.goto(pre, R=Rs, tol=0.01, max_n=40, rtol=0.06, open_to=0.045)
        arm.goto(g - back * 0.002, R=Rs, tol=0.005, max_n=45, rtol=0.05, vmax=0.5, open_to=0.045)
        arm.set_grip(True, 10)
        self.log(f"    put: handle grasped t={arm.t}")
        if arm.opening() < 0.003:
            raise SkillError(f"could not grasp {name}'s handle")
        self.held = dict(name=name, local=np.zeros((1, 3)), side=True)
        hang = g[2] - h["bottom"]                      # how far the mug's bottom hangs below the grip
        gp = arm.pos()
        lift = max(0.07, mg["floor"] + 0.02 - h["bottom"])
        arm.goto(gp + np.array([0, 0, lift]), R=Rs, tol=0.015, max_n=35, rtol=0.08, vmax=0.6)
        # where the mug's body goes: in the middle of the opening, well inside its front
        lat_c = 0.5 * (mg["gap"][0] + mg["gap"][1]) + 0.012
        # deep enough that the handle is inside the front too (the door must shut in front of it), short of the back
        depth_in = min(max(h["r_out"] + 0.018, h["R"] + 0.03), 0.165 - h["R"] - 0.012)
        body_t = mg["hinge"] + tv * lat_c + n * (mg["plane"] - depth_in)
        grip_t = body_t + n * gin
        z_in = mg["floor"] + 0.012 + hang
        if z_in - hang + (h["top"] - h["bottom"]) > mg["ceiling"] - 0.004:
            raise SkillError(f"{name} is too tall for the microwave")
        Ri = _side_R(-n, pitch)
        pre_in = grip_t + n * 0.13
        self.log(f"  {name} into {mw}: body to ({body_t[0]:.3f},{body_t[1]:.3f}), grip ({grip_t[0]:.3f},{grip_t[1]:.3f},{z_in:.3f})")
        cur = arm.pos()
        arm.goto([pre_in[0], pre_in[1], max(cur[2], z_in + 0.01)], R=Ri, tol=0.015, max_n=70, rtol=0.06, vmax=0.6)
        arm.goto([pre_in[0], pre_in[1], z_in + 0.006], R=Ri, tol=0.008, max_n=30, rtol=0.05, vmax=0.5)
        arm.goto([grip_t[0], grip_t[1], z_in + 0.006], R=Ri, tol=0.007, max_n=60, rtol=0.05, vmax=0.4)
        arm.goto([grip_t[0], grip_t[1], z_in - 0.008], R=Ri, tol=0.005, max_n=15, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.log(f"    put: let go inside t={arm.t}")
        self.held = None
        self.ent[name].moved = True
        cur = arm.pos()
        arm.goto(cur + np.array([*n, 0.0]) * 0.10, R=Ri, tol=0.015, max_n=25, rtol=0.1)
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.06]), R=Ri, tol=0.02, max_n=15, rtol=0.2)
        cur = arm.pos()                       # hand back to pointing down, here in the open, before anything else
        arm.goto(cur, R=rdown(float(np.arctan2(Ri[1, 0], Ri[0, 0]))), tol=0.02, max_n=30, rtol=0.15)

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
