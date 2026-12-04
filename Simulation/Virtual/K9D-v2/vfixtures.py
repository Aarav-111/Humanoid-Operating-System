"""K9D-V skills for fixtures, from perceived points only: drawers (open, close, put into), stove knob, burner.
The way a drawer opens is read from the handle: it sticks out of the cabinet face along the opening direction."""
import os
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
    def fast(self):
        """v2: the faster variants of a few moves (same end pose within 7 mm / 5 deg, fewer steps): always with
        K9D_FAST=1 (DEV), else only while the plan is short of steps (self.hurry, set by the plan runner)"""
        return os.environ.get("K9D_FAST", "0") != "0" or bool(getattr(self, "hurry", False))

    # ---------------------------------------------------------------- drawers
    def drawer_geom(self, name):
        e = self.ent[name]
        c, n, face, vertical, bar = self._drawer_geom(name)
        if getattr(e, "face", None) is None and os.environ.get("K9D_FACE_FIRST", "1") != "0":
            # v2 (general): the cabinet does not move: its face and the way its drawers open are kept from the very
            # first look, when nothing has been pushed about and the hand hides nothing (seen: after a push that left
            # a bowl in front of the cabinet, the second look took a side of the cabinet for its front; the handle was
            # then approached from the side and the task ran out of steps)
            e.face, e.normal = face, n
            e.first_bar = bar.copy()
            return c, n, face, vertical, bar
        if getattr(e, "face", None) is not None:          # face and direction as first seen (before any pulling)
            n, face = e.normal, e.face
            hb = getattr(e, "handle_bar", None)
            fb = getattr(e, "first_bar", None)
            if hb is not None and os.environ.get("K9D_TRACK_HANDLE", "1") != "0":
                bar = hb                                   # v2: the handle this drawer was opened / shut by, where it is now
            elif fb is not None and os.environ.get("K9D_FIRST_BAR", "1") != "0":
                # v2 (general): the handle chosen at the first look (e.g. "the top one of 3 handles") - not the marked
                # part's outermost points again (seen: the second call took the marks' own bar, the handle below the
                # named one; the wrong drawer was pulled three times and the task ran out of steps)
                bar = fb
            else:
                proj = e.P[:, :2] @ n
                bar = e.P[proj > proj.max() - 0.012]
            c = bar.mean(0)
        return c, n, face, vertical, bar

    def _drawer_geom(self, name):
        """(handle centre, outward unit normal (xy), cabinet face position along n, handle bar is vertical, bar points).
        The cabinet's lid (its highest big flat layer) gives the cabinet's axes and front face; the handle sticks out
        of the face along the opening direction (by more than 12 cm when the drawer is open)."""
        D = self.ent[name].P
        S_ = self.S
        if os.environ.get("K9D_DRAWER_NO_MOVABLES", "1") != "0":
            # v2 (general): things standing by the cabinet are not part of it (seen: a bowl in front of the drawer,
            # its rim at the handle's height, was taken for the handle, 14 cm out from the real one)
            mov = [k for k, e2 in self.ent.items() if k != name and len(e2.P)
                   and not any(w in e2.kind.lower() for w in ("drawer", "cabinet", "compartment", "shelf", "rack", "door"))]
            if mov:
                E2 = np.concatenate([self.ent[k].P for k in mov])
                dd, _ = cKDTree(E2).query(S_, k=1, distance_upper_bound=0.008)
                S_ = S_[~np.isfinite(dd)]
        G = group_of(S_, D)
        z = G[:, 2]
        bins = np.arange(z.min(), z.max() + 0.012, 0.006)
        h, e = np.histogram(z, bins=bins)
        big = np.where(h > 0.3 * h.max())[0]
        topz = (e[big[-1]] + e[big[-1] + 1]) / 2 if len(big) else z.max()
        if os.environ.get("K9D_LID_WIDE", "1") != "0":
            # v2 (general): the lid is the HIGHEST wide flat layer of the cabinet, even when a lower layer has many more
            # points (seen: an open bottom drawer's floor, 2965 points, beat the cabinet's own top, 712 points, so the
            # drawer's floor was taken for the lid and its front for the cabinet's face: the open drawer was "opened"
            # again three times and the task failed). A layer counts when it is flat (many points in one 6 mm slice)
            # and a filled board (its points cover most of their own rectangle, 4 cm or more across both ways), not
            # thin walls' top edges (an open drawer's) or a ring (a bowl's rim)
            import cv2 as _cv2
            for i in np.where(h >= max(0.12 * h.max(), 120))[0][::-1]:
                if i <= (big[-1] if len(big) else -1):
                    break
                zc_ = (e[i] + e[i + 1]) / 2
                L_ = G[np.abs(z - zc_) < 0.008][:, :2]
                if len(L_) < 30:
                    continue
                (cx_, cy_), (w1_, w2_), a_ = _cv2.minAreaRect((L_ * 1000).astype(np.float32))
                if min(w1_, w2_) < 40.0:
                    continue
                t_ = np.radians(a_)
                Rr_ = np.array([[np.cos(t_), np.sin(t_)], [-np.sin(t_), np.cos(t_)]])
                U_ = (L_ * 1000 - np.array([cx_, cy_])) @ Rr_.T
                cells = {(int(np.floor(u / 10)), int(np.floor(v / 10))) for u, v in U_}
                fill = len(cells) / max(1.0, np.ceil(w1_ / 10) * np.ceil(w2_ / 10))
                if os.environ.get("K9D_DEBUG_FACE"):
                    self.log(f"    (dev) lid candidate z {zc_:.3f}: {h[i]} pts, {w1_:.0f} x {w2_:.0f} mm, filled {fill:.2f}")
                if fill >= 0.5:
                    if os.environ.get("K9D_DEBUG_FACE"):
                        self.log(f"    (dev) lid: the flat board at z {zc_:.3f} ({h[i]} pts), not z {topz:.3f}")
                    topz = zc_
                    break
        lid = G[np.abs(z - topz) < 0.008]
        if len(lid) < 30:
            lid = G
        if os.environ.get("K9D_DEBUG_FACE") == "2":
            self.log(f"    (dev) drawer group {len(G)} pts z {z.min():.3f}..{z.max():.3f} topz {topz:.3f} lid {len(lid)} "
                     f"x {lid[:, 0].min():.3f}..{lid[:, 0].max():.3f} y {lid[:, 1].min():.3f}..{lid[:, 1].max():.3f} | "
                     f"hist {' '.join(f'{e[i]:.3f}:{h[i]}' for i in range(len(h)) if h[i] > 0.1 * h.max())}")
        import cv2
        (_, _), (_, _), ang = cv2.minAreaRect((lid[:, :2] * 1000).astype(np.float32))   # the lid's rectangle
        th = np.radians(ang)
        ev = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        best = None
        board = os.environ.get("K9D_FACE_BOARD", "1") != "0"
        by_handles = os.environ.get("K9D_FACE_BY_HANDLES", "1") != "0"
        cands = [ev[:, col] * sg for col in (0, 1) for sg in (1.0, -1.0)]
        dw = abs(((np.degrees(th) + 45.0) % 90.0) - 45.0)        # how far the lid's rectangle is from the room's axes
        if os.environ.get("K9D_FACE_AXES", "1") != "0" and dw > 5.0:
            # v2 (general): the lid seen only in part (its back half outside the camera's view: 10 of its 19 cm) gave a
            # rectangle turned 19 deg; along those turned sides no face showed its handles and a side was taken for
            # the front (the drawer was "pulled" three times by a side panel, 478 steps). The room's own axes are
            # tried too; the face with the most handles standing out of it still decides
            cands += [np.array(v_, float) for v_ in ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0))]
        for a in cands:
            if True:
                fa = self._board_face(lid, a, G, topz) if board else np.percentile(lid[:, :2] @ a, 99)
                out = np.max(D[:, :2] @ a) - fa
                # v2: the drawers' face is the one with handles standing out of it (each drawer has one); the old
                # measure alone (how far the marked part sticks out) took a side or the back when an open drawer or
                # a partial view of the lid moved the face estimate
                nb = min(len(self._handle_levels(G, a, fa)), 3) if by_handles else 0
                key = (nb, out)
                if os.environ.get("K9D_DEBUG_FACE"):
                    self.log(f"    (dev) face candidate a=({a[0]:.2f},{a[1]:.2f}) handles {nb} out {out:.3f} face {fa:.3f}")
                if best is None or key > best[0]:
                    best = (key, a)
        n = best[1] / np.linalg.norm(best[1])
        if len(cands) > 4 and any(best[1] is c_ for c_ in cands[4:]):
            self.log(f"  drawer {name}: the lid's rectangle is turned {dw:.0f} deg from the room's axes; the face with "
                     f"{best[0][0]} handles along ({n[0]:.2f},{n[1]:.2f}) is taken")
        self._face_nb = int(best[0][0])        # handles seen standing out of the chosen face (0: the face is a guess)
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
        if os.environ.get("K9D_FACE_BOARD", "1") != "0":
            # v2: an open drawer's top edges lie in the lid's layer too (two thin side walls and its front edge, 12+ cm
            # out). The face is where the lid's full-width board ends, not the outermost lid point.
            f2 = self._board_face(lid, n, G, topz)
            if abs(f2 - face) > 0.02:
                self.log(f"  drawer {name}: cabinet face at {f2:.3f} (the lid's board), not {face:.3f}: a drawer stands open")
            face = f2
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
        if os.environ.get("K9D_DRAWER_ORDINAL", "1") != "0":
            # v2: "top / middle / bottom drawer" (in the step's name or the instruction): the handle at that height
            # among all the cabinet's handles (the marked part of the cabinet may hold more than one drawer)
            word = self._drawer_word(name)
            if word:
                levels = self._handle_levels(G, n, face)
                pick = None
                zc_now = float(bar[:, 2].mean())
                # trust the levels only if they include the handle chosen so far (else some handle was missed)
                trust_ = len(levels) >= 2 and min(abs(float(L[:, 2].mean()) - zc_now) for L in levels) < 0.02
                bar_out_ = float((bar[:, :2] @ n).max()) - face
                if (not trust_ and len(levels) >= 2 and bar_out_ < 0.012
                        and os.environ.get("K9D_ORDINAL_FLUSH", "1") != "0"):
                    # v2 (general; fix 36, 3 Dec): the marked part's own outer layer is no handle at all (it stands
                    # flush with the face: the marks held only a strip or the top of the cabinet), while the cabinet
                    # shows its handles standing out: the drawer named by the instruction is taken among those (seen:
                    # a flush strip "pulled" twice, the middle drawer never opened, out of steps). KEPT: 62 drawer
                    # episodes (15 tasks naming a top/middle/bottom drawer x 4 seeds + 2): it acted in 2, gained 2, lost 0)
                    self.log(f"  drawer {name}: the marked part's outer layer stands {100 * bar_out_:.1f} cm out of the face "
                             f"(no handle); the cabinet shows {len(levels)} handles: the {word} one")
                    trust_ = True
                if trust_:
                    if word in ("top", "upper", "highest"):
                        pick = levels[0]
                    elif word in ("bottom", "lower", "lowest"):
                        pick = levels[-1]
                    elif word == "middle" and len(levels) % 2 == 1:
                        pick = levels[len(levels) // 2]
                if pick is not None and np.linalg.norm(pick.mean(0) - bar.mean(0)) > 0.02:
                    self.log(f"  drawer {name}: the {word} one of {len(levels)} handles (z {pick[:, 2].mean():.3f},"
                             f" not z {bar[:, 2].mean():.3f})")
                    bar = pick
        t = np.array([-n[1], n[0]])
        vertical = np.ptp(bar[:, 2]) > np.ptp(bar[:, :2] @ t)
        return bar.mean(0), n, face, vertical, bar

    @staticmethod
    def _board_face(lid, n, G, topz):
        """Front edge (along n) of the cabinet lid's board: the full-width part of the lid layer, walked outward from
        its fullest row. Rows hidden by something standing on the lid still count; gaps of up to 2 cm are bridged."""
        s = lid[:, :2] @ n
        t = lid[:, :2] @ np.array([-n[1], n[0]])
        edges = np.arange(s.min(), s.max() + 0.0101, 0.01)
        if len(edges) < 3:
            return float(np.percentile(s, 99))
        idx = np.clip(np.digitize(s, edges) - 1, 0, len(edges) - 2)
        nb = len(edges) - 1
        fill = np.array([len(np.unique(np.floor(t[idx == i] / 0.01))) for i in range(nb)])
        above = G[G[:, 2] > topz + 0.012]
        sa = above[:, :2] @ n if len(above) else np.zeros(0)
        hidden = np.array([bool(np.any((sa >= edges[i]) & (sa < edges[i + 1]))) for i in range(nb)])
        k = int(np.argmax(fill))
        ok = (fill >= 0.4 * fill[k]) | hidden
        j, gap = k, 0
        for i in range(k + 1, nb):
            if ok[i]:
                j, gap = i, 0
            else:
                gap += 1
                if gap > 2:
                    break
        inside = s <= edges[j + 1] + 1e-9
        return float(np.percentile(s[inside], 99))

    def _drawer_word(self, name):
        import re
        for w in re.findall(r"[a-z]+", name.lower()):
            if w in ("top", "middle", "bottom", "upper", "lower", "highest", "lowest"):
                return w
        text = (getattr(self, "instruction", "") or "").lower()
        found = set(re.findall(r"\b(top|middle|bottom|upper|lower)\s+(?:[a-z]+\s+)?(?:drawer|layer)", text))
        return found.pop() if len(found) == 1 else None

    def _handle_levels(self, G, n, face):
        """The cabinet's drawer handles, highest first: the outermost bar of each part standing out of the face."""
        s = G[:, :2] @ n
        P = G[(s > face + 0.012) & (s < face + 0.30) & (G[:, 2] > self.table_z + 0.015)]
        if len(P) < 8:
            return []
        pairs = cKDTree(P).query_pairs(0.012, output_type="ndarray")
        comp = vscene._components(len(P), pairs)
        t = np.array([-n[1], n[0]])
        bars = []
        for i in np.unique(comp):
            Q = P[comp == i]
            if len(Q) < 6:
                continue
            sq = Q[:, :2] @ n
            b = Q[sq > sq.max() - 0.012]
            if len(b) < 4:
                continue
            lt, hz = float(np.ptp(b[:, :2] @ t)), float(np.ptp(b[:, 2]))
            if not (0.06 <= max(lt, hz) <= 0.22 and min(lt, hz) <= 0.025):    # a thin bar a hand can take (6-22 cm
                continue                                                         # long), not a panel's edge or a strip
            bars.append(b)
        bars.sort(key=lambda b: -float(b[:, 2].mean()))

        def thin(b):
            return min(float(np.ptp(b[:, :2] @ t)), float(np.ptp(b[:, 2])))

        def out(b):
            return float((b[:, :2] @ n).max()) - face
        outmost = os.environ.get("K9D_HANDLE_OUTMOST", "1") != "0"
        levels = []                                     # bars at one height (within 3 cm) are one drawer
        for b in bars:
            if levels and abs(float(levels[-1][:, 2].mean()) - float(b[:, 2].mean())) < 0.03:
                if outmost and abs(out(b) - out(levels[-1])) > 0.005:
                    # v2 (general; fix 28, 3 Dec): of two bars at one height, the one standing farther out of the face is the
                    # handle; a drawer front's seam or edge stands ~1 cm out, a handle ~2.8 cm. Seen: a 1-2 mm thin seam
                    # 1.3 cm out won over the real handle, being "thinner", and the hand gripped the seam and slipped)
                    if out(b) > out(levels[-1]):
                        levels[-1] = b
                elif thin(b) < thin(levels[-1]) - 0.003:  # the more handle-like (thinner) bar stands for the drawer
                    levels[-1] = b
                continue
            levels.append(b)
        return levels

    def _side_R(self, dopen, vertical=False):
        dopen = np.array([dopen[0], dopen[1], 0.0])
        zx = -dopen
        xx = np.array([0.0, 0.0, 1.0]) if not vertical else np.array([-dopen[1], dopen[0], 0.0])
        R = np.stack([xx, np.cross(zx, xx), zx], axis=1)
        return self._twin(R, 1)[0] if not vertical else R

    def _side_best(self, R, p, quiet=False):
        """v2: a hand turned half round about its own pointing axis grips the same way, but the wrist joint must turn
        half a turn more, and may hit its stop (the arm then stalls 5 cm short of the handle). Of the two, take the
        one the arm's own kinematics can reach, with its joints farthest from their stops."""
        if os.environ.get("K9D_IK", "1") == "0":
            return R
        T = R @ np.diag([-1.0, -1.0, 1.0])
        try:
            a, b = self.arm.ik(p, R), self.arm.ik(p, T)
        except Exception as ex:
            self.log(f"    (own kinematics check failed: {ex})")
            return R

        def bad(k):
            return k[0] > 0.01 or k[1] > 0.08
        ka, kb = (bad(a), -min(a[2], 0.3)), (bad(b), -min(b[2], 0.3))
        if kb < ka and (bad(a) or b[2] > a[2] + 0.15):
            if not quiet:
                self.log(f"    hand turned half round: this way the wrist stays {b[2]:.2f} rad from its stops "
                         f"(the other way {'cannot reach' if bad(a) else f'{a[2]:.2f}'})")
            return T
        if os.environ.get("K9D_TURN_FREE", "1") != "0":
            # v2 (general): the check above asks whether SOME arm pose reaches the turn inside the joint ranges; the
            # hand controller does not look for one, it turns the hand the short way from where the joints are now.
            # If that way ends at a joint stop and the half-round turn does not, take the half-round turn (seen: a
            # pose 'reachable' only with the elbow swung far out; the controller ran the wrist into its stop and
            # stalled 4-10 cm short for 400 steps)
            try:
                fa, fb = self.arm.ik_free(p, R), self.arm.ik_free(p, T)
                if fa[2] < 0.05 and fb[2] > 0.2 and not bad(fb):
                    if not quiet:
                        self.log(f"    hand turned half round: the short way would end with a joint {'past' if fa[2] < 0 else 'at'} "
                                 f"its stop ({fa[2]:.2f} rad); the other way stays {fb[2]:.2f} rad inside")
                    return T
            except Exception as ex:
                self.log(f"    (own kinematics check failed: {ex})")
        return R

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
        big = abs((yaw0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > 1.0
        if os.environ.get("K9D_SIDE_FAST", "1") != "0":
            # v2 (general): the hand's turns are made while it travels, not as moves of their own (the rise, the way
            # across, the turn about the vertical and the tip to the side were four moves, 50-57 steps; a short task
            # with a drawer to open ran out of its 300 steps a few steps before letting go). First part of the way
            # (rising, still far from the handle): the turn about the vertical; the rest: the tip to the side.
            if (cur[2] < zs - 0.01 and not big and os.environ.get("K9D_SIDE_SLANT", "1") != "0"
                    and not self._line_clear(cur[:2], cur[2] + 0.02, start[:2], zs, 0.03, 0.06, ())):
                # v2 (general): straight up only as far as it takes for the slanted way on to be clear (at least 6 cm,
                # for the hand's body as it tips to the side), not all the way to the approach height first (a rise of
                # 18 cm stood on its own: 14 steps of a 300-step drawer task that ran out a few steps short)
                for dz in np.arange(0.06, zs - cur[2] - 0.03, 0.02):
                    if self._line_clear(cur[:2], cur[2] + dz, start[:2], zs, 0.03, 0.06, ()):
                        self.log(f"    open: up {100 * dz:.0f} cm, then on to the handle and turned on the way")
                        arm.goto([cur[0], cur[1], cur[2] + dz], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
                        cur = arm.pos()
                        break
            if cur[2] < zs - 0.01 and not self._line_clear(cur[:2], cur[2] + 0.02, start[:2], zs, 0.03, 0.06, ()):
                if big:
                    arm.goto([cur[0], cur[1], zs], R=rdown(yaw0), tol=0.02, max_n=22, rtol=0.4)
                    big = False
                else:
                    arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
                cur = arm.pos()
            if big:
                mid = cur[:2] + 0.5 * (start[:2] - cur[:2])
                arm.goto([mid[0], mid[1], max(zs, cur[2])], R=rdown(yaw0), tol=0.04, max_n=18, rtol=0.4)
            arm.goto([start[0], start[1], zs], R=R, tol=0.03, max_n=50, rtol=0.28)
            arm.goto(start, R=R, tol=0.012, max_n=25, rtol=0.08)
            return
        if cur[2] < zs - 0.01 and not self._line_clear(cur[:2], cur[2] + 0.02, start[:2], zs, 0.03, 0.06, ()):
            arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
        if big:
            arm.goto([start[0], start[1], zs], R=rdown(yaw0), tol=0.05, max_n=25, rtol=0.35)
        arm.goto([start[0], start[1], zs], R=R, tol=0.03, max_n=50, rtol=0.28)
        arm.goto(start, R=R, tol=0.012, max_n=25, rtol=0.08)

    def _side_leave(self, dopen, R, next_yaw=None):
        arm = self.arm
        d3 = np.array([dopen[0], dopen[1], 0.0])
        cur = arm.pos()
        arm.goto(cur + d3 * 0.03 + np.array([0, 0, 0.03]), R=R, tol=0.015, max_n=8)
        cur = arm.pos()
        yaw = np.arctan2(-dopen[1], -dopen[0]) + np.pi / 2
        tgt = cur + np.array([-0.05, 0.0, 0.05])
        trig = float(os.environ.get("K9D_LEAVE_TRIG", "0.62"))
        if os.environ.get("K9D_LEAVE_IN", "1") != "0" and self.reach(tgt[:2], tgt[2]) > trig:
            # v2 (general, after any grasp from the side): turning the hand to point down puts the wrist above it. Far
            # out and high, that takes the arm to its full stretch (elbow at its stop), and from there it cannot move
            # on (seen: stuck after opening a far, high drawer). So first come in toward the arm's base with the hand
            # still turned as it gripped, to where pointing down is an easy reach; turn it there.
            r = cur[:2] - self.base_xy
            rn = float(np.linalg.norm(r)) + 1e-9
            d_in = 0.0
            # v2: only when turning the hand down at the leave point would put the wrist near full stretch (trig: 0.68
            # of the ~0.77 m the arm reaches; an earlier version came in whenever past 0.62 and cost steps for nothing)
            while d_in < 0.20 and self.reach(cur[:2] - r / rn * d_in, cur[2] + 0.05) > float(os.environ.get("K9D_LEAVE_REACH", "0.60")):
                d_in += 0.01
            if d_in > 0.02:
                mid = np.array([cur[0] - r[0] / rn * d_in, cur[1] - r[1] / rn * d_in, cur[2] + 0.03])
                self.log(f"    leaving: far out ({self.reach(cur[:2], cur[2] + 0.05):.2f} m): {100 * d_in:.0f} cm in toward the base before the hand turns down")
                arm.goto(mid, R=R, tol=0.02, max_n=22, rtol=0.3)
                cur = arm.pos()
                tgt = cur + np.array([0.0, 0.0, 0.02])
                if os.environ.get("K9D_LEAVE_TURN", "1") == "0":
                    # v2: the next move turns the hand anyway (to the next grasp's own turn) while it rises: turning it
                    # down here first is a second, separate turn (~12 steps)
                    return
        if os.environ.get("K9D_LEAVE_IK", "0") != "0":
            # v2 (general): turning the hand to point down puts the wrist above it; far out and high (a top drawer,
            # pulled sideways) that leaves the arm straight at its elbow stop, from where it cannot move on (seen: 150
            # steps stuck after opening a far top drawer). The arm's own kinematics say where pointing down is an easy
            # reach: come in toward the base that far first, the hand still turned as it pulled, then turn it
            Rd = rdown(arm.best_yaw(yaw))
            # (comfortably bent: turning the hand ~90 deg out there passes through poses straighter than the end one;
            # an elbow at -0.5 rad at the end went straight on the next move, seen)
            q4c = float(os.environ.get("K9D_LEAVE_Q4", "-0.9"))
            # (the pose the arm will actually take: the solution nearest to how it stands now, as its controller
            # moves it continuously from there)
            if os.environ.get("K9D_DEBUG_LEAVE"):
                for pf in ("near", "margin"):
                    e_, re_, mg_, q_ = arm.ik(tgt, Rd, prefer=pf)
                    print(f"   LEAVE ik {pf}: err {e_:.3f} rerr {re_:.3f} margin {mg_:.2f} q {np.round(q_, 2).tolist()} | now q "
                          f"{np.round(arm.qnow(), 2).tolist()} tgt {np.round(tgt, 3).tolist()}", flush=True)
            if not self.reach_ok(tgt, Rd, margin=0.08, q4_max=q4c, prefer="near"):
                r = cur[:2] - self.base_xy
                rn = float(np.linalg.norm(r)) + 1e-9
                found = None
                for dz in (0.0, -0.03):
                    for d_in in np.arange(0.02, 0.301, 0.02):
                        p = np.array([cur[0] - r[0] / rn * d_in, cur[1] - r[1] / rn * d_in, cur[2] + 0.02 + dz])
                        if self.reach_ok(p, Rd, margin=0.08, q4_max=q4c, prefer="near"):
                            found = p
                            break
                    if found is not None:
                        break
                if found is not None:
                    self.log(f"    leaving: pointing the hand down here would stretch the arm straight: "
                             f"{100 * float(np.linalg.norm(found[:2] - cur[:2])):.0f} cm in toward the base first")
                    arm.goto(found, R=R, tol=0.02, max_n=25, rtol=0.3)
                    tgt = found + np.array([0.0, 0.0, 0.01])
        if next_yaw is not None:
            # v2 (general): turned down straight to the heading the next pick will want (one turn of ~120 deg about a
            # slanted axis, instead of the quarter turn down here and then up to a quarter turn about the vertical on the
            # way to the next grasp: the hand turns at only ~3.5 deg a step, and that second turn, made while moving,
            # pushed the hand 8 cm off its way and back, seen: 24 steps for a 14 cm move in a 300-step task)
            self.log(f"    leaving: hand turned down to the next pick's heading ({np.degrees(next_yaw):.0f} deg, not "
                     f"{np.degrees(yaw):.0f})")
            yaw = next_yaw
        arm.goto(tgt, R=rdown(self._down_yaw(yaw, tgt)), tol=0.04, rtol=0.4, max_n=int(os.environ.get("K9D_LEAVE_TURN_N", "12")))

    def _down_yaw(self, yaw, at):
        """v2 (general): which way round to turn the hand down after a grip from the side (yaw or yaw + half a turn:
        the fingers are alike). The nearer turn can leave the wrist joint at the end of its range, and the next move then
        has to unwind it (seen: wrist left at 2.1-2.4 of its 2.9 rad, the next pick needed it 0.5 further, so the hand
        went the long way round: 42 steps for a 13 cm move in a task with none to spare). The arm's own kinematics say
        where the wrist ends up for either turn: take the one that leaves it within 1.8 rad of its middle; if both or
        neither do, the nearer turn as before."""
        arm = self.arm
        near = arm.best_yaw(yaw)
        if os.environ.get("K9D_DOWN_YAW", "1") == "0":
            return near
        try:
            res = []
            for y in (near, near + np.pi):
                f = arm.ik_free(np.asarray(at, float), rdown(y))
                res.append((f[0] > 0.02 or f[1] > 0.15 or f[2] < 0.1, abs(float(f[3][6])), y))
            (bad0, w0, y0), (bad1, w1, y1) = res
            lim = float(os.environ.get("K9D_DOWN_YAW_LIM", "1.8"))
            if not bad1 and w1 < lim and (bad0 or w0 >= lim):
                self.log(f"    leaving: hand turned down the other way round (wrist then at {w1:.1f} rad, not {w0:.1f} of its 2.9)")
                return y1
        except Exception as ex:
            self.log(f"    (own kinematics check failed: {ex})")
        return near

    def front_look(self, name):
        """K9D-v2 (colour only): look at a drawer's cabinet from in front of its face, once (see rgbfront.py)."""
        if getattr(self, "rgbd", None) is None or name in getattr(self, "_front_seen", set()):
            return
        import rgbfront
        self._front_seen = getattr(self, "_front_seen", set()) | {name}
        first = getattr(self, "first_frame", None)
        e = self.ent[name]
        if first is None or not len(e.P):
            return
        G = group_of(self.S, e.P)
        rect = rgbfront.lid_rect(G, self.table_z)
        if rect is None:
            self.log(f"  {name}: no cabinet lid measured for a look at its face")
            return
        mk, va, marks = first["mks"][0], first["views"][0], first["marks"].get(name, [])
        rays = rgbfront.mark_rays(mk, va, marks)
        face = rgbfront.find_face(rect, rays, self.table_z, log=self.log) if rays is not None else None
        if face is None:
            self.log(f"  {name}: the fixed camera's rays through its marks meet no side of the cabinet")
            return
        n, X, frac = face
        d_out = float(os.environ.get("K9D_FRONT_D", "0.18"))
        xy = X[:2] + n * d_out
        z = max(rect["top"], float(X[2])) + float(os.environ.get("K9D_FRONT_H", "0.22"))
        self.log(f"  {name}: looking at the cabinet's face from in front of it (n=({n[0]:.2f},{n[1]:.2f}), "
                 f"{frac:.0%} of the marks' rays meet it) from ({xy[0]:.2f},{xy[1]:.2f},{z:.2f})")
        self.transit(xy, z, self.arm.yaw())
        self.refresh()
        # the drawer's points again: the point map as the fixed camera's first frame sees it, inside its marks
        rd = self.rgbd
        zb = rd.zbuffer(va, rad=1)
        import rgbground
        P, _ = rgbground.entity_points(dict(marks=marks), [mk], [va], [zb], self.table_z)
        if len(P) >= 10:
            e.P = P
            self.log(f"  {name}: {len(P)} points on its marks after the look at the face")

    def drawer_look(self, name):
        """v2 (general, depth version): when no side of the cabinet shows handles standing out of it (the cabinet
        mostly hidden, e.g. behind a dish rack, so the first frame saw little more than the marked handle), look down at
        it once with the hand camera from above the marked part, then work the cabinet's face out again from the new
        look (seen: all four sides showed no handle, a side was guessed and the drawer pulled the wrong way twice)."""
        if (getattr(self, "rgbd", None) is not None or os.environ.get("K9D_DRAWER_LOOK", "1") == "0"
                or name in getattr(self, "_drawer_looked", set()) or self.held):
            return
        e = self.ent[name]
        if not len(e.P):
            return
        self._drawer_looked = getattr(self, "_drawer_looked", set()) | {name}
        try:
            self._drawer_geom(name)
        except Exception:
            return
        if getattr(self, "_face_nb", 1) > 0:
            return
        arm = self.arm
        c = (e.P[:, :2].min(0) + e.P[:, :2].max(0)) / 2
        cam_off = np.zeros(2)
        try:
            K_, T_ = __import__("perceive")._intrinsics(self.sim, "robot0_eye_in_hand", 256, 256)
            cam_off = T_[:2, 3] - arm.pos()[:2]
        except Exception:
            pass
        G = group_of(self.S, e.P)
        top = float(np.percentile(G[:, 2], 98)) if len(G) else float(e.P[:, 2].max())
        xy = c - cam_off
        z = top + float(os.environ.get("K9D_DRAWER_LOOK_H", "0.26"))
        self.log(f"  drawer {name}: no side of its cabinet shows handles: looking down at it from "
                 f"({xy[0]:.2f},{xy[1]:.2f},{z:.2f}) first")
        self.transit(xy, z, arm.yaw())
        self.refresh()
        e.face = None                                  # the face is worked out afresh from this look
        try:
            self._drawer_geom(name)
            self.log(f"  drawer {name}: after the look {self._face_nb} handle(s) stand out of the chosen side")
        except Exception:
            pass

    def open(self, name):
        if self.held:
            raise SkillError("hands are full")
        e = self.ent[name]
        if "microwave" in e.kind:
            raise SkillError("microwave doors are not supported")
        if getattr(e, "opened", 0) > 0.12:
            return
        if "drawer" in e.kind.lower():
            self.front_look(name)
            self.drawer_look(name)
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(name)
        e.face, e.normal = face, n                 # the cabinet face does not move: keep it from this first look
        already = float(c[:2] @ n - face)          # how far the handle stands out of the cabinet face
        self.log(f"  drawer {name}: handle ({c[0]:.3f},{c[1]:.3f},{c[2]:.3f}) n=({n[0]:.2f},{n[1]:.2f}) out {already:.3f} bar n={len(bar)} ext {np.ptp(bar, axis=0).round(3)}")
        pre = 0.0
        if already > 0.12:
            # v2: the handle stands ~2.6 cm out of a shut drawer, so a drawer at its stop (16 cm) reads ~0.186 here;
            # 0.152 took a drawer 14 cm open for 'at its stop': a bowl then did not fit between its front wall and the
            # handles of the drawers above, landed on the front wall and the drawer could not be shut (seen)
            full = float(os.environ.get("K9D_OPEN_FULL", "0.175"))
            if not full or already >= full:
                e.opened = already
                e.handle_bar = bar.copy()
                return
            if already >= float(os.environ.get("K9D_OPEN_ENOUGH", "0.145")):
                # v2 (general): out 14.5 cm or more, it is near its stop (these drawers open 14-17 cm): a pull on gains a
                # centimetre or so and can cost a great deal where the handle is awkward to reach (seen: 15.2 cm open,
                # two pulls for 1.2 cm more took 467 of the task's 520 steps)
                self.log(f"  drawer {name}: open {100 * already:.1f} cm, near its stop: left as it is")
                e.opened = already
                e.handle_bar = bar.copy()
                return
            if os.environ.get("K9D_OPEN_NEED", "1") != "0":
                # v2 (general): pull it on only if what will go in needs the room. A thing much taller than wide is
                # laid down across the drawer and needs only its own thickness of depth; a wide thing (a bowl) needs
                # its whole width. (Seen: a bottle; the drawer stood 14 cm open, the pull on to its stop cost 110 of
                # the task's 520 steps and none were left to shut it.)
                need = 0.0
                for nm in getattr(self, "_open_for", {}).get(name, ()):
                    if nm in self.ent and len(self.ent[nm].P) > 10:
                        Pn = self.ent[nm].P
                        wx = np.sort(np.ptp(Pn[:, :2], axis=0))
                        tall = float(np.ptp(Pn[:, 2])) > 1.2 * float(wx[1])
                        need = max(need, float(wx[0] if tall else wx[1]))
                # handle's stand-off and the front wall; the back of the open part is the cabinet's face, and the drawer
                # goes on behind it (v2: the old 2.5 cm for "front and back walls" plus a 2 cm margin pulled a drawer
                # 16.7 cm open on for a 10.7 cm bowl: 165 of the task's 520 steps for 1.5 cm more, seen)
                room = already - 0.027 - float(os.environ.get("K9D_OPEN_WALLS", "0.012"))
                if need > 0 and room >= need + float(os.environ.get("K9D_OPEN_MARGIN", "0.01")):
                    self.log(f"  drawer {name}: partly open ({already:.3f}), {100 * room:.0f} cm of room inside; what goes in needs "
                             f"{100 * need:.0f} cm: left as it is")
                    e.opened = already
                    e.handle_bar = bar.copy()
                    return
            # v2: a drawer standing partly open leaves little room inside (a bowl as wide as the gap wedges in it at the
            # slightest tilt): pull it on to its stop
            pre = already
            self.log(f"  drawer {name}: partly open ({already:.3f}): pulling it on to its stop for more room")
        d3 = np.array([n[0], n[1], 0.0])
        bar0, c0 = bar.copy(), c.copy()
        moved = 0.0
        low = float(bar[:, 2].max()) - self.table_z
        if not vertical and low < float(os.environ.get("K9D_LOW_HANDLE", "0.085")):
            # version 2: a handle this low cannot be pinched from the front (the hand is 20 cm across the fingers'
            # travel, so with the fingers above and below the bar it hits the table). Press the closed fingertips on the
            # bar's top instead, the hand tipped up and out of the way of the handle above, and drag it out.
            return self._open_low(name, e, c, n, face, bar, low, pre=pre)
        # come at the handle from straight in front, or slanted if something stands in the way of the hand
        S = self.others(exclude=(name,))
        cab = group_of(self.S, self.ent[name].P, box=0.4)
        if len(S) and len(cab):
            S = S[~np.isfinite(cKDTree(cab).query(S, k=1, distance_upper_bound=0.01)[0])]
        best = None
        for th in (0.0, 0.5, -0.5, 0.8, -0.8):
            nt = np.array([np.cos(th) * n[0] - np.sin(th) * n[1], np.sin(th) * n[0] + np.cos(th) * n[1]])
            # v2: where the pull ends, would the arm stand straight (elbow at its stop)? From there it cannot move on
            # (seen after pulling a far, high drawer). Its own kinematics tell: a slanted hand keeps the wrist nearer.
            far = 0
            if os.environ.get("K9D_IK", "1") != "0":
                try:
                    Rt = self._side_best(self._side_R(nt, vertical), c, quiet=True)
                    ik_ = arm.ik(c + d3 * max(0.03, 0.16 - pre), Rt)
                    far = int(ik_[0] > 0.01 or ik_[3][3] > float(os.environ.get("K9D_PULL_Q4", "-0.45")))
                except Exception:
                    far = 0
            k = 0
            if len(S):
                q = S[:, :2] - c[:2]
                along = q @ nt
                across = np.abs(q @ np.array([-nt[1], nt[0]]))
                # only things standing up to near the handle's height block the hand (a plate on the table does not)
                k = int(np.sum((along > 0.01) & (along < 0.32) & (across < 0.06) & (S[:, 2] > c[2] - 0.07) & (S[:, 2] < c[2] + 0.12)
                               & (S[:, 2] > self.table_z + 0.03)))    # a plate lying flat in front is under the hand
                k = k if k >= 15 else 0
            if best is None or (k, far, abs(th)) < best[0]:
                best = ((k, far, abs(th)), th, nt)
        (k_b, far_b, _), th_app, n_app = best
        if th_app:
            self.log(f"    open: coming in at {np.degrees(th_app):.0f} deg (straight on, something stands in front of {name} "
                     f"or the arm would end the pull stretched out)")
        R = self._side_best(self._side_R(n_app, vertical), c)
        for attempt in range(3):
            if attempt == 1 and moved < 0.02 and th_app:
                # coming in slanted did not catch the handle: straight in this time
                self.log(f"    open: the slanted way did not move {name}; straight in now")
                th_app, n_app = 0.0, n.copy()
                R = self._side_best(self._side_R(n_app, vertical), c)
            c = c0 + d3 * moved
            arm.set_grip(False, 3)
            self.log(f"    open: approach from t={arm.t}")
            self._side_approach(c, n_app, R, back=0.055)
            self.log(f"    open: at handle t={arm.t}")
            fast = self.fast()      # v2: fewer steps (same end pose within 7 mm / 5 deg)
            arm.goto(c + np.array([n_app[0], n_app[1], 0.0]) * 0.004, R=R, tol=0.007, max_n=30, vmax=1.0 if fast else 0.7,
                     settle=1, rtol=0.09 if fast else 0.04)
            arm.set_grip(True, 8)
            cur = arm.pos()
            o_grip = arm.opening()
            arm.goto(cur + d3 * max(0.03, 0.175 - moved), R=R, tol=0.012, max_n=40,
                     vmax=float(os.environ.get("K9D_PULL_VMAX", "0.8")))
            o_pull, pulled = arm.opening(), float((arm.pos() - cur) @ d3)
            arm.set_grip(False, 5)
            self.log(f"    open: pulled t={arm.t}")
            self._side_leave(n, R, next_yaw=self._next_pick_yaw(name) if os.environ.get("K9D_LEAVE_NEXT", "1") != "0" else None)
            self.refresh()
            moved_before = moved
            moved = self.handle_shift(bar0, n)          # where the handle really is now (cameras)
            if (os.environ.get("K9D_PULL_HAND", "1") != "0" and 0.012 <= o_grip <= 0.05 and o_pull >= 0.012
                    and moved_before + pulled - 0.01 > moved + float(os.environ.get("K9D_PULL_HAND_TOL", "0.005"))):
                # (v2: 0.5 cm, was 2: the hand 16.4 cm out still holding, the cameras 13.5: 1 mm short of the old margin,
                # and the drawer, open 15 cm, was pulled twice more until the task ran out of steps, seen)
                # v2 (general): the fingers closed on the handle (1.2-5 cm apart) and still held it at the end of the
                # pull, so the drawer came out as far as the hand did. The cameras' fit of the handle can slip onto
                # the drawer's own side walls (seen: hand 16.6 cm out, still holding; cameras 10.8 cm; the open
                # drawer was pulled twice more, pinching its front, and the task ran out of steps)
                self.log(f"  open {name}: the hand pulled it {100 * pulled:.1f} cm holding the handle; the cameras saw "
                         f"{100 * (moved - moved_before):.1f} cm: going by the hand")
                moved = moved_before + pulled - 0.01
            self.log(f"  open {name}: handle now {pre + moved:.3f} out (attempt {attempt + 1}; fingers {1000 * o_grip:.0f} mm at the "
                     f"grip, {1000 * o_pull:.0f} mm after the pull; hand pulled {100 * pulled:.1f} cm)")
            if pre + moved > 0.145 and (not pre or moved > 0.01 or attempt >= 1):   # open past 14 cm (pulled on, if partly open)
                break
            slip_ = (os.environ.get("K9D_OPEN_SLIP_STOP", "0") != "0" and 0.012 <= o_grip <= 0.05 and o_pull < 0.005)
            if (pre and os.environ.get("K9D_OPEN_AT_STOP", "1") != "0" and moved - moved_before < 0.005
                    and ((0.012 <= o_grip <= 0.05 and (o_pull >= 0.012 or pulled < 0.015 or slip_)) or attempt >= 1)):
                # (v2, option: or the fingers closed on the handle and slid off it as the hand went on, the drawer not
                # moving at all: seen far out, 13.3 cm open: a second pull cost 240 of 520 steps and moved it 0 cm)
                # (v2: or the fingers closed on the handle and the hand could not move it: pulled against the stop, the
                # handle then slips out of the fingers - seen: 21 mm at the grip, the hand 0.8 cm on, 2 mm at the end)
                # v2 (general): a drawer standing partly open that a pull holding its handle did not move (or two pulls
                # did not move) is at its stop: as open as it gets (seen: 12.8 cm open, pulled three times more for
                # nothing, 300 of the task's 520 steps, and no steps were left to shut it)
                self.log(f"  open {name}: the pull did not move it: at its stop ({pre + moved:.3f} out)")
                break
        e.P = e.P + d3 * moved
        e.opened = pre + moved
        e.normal = n
        e.handle_bar = bar0 + d3 * moved
        if pre + moved < 0.10:
            raise SkillError(f"could not open {name} (moved {moved:.3f})")

    def _open_low(self, name, e, c, n, face, bar, low, pre=0.0):
        """Open a drawer whose handle sits too low to pinch: closed fingertips pressed on the bar's top (just behind
        its middle, where the tip catches the bar's back edge), dragged straight out; checked with the cameras."""
        arm = self.arm
        d3 = np.array([n[0], n[1], 0.0])
        top = float(np.percentile(bar[:, 2], 95))
        pitch = np.radians(float(os.environ.get("K9D_LOWOPEN_PITCH", "45")))
        dn = float(os.environ.get("K9D_LOWOPEN_DN", "-0.008"))
        dz = float(os.environ.get("K9D_LOWOPEN_DZ", "0.03"))
        R = self._pitched_R(n, pitch)
        T = R @ np.diag([-1.0, -1.0, 1.0])
        if abs((np.arctan2(T[1, 0], T[0, 0]) - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) < abs((np.arctan2(R[1, 0], R[0, 0]) - arm.yaw() + np.pi) % (2 * np.pi) - np.pi):
            R = T
        if os.environ.get("K9D_LOWOPEN_IK", "1") != "0":
            # v2 (general): of the two ways the hand can be turned about its own axis, the one the arm reaches with its
            # wrist off its stop (seen: the nearer-yaw way put joint 7 at its stop; pressing down stalled 4 cm short
            # for 90 steps, then the drag stalled: 0 of 300 steps useful)
            pp = c + d3 * dn
            R = self._side_best(R, np.array([pp[0], pp[1], top - dz]))
        yaw = arm.best_yaw(float(np.arctan2(n[1], n[0])) + np.pi / 2)
        self.log(f"  drawer {name}: handle only {low * 100:.1f} cm above the table: pressing on it and dragging it out")
        bar0 = bar.copy()
        moved = 0.0
        for attempt in range(3):
            arm.set_grip(True, 4)
            p = c + d3 * (moved + dn)
            if attempt == 0:
                self.transit(p[:2] + d3[:2] * 0.06, top + 0.08, yaw, exclude=(name,))
                if os.environ.get("K9D_LOWOPEN_IK", "1") != "0":
                    # (asked again here: the joints are now as they will be when the hand turns)
                    R = self._side_best(R, np.array([p[0], p[1], top - dz]))
                if os.environ.get("K9D_LOWOPEN_TURN_FIRST", "1") != "0":
                    # v2 (general): turn the hand to the pressing pose up here, clear of the cabinet, before going down
                    # (turning it on the way down, the wrist's half turn swept the hand 6 cm aside and 5 cm low)
                    cur = arm.pos()
                    arm.goto([cur[0], cur[1], max(cur[2], top + 0.08)], R=R, tol=0.02, max_n=25, rtol=0.1)
                arm.goto([p[0] + d3[0] * 0.04, p[1] + d3[1] * 0.04, top + 0.05], R=R, tol=0.01, max_n=40, rtol=0.08)
            else:                              # the hand is right there: back over the handle where it is now
                cur = arm.pos()
                arm.goto([cur[0], cur[1], top + 0.03], R=R, tol=0.008, max_n=10, rtol=0.08)
            arm.goto([p[0], p[1], top + 0.02], R=R, tol=0.006, max_n=30, vmax=0.5, rtol=0.08)
            arm.goto([p[0], p[1], top - dz], R=R, tol=0.004, max_n=20, vmax=0.3, rtol=0.08)
            z_on = arm.pos()[2]
            self.log(f"    open low: pressing at z {z_on:.3f} (bar top {top:.3f}) t={arm.t}")
            stalled = 0
            for k in range(1, 11):             # drag out in short steps, keeping the press
                q = c + d3 * (moved + dn + 0.022 * k)
                a0 = float(arm.pos()[:2] @ d3[:2])
                arm.goto([q[0], q[1], top - dz], R=R, tol=0.006, max_n=8, vmax=float(os.environ.get("K9D_LOWOPEN_V", "0.5")), rtol=0.1)
                # v2 (general): the drawer is at its stop when the hand no longer advances: stop dragging (ten moves
                # against a stopped drawer cost 60-80 steps; a long task then had none left to shut it again)
                stalled = stalled + 1 if float(arm.pos()[:2] @ d3[:2]) - a0 < 0.004 else 0
                if stalled >= 2 and k >= 3 and os.environ.get("K9D_LOWOPEN_STOP", "0") != "0":
                    break
            cur = arm.pos()
            arm.goto(cur + np.array([0, 0, 0.03]), R=R, tol=0.015, max_n=8)
            self.refresh()
            moved = self.handle_shift(bar0, n)
            self.log(f"  open {name}: handle now {pre + moved:.3f} out (low-handle drag {attempt + 1})")
            if pre + moved > 0.15 or arm.max_steps - arm.t < 70 or (pre and attempt >= 0):   # open past 14 cm
                break
        cur = arm.pos()
        arm.goto(self.up_from(cur + d3 * 0.03, 0.05), R=R, tol=0.015, max_n=12)
        e.P = e.P + d3 * moved
        e.opened = pre + moved
        e.normal = n
        e.handle_bar = bar0 + d3 * moved
        if pre + moved < 0.10:
            raise SkillError(f"could not open {name} (moved {moved:.3f})")

    def too_tall_for(self, name, drawer):
        """version 2: would the thing, standing in the open drawer, hit the cabinet's frame when the drawer shuts?
        (Its top above the drawer's front edge.) Returns how far it sticks up (m), or 0."""
        if name not in self.ent or drawer not in self.ent or "drawer" not in self.ent[drawer].kind.lower():
            return 0.0
        P = self.ent[name].P
        if len(P) < 10:
            return 0.0
        c, n, face, vertical, bar = self.drawer_geom(drawer)
        lim = float(np.percentile(bar[:, 2], 95)) + float(os.environ.get("K9D_DRAWER_HEADROOM", "0.025"))
        top = float(np.percentile(P[:, 2], 98))
        pa = getattr(self, "_placed_at", None)
        if pa and pa["name"] == name:
            top = pa["surf"] + self._own_height(name, pa["height"], pa.get("laid", False))
        over = top - lim
        return over if over > float(os.environ.get("K9D_TALL_MARGIN", "0.01")) else 0.0   # v2: only when clearly too tall

    def _own_height(self, name, h, laid=False):
        """v2: a height measured while held is capped by the thing's own height as it stood on the table (the view
        under the hand can merge it with what it is put into); a thing just laid down lies about as high as it was
        wide (the held model does not follow the hand's tipping)."""
        sd = getattr(self, "_stand_dims", {}).get(name)
        if sd is not None and os.environ.get("K9D_HANG_SIZE", "1") != "0":
            return min(float(h), (min(sd[0], sd[1]) + 0.01) if laid else (sd[0] + 0.005))
        return float(h)

    def tip_over(self, name, drawer):
        """version 2: a tall thing standing in an open drawer (a bottle) is pushed over near its top, across the
        drawer (the drawer's long way), so that it lies in it and the drawer can shut. Checked with the cameras."""
        from vskills import footprint_centre
        arm = self.arm
        e = self.ent[name]
        c, n, face, vertical, bar = self.drawer_geom(drawer)
        t = np.array([-n[1], n[0]])
        ctr, half, floor, Q = self.drawer_inside(drawer)
        P = e.P
        ce = footprint_centre(P, e.kind) if len(P) >= 10 else P[:, :2].mean(0)
        top = float(np.percentile(P[:, 2], 98))
        pa = getattr(self, "_placed_at", None)
        if pa and pa["name"] == name:
            # where it was just let go, and its own height (the cloud right after may merge it with the cabinet)
            ce, top = pa["xy"], pa["surf"] + self._own_height(name, pa["height"], pa.get("laid", False))
        # push toward the side with more room in the drawer
        lat = float((ce - ctr) @ t)
        u = -t if lat > 0 else t
        u3 = np.array([u[0], u[1], 0.0])
        r = float(np.percentile(np.abs((P[:, :2] - ce) @ u), 95))
        zp = top - float(os.environ.get("K9D_TIP_BELOW_TOP", "0.03"))
        # the fingers' travel (the hand's 20 cm long side) along the push: across the drawer, clear of the cabinet's face
        yaw = arm.best_yaw(float(np.arctan2(u[1], u[0])))
        self.log(f"  {name} stands {(top - floor) * 100:.0f} cm tall in {drawer}: pushing it over to lie in it")
        arm.set_grip(True, 4)
        start = np.array([ce[0], ce[1], zp]) - u3 * (r + 0.035)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], max(cur[2], top + 0.05)], yaw=yaw, tol=0.02, max_n=15, rtol=0.3)
        arm.goto([start[0], start[1], top + 0.05], yaw=yaw, tol=0.01, max_n=30, rtol=0.1)
        arm.goto(start, yaw=yaw, tol=0.008, max_n=25, vmax=0.5, rtol=0.1)
        for k in range(1, 5):
            q = start + u3 * (0.03 * k)
            arm.goto(q, yaw=yaw, tol=0.008, max_n=10, vmax=0.4, rtol=0.1)
        arm.hold(6)
        cur = arm.pos()
        arm.goto(self.up_from(cur, max(0.0, top + 0.06 - cur[2])), yaw=yaw, tol=0.02, max_n=20, rtol=0.3)
        self.refresh(moved=(name,))
        self.relocate(name, search=0.2)
        self._placed_at = None
        left = self.too_tall_for(name, drawer)
        P = self.ent[name].P
        self.log(f"  {name} after the push: top {float(np.percentile(P[:, 2], 98)) if len(P) else 0:.3f}, sticks up {left * 100:.1f} cm")
        return left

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
        if "drawer" in e.kind.lower() and getattr(e, "opened", None) is None:
            self.front_look(name)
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
        # where the handle really is now (cameras): the drawer may have been pushed while things were put in it
        closed_bar = bar - d3 * float(np.median(bar[:, :2] @ n) - (face + 0.03))   # the bar as it sits when shut
        self.refresh()
        now = self.handle_shift(closed_bar, n)
        if now > 0.0:
            # v2 (general): the cameras' fit of the handle can come out short (seen: 14.0 cm seen, 16.5 known from the
            # pull; pushed to 15 cm it stopped 1.5 cm short of shut, the check read it as shut, the task failed). Push
            # at least to within 1 cm of what is known; a push past the stop just stalls there for a step or two
            mem_ = out
            out = max(now, mem_ - 0.01) if os.environ.get("K9D_CLOSE_MEM", "1") != "0" else now
        c = closed_bar.mean(0) + d3 * out
        self.log(f"  close {name}: the cameras see the handle {now:.3f} out; pushing for {out:.3f}")
        zp = c[2] + 0.004
        for attempt in range(3):
            start = c + d3 * 0.05
            self.transit(start[:2], zp + 0.06, yaw, exclude=(name,))
            arm.goto([start[0], start[1], zp + 0.06], R=R, tol=0.01, max_n=40, rtol=0.08)
            arm.goto([start[0], start[1], zp], R=R, tol=0.006, max_n=40, vmax=0.6, rtol=0.08)
            p0 = arm.pos()
            # (v2: 2.5 cm past where it should be shut, was 1: where 'shut' is comes from the cabinet's face as the
            # cameras fit it, and a push to it stopped 1.5 cm short of shut, seen; past the stop the hand just stalls)
            tgt = c - d3 * (out + float(os.environ.get("K9D_CLOSE_OVER", "0.025")))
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
            # check with the cameras that it is really shut; push again (a little lower) if it still stands out
            self.refresh()
            left = self.handle_shift(closed_bar, n)
            self.log(f"  close {name}: the cameras now see the handle {left:.3f} out")
            if left < float(os.environ.get("K9D_CLOSE_LEFT", "0.004")) or arm.max_steps - arm.t < 60:
                out = left
                break
            self.log(f"  close {name}: still {left:.3f} out, pushing again")
            if os.environ.get("K9D_JAM_CLEAR", "1") != "0" and not getattr(self, "_jam_tried", False):
                self._jam_tried = True
                self.clear_drawer_jam(name, closed_bar, n, face, left)
            out = left
            c = closed_bar.mean(0) + d3 * out
            zp -= 0.008
        cur = arm.pos()
        arm.goto(cur, yaw=yaw, tol=0.03, rtol=0.1, max_n=20)
        arm.set_grip(False, 3)
        e.P = closed_bar + d3 * out if len(e.P) == len(closed_bar) else e.P - d3 * max(0.0, float(np.median(e.P[:, :2] @ n)) - float(np.median(closed_bar[:, :2] @ n)) - out)
        e.opened = out
        e.handle_bar = closed_bar + d3 * out
        self.refresh()

    def clear_drawer_jam(self, name, closed_bar, n, face, left):
        """version 2: the drawer stopped partly open. Whatever sticks up out of it above its front edge (a bowl that
        landed on its rim, a tipped bottle) hits the cabinet's frame: press it down flat with the closed fingers,
        from above its highest point, then let the next push close the drawer."""
        arm = self.arm
        d3 = np.array([n[0], n[1], 0.0])
        t = np.array([-n[1], n[0]])
        top_edge = float(np.percentile(closed_bar[:, 2], 95)) + 0.015
        handle_along = float(np.median(closed_bar[:, :2] @ n)) + left
        S = self.S
        along = S[:, :2] @ n
        lat = (S[:, :2] - closed_bar.mean(0)[:2]) @ t
        # what was put in this drawer (the cabinet's own front, with the handles above, is not a jam)
        obj = getattr(self, "_in_drawer", {}).get(name)
        Q = np.zeros((0, 3))
        if obj in self.ent:
            self.relocate(obj, search=0.2)
            P = self.ent[obj].P
            Q = P[(P[:, 2] > top_edge) & ((P[:, :2] @ n) > face + 0.01)]
        if len(Q) < 8:
            self.log(f"  close {name}: nothing of {obj} seen sticking up out of it")
            return False
        hp = Q[np.argmax(Q[:, 2])]
        floor = float(np.percentile(S[(along > face) & (along < handle_along - 0.03) & (np.abs(lat) < 0.12), 2], 10)) if np.any(
            (along > face) & (along < handle_along - 0.03) & (np.abs(lat) < 0.12)) else top_edge - 0.06
        self.log(f"  close {name}: {len(Q)} points stick up out of it, highest at ({hp[0]:.3f},{hp[1]:.3f},{hp[2]:.3f}): pressing it down")
        yaw = arm.best_yaw(float(np.arctan2(t[1], t[0])))      # the hand's long side across the drawer
        arm.set_grip(True, 3)
        p = hp + d3 * 0.01                                     # a little toward the front: it falls into the drawer
        self.transit(p[:2], hp[2] + 0.06, yaw, exclude=(name,))
        arm.goto([p[0], p[1], floor + float(os.environ.get("K9D_JAM_PRESS", "0.035"))], yaw=yaw, tol=0.008, max_n=30, vmax=0.4, rtol=0.1)
        arm.hold(4)
        cur = arm.pos()
        arm.goto(self.up_from(cur, 0.08), yaw=yaw, tol=0.02, max_n=15, rtol=0.3)
        self.refresh()
        return True

    def handle_track(self, name):
        """v2 (general): a drawer can be moved by other things than the robot's own pull or push (lifting something
        out of it dragged one 14 cm in, seen; the spot computed from where it had been opened then lay over its front
        wall). Find its handle again in the newest view, slid either way along the drawer's direction."""
        e = self.ent[name]
        hb = getattr(e, "handle_bar", None)
        if hb is None or getattr(e, "normal", None) is None or not len(self.S):
            return
        n = e.normal
        d3 = np.array([n[0], n[1], 0.0])
        lo, hi = hb.min(0) - 0.03, hb.max(0) + 0.03
        span = np.abs(d3) * 0.32
        W = self.S[np.all(self.S > lo - span, axis=1) & np.all(self.S < hi + span, axis=1)]
        if len(W) < 10:
            return
        tree = cKDTree(W)
        best = (0, 0.0)
        for sft in np.arange(-0.30, 0.25 + 1e-9, 0.005):
            d, _ = tree.query(hb + d3 * sft, k=1, distance_upper_bound=0.006)
            k = int(np.isfinite(d).sum())
            if k > best[0] or (k == best[0] and abs(sft) < abs(best[1])):
                best = (k, float(sft))
        k0 = int(np.isfinite(tree.query(hb, k=1, distance_upper_bound=0.006)[0]).sum())
        if os.environ.get("K9D_DEBUG_TRACK"):
            print(f"   TRACK {name}: bar {len(hb)} pts, W {len(W)}, best shift {best[1]:+.3f} fits {best[0]}, at 0 fits {k0}", flush=True)
        if abs(best[1]) > 0.015 and best[0] >= max(0.5 * len(hb), 1.5 * k0):
            self.log(f"  drawer {name}: its handle is now {100 * best[1]:+.1f} cm along its way from where it was last moved to")
            e.handle_bar = hb + d3 * best[1]
            if getattr(e, "opened", None) is not None:
                e.opened = float(e.opened) + best[1]

    def drawer_inside(self, name):
        """Centre, half extents and floor height of the open part of a drawer (in front of the cabinet face)."""
        if os.environ.get("K9D_HANDLE_TRACK", "1") != "0":
            self.handle_track(name)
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
        if os.environ.get("K9D_DUMP_DRAWER"):
            np.savez(os.environ["K9D_DUMP_DRAWER"], Q=Q, n=n, face=face, inner=inner, floor=floor, c=c, S=S)
        if os.environ.get("K9D_DRAWER_FLOOR_EXTENT", "1") != "0" and len(Q) > 20:
            # v2 (general): a drawer pulled out farther than it is deep leaves a gap between its back wall and the
            # cabinet's face: the open part is where its floor is seen, not all the way to the face (seen: a bowl put
            # over the back wall, set down tilted on it, and the drawer then could not be shut)
            fl = Q[(Q[:, 2] > floor - 0.004) & (Q[:, 2] < floor + 0.010)]
            if len(fl) > 30:
                al = fl[:, :2] @ n
                lo_, hi_ = max(face, float(np.percentile(al, 3))), min(inner, float(np.percentile(al, 97)))
                if hi_ - lo_ > 0.06 and abs((lo_ + hi_) / 2 - mid_along) > 0.01:
                    self.log(f"  drawer inside: its floor is seen from {lo_:.3f} to {hi_:.3f} along it (not from the face "
                             f"{face:.3f}): the middle of that")
                    mid_along = (lo_ + hi_) / 2
        ctr = n * mid_along + t * float(c[:2] @ t)        # drawers are centred on their handle
        half_along = 0.008
        half_lat = 0.02
        half = np.abs(n) * half_along + np.abs(t) * half_lat
        self.log(f"  drawer inside: face {face:.3f} handle {float(c[:2] @ n):.3f} centre ({ctr[0]:.3f},{ctr[1]:.3f}) floor {floor:.3f} n=({n[0]:.2f},{n[1]:.2f})")
        return ctr, half, floor, Q

    def _drawer_band(self, dname, c, n, face):
        """Half the width a drawer sweeps when it opens (plus 2.5 cm): the cabinet's front at the handle's height, as
        far out to either side of the handle as it is seen; 16 cm at most (also when it cannot be seen)."""
        t = np.array([-n[1], n[0]])
        band = 0.16
        cab = group_of(self.S, self.ent[dname].P, box=0.4)
        if len(cab):
            q = cab[np.abs(cab[:, 2] - c[2]) < 0.04]
            q = q[np.abs(q[:, :2] @ n - face) < 0.05]
            if len(q) > 30:
                lq = (q[:, :2] - c[:2]) @ t
                band = min(0.16, max(abs(float(np.percentile(lq, 2))), abs(float(np.percentile(lq, 98)))) + 0.025)
        return band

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
        band = self._drawer_band(dname, c, n, face)
        # v2: out to where the open drawer's front really ends (pulled ~15.5 cm, handle 2.6 cm, +4 mm), not 23 cm: a bowl
        # standing just beyond it is not covered from above (it is picked from its far side) and the push aside cost
        # 50-60 of a short task's 300 steps
        zone = float(os.environ.get("K9D_ASIDE_ZONE", "0.19"))
        under = (along > face - 0.01) & (along < face + zone) & (np.abs(lat) < band) & (P[:, 2] < c[2] - 0.02)
        return bool(under.mean() > 0.05)       # (it will be covered from above by the open drawer: it is moved aside)

    def _next_pick_yaw(self, dname):
        """v2 (general): the heading the pick of what goes into drawer dname will want (its grasp planned as the pick
        will plan it, with the open drawer's box among what the hand keeps clear of: the cameras have not looked again
        yet). None when nothing is to go in, or no clean grasp is found."""
        names = [nm for nm in getattr(self, "_open_for", {}).get(dname, ()) if nm in self.ent and len(self.ent[nm].P) > 10]
        if not names or self.held:
            return None
        oname = names[0]
        keep = {k: list(v) for k, v in getattr(self, "_pick_avoid", {}).items()}
        self._pao_last = None
        try:
            ok = self.pickable_after_open(dname, oname, quiet=True)
            st = self._pao_last
            if not ok or st is None:
                return None
            g = st["g"]
            if st["nh"] != 0 and st["hits"]:
                from vskills import plan_grasp_v
                g = plan_grasp_v(self.ent[oname].P, self.ent[oname].kind, st["S2"], self.base_xy, avoid=st["hits"],
                                 table_z=self.table_z)
            return float(g["yaw"])
        except Exception:
            return None
        finally:
            self._pick_avoid = keep

    def pickable_after_open(self, dname, oname, shift=None, quiet=False):
        """v2 (general): will oname still be picked cleanly once drawer dname stands open over part of it? The open
        drawer's box (face out to its pulled front and handle, its width, from under its floor to above its handle) is
        added to what the grasp planner must keep the hand clear of; if a grasp with the hand's whole column clear of
        everything exists and nothing of oname reaches up into that box, it need not be moved first. (Seen: a bowl
        partly under the top drawer pushed 15 cm aside first - 65 of the task's 300 steps - though its far rim was free.)"""
        if os.environ.get("K9D_PICK_UNDER", "1") == "0":
            return False
        try:
            from vskills import plan_grasp_v
            from skills import gripper_hits
        except Exception:
            return False
        c, n, face, vertical, bar = self.drawer_geom(dname)
        t = np.array([-n[1], n[0]])
        P = self.ent[oname].P
        if shift is not None:                    # (asked for where it would lie after a push)
            P = P + np.array([float(shift[0]), float(shift[1]), 0.0])
        band = 0.16
        cab = group_of(self.S, self.ent[dname].P, box=0.4)
        if len(cab):
            q = cab[np.abs(cab[:, 2] - c[2]) < 0.04]
            q = q[np.abs(q[:, :2] @ n - face) < 0.05]
            if len(q) > 30:
                lq = (q[:, :2] - c[:2]) @ t
                band = min(0.16, max(abs(float(np.percentile(lq, 2))), abs(float(np.percentile(lq, 98)))) + 0.025)
        reach_out = float(os.environ.get("K9D_OPEN_REACH", "0.16")) + 0.035     # pulled out, plus front board and handle
        zlo, zhi = float(c[2]) - 0.075, float(c[2]) + 0.05
        along = P[:, :2] @ n
        lat = (P[:, :2] - c[:2]) @ t
        inside = (along > face - 0.01) & (along < face + reach_out + 0.01) & (np.abs(lat) < band + 0.01) & (P[:, 2] > zlo - 0.01)
        if inside.any():
            return False                       # the drawer itself would run into it
        a_ = np.arange(face, face + reach_out + 1e-6, 0.012)
        l_ = np.arange(-band, band + 1e-6, 0.012)
        z_ = np.arange(zlo, zhi + 1e-6, 0.012)
        A, L, Z = np.meshgrid(a_, l_, z_, indexing="ij")
        xy = c[:2] + (A.ravel() - float(c[:2] @ n))[:, None] * n + L.ravel()[:, None] * t
        box = np.c_[xy, Z.ravel()]
        S_ = self.others(exclude=(oname,))
        S2 = np.vstack([S_, box]) if len(S_) else box
        try:
            g = plan_grasp_v(P, self.ent[oname].kind, S2, self.base_xy, table_z=self.table_z)
        except Exception:
            return False
        nh = int(gripper_hits(S2, g["p"], g["yaw"]))
        ok = nh == 0 and self.reach(g["p"][:2], g["p"][2]) < 0.74
        free_sides, hits_at = [], []
        if (not ok and g.get("kind") == "rim" and g.get("center") is not None
                and os.environ.get("K9D_PICK_UNDER_ALL", "1") != "0"):
            # v2 (general): the planner's first choice weighs other things too (nearness to the arm's side); any side
            # of a round rim will do. Every side, with the hand's whole column clear of the open drawer and the rest
            # (seen: the rim's near side blocked by the open drawer, its far half free; the bowl was pushed 14 cm aside
            # first - 70 of the task's 300 steps - and the task ran out of steps)
            hits_at = []
            for ang in np.linspace(0, 2 * np.pi, 24, endpoint=False):
                u_ = np.array([np.cos(ang), np.sin(ang)])
                gp_ = np.array([*(g["center"] + u_ * (g["R"] - 0.004)), g["p"][2]])
                nh_ = int(gripper_hits(S2, gp_, ang))
                if nh_ == 0 and self.reach(gp_[:2], gp_[2]) < 0.72 and float(np.linalg.norm(gp_[:2] - self.base_xy)) > 0.43:
                    free_sides.append(float(ang))
                else:
                    hits_at.append(float(ang))
            if len(free_sides) >= 2:
                ok = True
                if shift is None:
                    self._pick_avoid = getattr(self, "_pick_avoid", {})
                    self._pick_avoid[oname] = hits_at
        self._pao_last = dict(g=g, S2=S2, nh=nh, ok=ok, free=free_sides, hits=hits_at)
        if os.environ.get("K9D_DEBUG_UNDER") and g.get("kind") == "rim":
            self.log(f"    (dev) free rim sides with {dname} open{' after the push' if shift is not None else ''}: {len(free_sides)} at "
                     + ", ".join(f"{np.degrees(a):.0f}" for a in free_sides))
        if quiet:
            return ok
        self.log(f"  {oname} lies partly under where {dname} opens: grasp {g['kind']} at ({g['p'][0]:.3f},{g['p'][1]:.3f}) "
                 f"yaw {np.degrees(g['yaw']):.0f} with the drawer open: {nh} points in the hand's way"
                 + (f"; {len(free_sides)} of 24 sides of its rim stay clear - picked from one of those, not moved first"
                    if free_sides and ok else (" - picked from there, not moved first" if ok else "")))
        return ok

    def _aside_arm_hits(self, ctr, d, dist, r, P, O):
        """v2 (general, the robot's own model and the camera points): would the arm itself (forearm, wrist, hand) run
        into something standing near, with the hand low at the start or the end of a push along d? Seen: a bowl pushed
        straight out from a cabinet, the hand set down behind it, and the forearm, reaching back toward the base,
        knocked over a wine bottle standing there (the push then ran at a quarter of its speed: 46 steps)."""
        arm = self.arm
        if os.environ.get("K9D_ASIDE_ARM", "1") == "0" or not len(O):
            return 0
        z = self.table_z + float(np.clip(0.45 * float(np.ptp(P[:, 2])), 0.022, 0.05))
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        lim = int(os.environ.get("K9D_ASIDE_ARM_N", "30"))
        worst = 0
        hs = []
        for f_ in (0.0, 0.12, 0.3, 0.6, 1.0):          # along the whole push: the forearm sweeps with the hand
            q_xy = ctr - d * (r + 0.03) + d * dist * f_
            p = np.array([q_xy[0], q_xy[1], z])
            near = O[(np.linalg.norm(O[:, :2] - p[:2], axis=1) < 0.45) & (O[:, 2] > p[2] + 0.03)]
            if len(near) < 5:
                continue
            try:
                res = arm.ik(p, rdown(yaw))
            except Exception:
                continue
            if res[0] < 0.01 and res[1] < 0.08:
                h_ = arm.arm_hits(res[3], near)
                hs.append(h_)
                worst = max(worst, h_)
        if os.environ.get("K9D_DEBUG_ASIDE"):
            self.log(f"    (aside) d ({d[0]:.2f},{d[1]:.2f}) arm hits along the push {hs}")
        return worst if worst >= lim else 0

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
        band_ = 0.16
        if os.environ.get("K9D_ASIDE_BAND", "1") != "0":
            # v2 (general): sideways only as far as this drawer is wide (was: as far as the widest drawer, 16 cm either
            # side: a bowl beside a 16 cm wide drawer was pushed 15 cm where 10 clear it; a short task has no steps
            # to spare, and the thing then lies nearer its way into the drawer)
            band_ = self._drawer_band(dname, c, n, face)
        cands = [(t * side, band_ + r + 0.02 - side * lat0) for side in (1.0, -1.0)]
        if os.environ.get("K9D_ASIDE_OUT", "1") != "0":
            # v2 (general): or straight out, away from the cabinet, just past where the open drawer will reach (seen: a
            # bowl with 1 cm of its rim inside that zone pushed 33 cm sideways to the far edge of the arm's reach,
            # where it could not then be picked; 2 cm straight out cleared it)
            nn = np.array([n[0], n[1]])
            out_d = float(face + 0.23 + 0.012 - float(np.min(P[:, :2] @ nn)))
            if 0.0 < out_d < 0.16:
                cands.append((nn, max(out_d, 0.02)))
        out_extra = float(os.environ.get("K9D_ASIDE_OUT_COST", "0.10"))
        for ci, (d, dist) in enumerate(cands):
            end = ctr + d * dist
            reach = np.linalg.norm(end - self.base_xy)
            O = self.others(exclude=(oname, dname))
            O = O[O[:, 2] > self.table_z + 0.006]
            seg = np.linspace(0.0, 1.0, 12)[:, None] * (end - ctr) + ctr
            blocked = len(O) and np.min(np.linalg.norm(O[:, None, :2] - seg[None], axis=2)) < r + 0.01
            # v2: not toward the arm's base either (a thing left that close is slow to pick: the arm must first
            # move it out to an easy reach, ~25 steps that a short task does not have)
            near = (os.environ.get("K9D_ASIDE_NEAR", "1") != "0"
                    and float(np.linalg.norm(end - self.base_xy)) < float(os.environ.get("K9D_ASIDE_NEAR_R", "0.47")))
            # (a long push is itself a risk: the thing can slip past the fingers or tip; ending near the base costs a
            # slower pick. Weighed as 15 cm of push; v2: plus how much nearer than 0.47 m it ends, so that where all
            # of the table there is near, it is not pushed nearer still - seen: a bowl pushed to 0.34 m, then picked
            # with the elbow folded tight, swung in the fingers)
            near_c = 0.15 * near
            if os.environ.get("K9D_ASIDE_GRADED", "0") != "0":
                near_c += max(0.0, float(os.environ.get("K9D_ASIDE_NEAR_R", "0.47")) - float(np.linalg.norm(end - self.base_xy)))
            # (straight out: the hand must first get in between the thing and the cabinet, a longer way round and a
            # slower push (seen: 107 steps against 59 sideways): only when the sideways ways are blocked or far)
            arm_n = self._aside_arm_hits(ctr, d, dist, r, P, O)
            if arm_n:
                self.log(f"  {oname}: pushing it {'sideways' if ci < 2 else 'straight out'} ({d[0]:.2f},{d[1]:.2f}) the arm "
                         f"would run into something ({arm_n} points)")
            if os.environ.get("K9D_ASIDE_START", "1") != "0":
                # v2 (general): the hand must get down to push height at the start, behind the thing. Straight out from
                # a cabinet that start lies between the thing and the cabinet's front - drawers and handles included
                # (the drawer's own points are left out of the checks above): with less room than the hand needs, it
                # stopped 15 cm up on a handle and pushed the air (seen: the bowl moved 0.7 cm, 50 steps lost)
                zp_ = self.table_z + float(np.clip(0.45 * float(np.ptp(P[:, 2])), 0.022, 0.05))
                st_ = ctr - d * (r + 0.03)
                Oa = self.others(exclude=(oname,))
                if len(Oa):
                    rel_ = Oa[:, :2] - st_
                    up_ = np.array([-d[1], d[0]])
                    nbox = int(np.sum((np.abs(rel_ @ d) < 0.03) & (np.abs(rel_ @ up_) < 0.10)
                                      & (Oa[:, 2] > zp_ - 0.005) & (Oa[:, 2] < zp_ + 0.20)))
                    if nbox >= int(os.environ.get("K9D_ASIDE_START_N", "10")):
                        self.log(f"  {oname}: the push ({d[0]:.2f},{d[1]:.2f}) would start where the hand has no room to get "
                                 f"down ({nbox} points there)")
                        arm_n = max(arm_n, nbox)
            if any(float(np.asarray(b_) @ np.asarray(d)) > 0.94 for b_ in getattr(self, "_aside_bad", [])):
                arm_n = max(arm_n, 999)               # that way the hand could not get down (see below)
            # (a way where the thing itself passes near something AND the arm runs into something is the worst)
            key = (int(bool(blocked)) + int(arm_n > 0), reach > float(os.environ.get("K9D_ASIDE_FAR", "0.74")),
                   dist + near_c + (out_extra if ci >= 2 else 0.0))
            if best is None or key < best[0]:
                best = (key, d, dist)
        _, d, dist = best
        if os.environ.get("K9D_ASIDE_MIN", "1") != "0" and hasattr(self, "pickable_after_open") and dist > 0.07:
            # v2 (general): only as far as it must go for its rim to be gripped from some side with the drawer open
            # (seen: a big bowl pushed 14 cm toward the arm's base - 26 steps of pushing, then a pick near the base with
            # the arm folded - in a 300-step task that ran out of steps 5-15 steps short), plus 3 cm for what the push
            # loses (the thing slides 80-90% of the hand's way)
            for s_ in np.arange(0.04, dist - 0.029, 0.02):
                if self.pickable_after_open(dname, oname, shift=d * s_, quiet=True):
                    self.log(f"  {oname}: {100 * s_:.0f} cm along already leaves its rim free to grip with {dname} open: "
                             f"pushing {100 * (s_ + 0.03):.0f} cm, not {100 * dist:.0f}")
                    dist = float(s_ + 0.03)
                    break
        self.log(f"  {oname} lies under {dname}'s path: sliding it {dist:.2f} m aside")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = self.table_z + 0.022
        if os.environ.get("K9D_PUSH_MID", "1") != "0":
            # v2 (general): push a thing at about half its height (not lower than before): fingers low on a rounded
            # bottom wedge under it - it rides up over them and stays (seen: a 7 cm bowl, the hand went 16 cm, the
            # bowl 0.7 cm); much higher would tip it
            z = self.table_z + float(np.clip(0.45 * float(np.ptp(P[:, 2])), 0.022, 0.05)) + getattr(self, "_aside_dz", 0.0)
        start = ctr - d * (r + 0.03)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(oname,))
        zs = max(top + 0.05, z + 0.04)
        zs2 = max(zs, min(cur[2], zs + 0.1))
        z_over = max(z + 0.02, float(P[:, 2].max()) + 0.03)     # just above the object's top, beside it
        fast = self.fast()
        # v2 (general, option): if the slanted way down to just above push height is blocked only at its very end (the
        # object's own rim beside the push's start), a slanted way down to a little higher, then straight down the rest
        # (the long way over and then 8 cm straight down took 33 steps of a 300-step drawer task, seen)
        dzs = (0.02, 0.035, 0.05) if os.environ.get("K9D_ASIDE_SLANT", "1") != "0" else (0.02,)
        dz_ok = next((dz_ for dz_ in dzs if (fast or os.environ.get("K9D_ASIDE_DIRECT", "1") != "0")
                      and self._line_clear(cur[:2], cur[2], start, z + dz_, 0.012, 0.03, ())), None)
        if dz_ok is not None:
            # (v2: by default too: the hand went the long way over to the push's start, 53 steps of a 300-step task)
            arm.goto([start[0], start[1], z + dz_ok], yaw=yaw, tol=0.012, max_n=60, rtol=0.2)   # v2: straight down beside it
        elif self._line_clear(cur[:2], cur[2], start, z_over, 0.03, 0.05, (oname,)):
            arm.goto([start[0], start[1], z_over], yaw=yaw, tol=0.015, max_n=50, rtol=0.2)     # straight there
        else:
            arm.goto([start[0], start[1], zs2], yaw=yaw, tol=0.03, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.008, max_n=30, vmax=0.8)
        if (os.environ.get("K9D_ASIDE_DOWN_CHECK", "1") != "0" and arm.pos()[2] > z + 0.02
                and not getattr(self, "_aside_retry", False)):
            # v2 (general): it could not get down to push height here (something in the way): no push through the air
            # (seen: 15 cm up, the bowl moved 0.7 cm). Up again, and that way is not tried again
            self.log(f"    slide: the hand stopped {100 * (arm.pos()[2] - z):.0f} cm above push height: not pushing from here")
            self._aside_bad = getattr(self, "_aside_bad", []) + [np.array(d, float)]
            cur = arm.pos()
            arm.goto([cur[0], cur[1], cur[2] + 0.04], yaw=yaw, tol=0.02, max_n=10)
            arm.set_grip(False, 3)
            self._aside_retry = True
            try:
                if self.sweep_blocked(dname, oname):
                    self.set_aside(oname, dname)
            finally:
                self._aside_retry = False
            return
        self.log(f"    slide: at start t={arm.t}")
        p0 = arm.pos()
        endp = start + d * (dist + 0.005)
        # v2: pushed at 0.9 (was 0.7 unless the dev "fast" switch): a bowl pushed aside before a drawer is opened
        # resists, and the slower hand made 0.2 cm a step, 50 steps for 10 cm (seen); at 0.9 the same push took 23 steps
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.008, max_n=50,
                 vmax=0.9 if fast else float(os.environ.get("K9D_ASIDE_VMAX", "0.9")))
        moved = float((arm.pos() - p0)[:2] @ d)
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.02, cur[1] - d[1] * 0.02, cur[2] + 0.05], yaw=yaw, tol=0.02, max_n=12)
        arm.set_grip(False, 3)
        P_before = e.P.copy()
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(oname,))
        bt = None
        if os.environ.get("K9D_FOLLOW_PUSH", "1") != "0":
            bt = self.follow_push(oname, P_before, d, max(0.0, moved))
        self.log(f"    slide: done t={arm.t}")
        if (bt is not None and float(np.asarray(bt)[:2] @ d) < 0.4 * dist and not getattr(self, "_aside_retry", False)
                and os.environ.get("K9D_ASIDE_AGAIN", "1") != "0" and arm.max_steps - arm.t > 150):
            # v2 (general): the cameras see it did not go along (the hand passed over or beside it): once more, a
            # little higher on it, from where it is now
            self.log(f"  {oname} did not go along with the push ({100 * float(np.asarray(bt)[:2] @ d):.1f} of {100 * dist:.0f} cm): once more, 1.2 cm higher on it")
            self._aside_retry, self._aside_dz = True, 0.012
            try:
                if self.sweep_blocked(dname, oname):
                    self.set_aside(oname, dname)
            finally:
                self._aside_retry, self._aside_dz = False, 0.0

    # ---------------------------------------------------------------- stove knob
    TURN_ON_DYAW = 1.0           # the knob turns on counter-clockwise seen from above (hand yaw +, radians)

    @staticmethod
    def _knob_axes(K):
        """The knob's top: its middle, the direction across its grip bar (the narrowest way), that width, its height."""
        top = K[K[:, 2] > K[:, 2].max() - 0.02]
        c = top[:, :2].mean(0)
        best = None
        for ang in np.linspace(0, np.pi, 36, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            w = np.ptp((top[:, :2] - c) @ u)
            if best is None or w < best[0]:
                best = (w, ang)
        return c, best[1], best[0], float(K[:, 2].max())

    def _knob_look(self, name, replace=False):
        """v2: the fixed camera can see only the front tip of the knob's grip bar (the stove hides the rest). Aim the
        hand camera from above at a point a little behind that tip (away from the fixed camera) and take the knob's
        tallest part there, the whole grip bar. replace=True keeps only this new view (to check a turn)."""
        import vinspect
        arm = self.arm
        K = self.ent[name].P
        zt = float(K[:, 2].max())
        top = K[K[:, 2] > zt - 0.015]
        c = top[:, :2].mean(0)
        import perceive as _pc
        cam = _pc._intrinsics(self.sim, "agentview", 256, 256)[1][:2, 3]       # the fixed camera's place (calibration)
        away = (c - cam) / (np.linalg.norm(c - cam) + 1e-9)
        tgt = np.r_[c + float(os.environ.get("K9D_KNOB_BEHIND", "0.03")) * away, zt - 0.01]
        R_rel, p_rel = vinspect.cam_rel(self.sim, arm)
        az = float(np.degrees(np.arctan2(away[1], away[0])))
        p, R = vinspect.look_pose(tgt, R_rel, p_rel, d=0.22, el=float(os.environ.get("K9D_KNOB_EL", "72")), az=az, drop=0.0)
        if os.environ.get("K9D_KNOB_FLIP", "0") != "0":
            # v2 (general): the knob sits in the middle of the picture, so the same look turned half round about the
            # camera's own axis sees it as well; of the two, the one nearer how the hand is turned now (seen: 149 deg
            # of turning on average, 25 steps of it with the hand already in place, waiting for the wrist).
            # DEV option, off: the hand then meets the knob turned the other way round and the turn that follows can run
            # out of wrist (stove tasks 18/20 vs 20/20, paired)
            Rc_ = R @ R_rel
            R2 = Rc_ @ np.diag([-1.0, -1.0, 1.0]) @ R_rel.T
            cpos_ = p + R @ p_rel
            p2 = cpos_ - R2 @ p_rel
            Rn = arm.rot()

            def ang_(Ra):
                return float(np.degrees(np.arccos(np.clip((np.trace(Ra.T @ Rn) - 1.0) / 2.0, -1.0, 1.0))))
            if ang_(R2) + 20.0 < ang_(R) and self.reach_ok(p2, R2, margin=0.05):
                self.log(f"  knob {name}: the look turned half round about the camera's axis ({ang_(R2):.0f} deg of "
                         f"turning instead of {ang_(R):.0f})")
                p, R = p2, R2
        cur = arm.pos()
        up = max(cur[2], p[2])
        arm.goto([cur[0], cur[1], up], R=arm.rot(), tol=0.02, max_n=30, rtol=0.25)
        arm.goto([p[0], p[1], up], R=R, tol=0.02, max_n=60, rtol=0.12)
        arm.goto(p, R=R, tol=0.01, max_n=40, rtol=0.05)
        sc = self.look(cams=("robot0_eye_in_hand",))
        Q = sc.P[(np.linalg.norm(sc.P[:, :2] - tgt[:2], axis=1) < 0.07) & (sc.P[:, 2] > zt - 0.012) & (sc.P[:, 2] < zt + 0.04)]
        if len(Q) < 15:
            self.log(f"  knob {name}: the close look found too little ({len(Q)} points)")
            self._knob_seen = False
            return K
        self._knob_seen = True
        # keep the piece connected to the knob's tallest point (not a neighbour of the same height)
        tree = cKDTree(Q)
        todo = [int(np.argmax(Q[:, 2]))]
        seen = set(todo)
        while todo:
            for j in tree.query_ball_point(Q[todo.pop()], 0.008):
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
        Q = Q[sorted(seen)]
        W = Q if replace else np.vstack([K, Q])
        self.log(f"  knob {name}: close look, grip bar {len(Q)} points, middle ({Q[:, 0].mean():.3f},{Q[:, 1].mean():.3f}), "
                 f"{np.ptp(Q[:, 0]) * 100:.1f} x {np.ptp(Q[:, 1]) * 100:.1f} cm")
        self.ent[name].P = W
        return W

    def turn(self, name, on=True):
        """v2: a close look with the hand camera finds the whole grip bar before grasping (the fixed camera may see only
        its tip), and when steps allow, a second look checks that the bar turned; if not, grasp and twist once more."""
        if self.held:
            raise SkillError("hands are full")
        arm = self.arm
        look = os.environ.get("K9D_KNOB_LOOK", "1") == "1"
        tries = int(os.environ.get("K9D_KNOB_TRIES", "2"))
        for attempt in range(tries):
            if look and attempt == 0:
                self._knob_look(name)
            c, ang, w, ztop = self._knob_axes(self.ent[name].P)
            zg = ztop - 0.01 - 0.004 * attempt
            yaw0 = arm.best_yaw(ang)
            # v2: a knob close to the robot's base can't be reached with the hand straight down (the elbow folds to its
            # stop). Tip the hand about the grip bar's long axis so the wrist stays away from the base; the fingers
            # still close across the bar.
            tip = 0.0
            to_base = self.base_xy - c
            if np.linalg.norm(to_base) < float(os.environ.get("K9D_KNOB_NEAR", "0.32")):
                u = np.array([np.cos(yaw0), np.sin(yaw0)])                  # the fingers close along this
                tip = np.radians(float(os.environ.get("K9D_KNOB_TIP", "35"))) * (1.0 if u @ to_base > 0 else -1.0)
                self.log(f"  knob {name}: near the base ({np.linalg.norm(to_base):.2f} m): hand tipped {np.degrees(tip):.0f} deg")
            arm.set_grip(False, 3)
            self.transit(c, zg + 0.06, yaw0, exclude=(name,))
            arm.tilt = tip
            try:
                arm.goto([c[0], c[1], zg + 0.04], yaw=yaw0, tol=0.008, max_n=40, rtol=0.06)
                arm.goto([c[0], c[1], zg], yaw=yaw0, tol=0.004, max_n=40, vmax=0.5, settle=2)
                arm.set_grip(True, 8)
                # (v2: 1.3 rad, was 1.0: the knob counts as on from 0.5 rad, and with the hand tipped near the arm's base
                # it lagged the hand - measured 30 deg after a 57 deg turn of the hand, and the stove stayed off, seen)
                dyaw_ = float(os.environ.get("K9D_KNOB_DYAW", "1.3"))
                dy = dyaw_ if on else -dyaw_
                yaw1 = arm.yaw() + dy if not tip else yaw0 + dy
                arm.goto([c[0], c[1], zg], yaw=yaw1, tol=0.006, max_n=30, rtol=0.03)
                arm.set_grip(False, 6)
                cur = arm.pos()
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=arm.yaw() if not tip else yaw1, tol=0.015, max_n=20)
            finally:
                arm.tilt = 0.0
            if not look or attempt + 1 >= tries or arm.max_steps - arm.t < 140:
                return
            K2 = self._knob_look(name, replace=True)
            if not getattr(self, "_knob_seen", True) and os.environ.get("K9D_KNOB_BLIND_OK", "1") != "0":
                # v2 (general): a check that saw nothing is no evidence that the turn failed. Twisting again costs ~170
                # steps (seen: the stove was on after the first twist, the hand camera then saw no knob, the re-grasp
                # left no time for the rest of the task)
                self.log(f"  knob {name}: the check could not see the knob: taking the turn as done")
                return
            c2, ang2, _, _ = self._knob_axes(K2)
            d = abs((ang2 - ang + np.pi / 2) % np.pi - np.pi / 2)
            self.log(f"  knob {name}: grip bar turned {np.degrees(d):.0f} deg")
            # (v2: 0.55 rad, was 0.35: the stove counts as on only from 0.5 rad, and the bar's angle as the hand camera
            # sees it is rough - 25 deg read, the stove still off, seen; a second twist is cheaper than a failed task)
            if d > float(os.environ.get("K9D_KNOB_OK", "0.55")):
                return
            self.log(f"  knob {name}: it did not turn: grasp it again, a little deeper")

    def turn_on(self, name):
        return self.turn(name, True)

    def turn_off(self, name):
        return self.turn(name, False)

    def close_door(self, name):
        raise SkillError("microwave doors are not supported yet")
