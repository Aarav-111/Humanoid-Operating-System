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


def circle_ransac(xy, rmin=0.02, rmax=0.08, tol=0.004, iters=150):
    """v2: the round part of a cross-section (a mug's wall at half height without its handle): RANSAC circle through
    the points, refitted on its inliers; None if no circle of that size holds a third of them."""
    if len(xy) < 12:
        return None
    rs = np.random.RandomState(2)
    best, bc, br = 0, None, None
    for _ in range(iters):
        i = rs.choice(len(xy), 3, replace=False)
        try:
            c, r = circle_fit(xy[i])
        except Exception:
            continue
        if not (rmin < r < rmax):
            continue
        n = int((np.abs(np.linalg.norm(xy - c, axis=1) - r) < tol).sum())
        if n > best:
            best, bc, br = n, c, r
    if bc is None or best < max(10, len(xy) // 3):
        return None
    inl = np.abs(np.linalg.norm(xy - bc, axis=1) - br) < 1.5 * tol
    c, r = circle_fit(xy[inl])
    return c if rmin < r < rmax else bc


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
    if os.environ.get("K9D_RING_TOP", "1") != "0" and len(P) >= 200:
        # v2 (general): its own top, not a few stray points above it. A plate with a bowl standing against it had
        # 20 of the bowl's points in its 1500 (1.3%), up to 1.2 cm above its rim: "its highest points" were the bowl's,
        # the circle through them lay 3-11 cm off the plate's middle and the bowl to be put on the plate was put on
        # the other bowl (seen). The top is the height that 2% of its points reach (a rim has far more than that)
        # (only when there are such stray points: its highest point more than 6 mm above that height. A clean rim
        # is read exactly as before - a plate's rim pinch missed when its circle moved by 2-3 mm)
        zs = np.sort(P[:, 2])
        hi2 = float(zs[-max(5, int(0.02 * len(zs)))])
        if hi - hi2 > 0.006:
            hi = hi2
            top = P[(P[:, 2] > hi - 0.012) & (P[:, 2] < hi + 0.004)]
        else:
            top = P[P[:, 2] > hi - 0.012]
    else:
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


def plate_edge_fit(P, c0, iters=4):
    """v2 (general): the middle of a round flat thing from the outer edge of its rim as seen, the circle's size taken
    from its widest seen extent. Works when only part of it is seen (the arm or what it holds hides the rest); the
    circle through the top layer then came out 2.5 cm off (seen), and a mug put there stood on the plate's rim.
    Ways in which only a cut edge (not the rim's outer edge) is seen are left out. None if too little rim is seen."""
    xy = P[:, :2]
    if len(xy) < 30:
        return None
    ws = []
    for a in np.linspace(0, np.pi, 36, endpoint=False):
        pr = xy @ np.array([np.cos(a), np.sin(a)])
        ws.append(np.percentile(pr, 99.5) - np.percentile(pr, 0.5))
    R = max(ws) / 2.0
    c = np.array(c0, float)
    bins = np.linspace(-np.pi, np.pi, 37)
    for _ in range(iters):
        ang = np.arctan2(xy[:, 1] - c[1], xy[:, 0] - c[0])
        rad = np.linalg.norm(xy - c, axis=1)
        edge = []
        for i in range(36):
            m = (ang >= bins[i]) & (ang < bins[i + 1])
            if m.sum() >= 3:
                rm = rad[m]
                if rm.max() < R - 0.010:
                    continue
                k = np.argsort(rm)[-max(1, int(m.sum()) // 10):]
                edge.append(xy[m][k].mean(0))
        if len(edge) < 6:
            return None
        E = np.array(edge)
        for _ in range(20):
            d = E - c
            r = np.linalg.norm(d, axis=1) + 1e-9
            dc = np.linalg.lstsq(-d / r[:, None], -(r - R), rcond=None)[0]
            c = c + dc
            if np.linalg.norm(dc) < 1e-5:
                break
    return c


def looks_like_bowl(P):
    """v2: a round open container (a bowl) by its shape alone: a level round rim 6-16 cm across, and inside it the
    points lie well below the rim (its hollow), not a flat or domed top."""
    if len(P) < 150:
        return False
    try:
        c, top = ring_center(P)
    except Exception:
        return False
    if len(top) < 20:
        return False
    r = np.linalg.norm(top[:, :2] - c, axis=1)
    R = float(np.percentile(r, 70))
    if not (0.03 <= R <= 0.08) or float(np.std(r)) > 0.25 * R:
        return False
    zt = float(np.percentile(top[:, 2], 50))
    inner = P[np.linalg.norm(P[:, :2] - c, axis=1) < 0.6 * R]
    if len(inner) < 15:
        return False
    hollow = float(np.mean(inner[:, 2] < zt - 0.015))
    # most of the rim's angles are seen (a ring, not one side of a box)
    ang = np.arctan2(top[:, 1] - c[1], top[:, 0] - c[0])
    cover = len(np.unique(np.floor((ang + np.pi) / (np.pi / 6)))) / 12.0
    return hollow > 0.6 and cover >= 0.5


def plan_grasp_v(P, kind, S, base_xy, insert_side=None, avoid=(), lower=False, table_z=None, cur_yaw=None):
    """Top-down grasp from perceived points P of the object (S: perceived points of everything else)."""
    if any(isinstance(a_, tuple) for a_ in avoid) and "plate" not in kind.lower() and "bowl" not in kind.lower():
        avoid = [a_[0] if isinstance(a_, tuple) else a_ for a_ in avoid]
    if os.environ.get("K9D_DUMP_GRASP"):                 # development: keep what a grasp was planned from
        k_ = len([f for f in os.listdir(os.path.dirname(os.environ["K9D_DUMP_GRASP"]))
                  if f.startswith(os.path.basename(os.environ["K9D_DUMP_GRASP"]))])
        np.savez(os.environ["K9D_DUMP_GRASP"] + f"_{k_}.npz", P=P, S=S, kind=kind)
    low = kind.lower()
    if (os.environ.get("K9D_KIND_BY_SHAPE", "1") != "0" and not any(k in low for k in ROUND)
            and any(k in low for k in ("other", "object", "book", "box")) and looks_like_bowl(P)):
        # v2 (general): the planner named it by the instruction's word ("BOOK = other_object") but what stands there is
        # a bowl (a stand-in object); a pinch across a bowl closes on nothing (seen twice). Grasp what it is
        low = "bowl"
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
        if (os.environ.get("K9D_RIM_ONLY", "1") != "0" and "plate" not in low and len(S)
                and hi[2] - lo[2] < 0.4 * R):
            # v2 (general): only the rim was taken for the thing (its body was left unassigned): the bottom is then
            # not where its points end. A round container's own floor is seen inside its rim: the lowest of what lies
            # there (seen: a bowl taken as its top 1 cm, the fingers closed above it, twice)
            ins = S[(np.linalg.norm(S[:, :2] - c, axis=1) < R - 0.01) & (S[:, 2] < lo[2] - 0.005) & (S[:, 2] > hi[2] - 0.14)]
            if len(ins) >= 10:
                zb = float(np.percentile(ins[:, 2], 5))
                lo = lo.copy()
                lo[2] = zb
                P = np.vstack([P, ins])
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else None
        up_dir, tilt_w = None, 0.0
        if os.environ.get("K9D_RIM_TILT", "1") != "0" and "plate" not in low and len(P) > 30:
            # v2 (general): a round container standing tilted (on something smaller than itself, seen: a bowl resting
            # on a ramekin, 21 deg). Its wall leans out from its own axis (a bowl's by ~15 deg); tilted, the wall on
            # the rim's HIGH side stands nearly upright (15 - 21 = -6 deg) and the one on its low side lies over
            # (36 deg). Level finger pads lie flat on an upright wall and hold; on a leaning wall they meet it at two
            # edges and it creeps out of the fingers (measured on upright bowls). The rim's own plane gives the tilt
            rim_ = P[P[:, 2] > hi[2] - 0.03]
            rim_ = rim_[np.abs(np.linalg.norm(rim_[:, :2] - c, axis=1) - R) < 0.012]
            if len(rim_) >= 12:
                # the highest point of the rim in each 30 deg sector, then a plane through those
                azr = np.arctan2(rim_[:, 1] - c[1], rim_[:, 0] - c[0])
                sec = np.floor((azr + np.pi) / (np.pi / 6)).astype(int)
                tops = np.array([rim_[sec == k_][np.argmax(rim_[sec == k_][:, 2])] for k_ in np.unique(sec)
                                 if np.sum(sec == k_) >= 2])
                if len(tops) >= 4 and np.ptp(np.arctan2(tops[:, 1] - c[1], tops[:, 0] - c[0])) > np.pi / 2:
                    A_ = np.c_[np.ones(len(tops)), tops[:, 0] - c[0], tops[:, 1] - c[1]]
                    coef, *_ = np.linalg.lstsq(A_, tops[:, 2], rcond=None)
                    grad = coef[1:]                              # rim height rises along grad
                    tilt = float(np.degrees(np.arctan(np.linalg.norm(grad))))
                    if tilt > 8.0:
                        up_dir = grad / (np.linalg.norm(grad) + 1e-12)
                        tilt_w = min(1.0, (tilt - 8.0) / 12.0)
        best, bscore = None, -1e9
        for ang in np.linspace(0, 2 * np.pi, 24, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            score = 2.0 * float(u @ ROBOT_SIDE)
            if cur_yaw is not None and os.environ.get("K9D_RIM_YAW_PREF", "0") != "0":
                # v2 (general): a round rim can be gripped from any side; the hand turns at most ~3.5 deg a step (its
                # controller's limit, measured: 90 deg = 26 steps at any gain), so of otherwise equal sides the one
                # nearest the hand's present heading (either way round: the fingers are alike)
                score += float(os.environ.get("K9D_RIM_YAW_PREF", "0")) * float(np.cos(2.0 * (ang - cur_yaw)))
            if up_dir is not None:
                score += 8.0 * tilt_w * float(u @ up_dir)     # toward the rim's high side (see above)
            gb = np.linalg.norm(c + u * R - base_xy)
            dbg_ = [round(score, 1)]
            if gb < 0.43:
                score -= (0.43 - gb) * 60.0
            rf_ = float(os.environ.get("K9D_RIM_REACH", "0.70"))
            if rf_ > 0 and gb > rf_:
                # v2 (general): far out, every cm farther is past the arm's easy reach (straight elbow: it cannot steer)
                score -= (gb - rf_) * float(os.environ.get("K9D_RIM_REACH_W", "100"))
                dbg_.append(f"far{(gb - rf_) * 100:.0f}")
            if hdir is not None:
                score -= 9.0 * max(0.0, float(u @ hdir)) ** 2
            g = c + u * R
            o = nearby(S, g + u * 0.02, 0.025, zmax=hi[2] + 0.05)
            if len(o) and o[:, 2].max() > lo[2] + 0.01:
                score -= 4.0
                dbg_.append("out-4")
            if len(nearby(S, g, 0.04, zmin=hi[2] - 0.02, zmax=hi[2] + 0.2)):
                score -= 20.0
                dbg_.append("above-20")
            nh = gripper_hits(S, np.array([g[0], g[1], hi[2] - 0.012]), ang)
            if nh:
                score -= 12.0 + min(nh, 40) * 0.1
                dbg_.append(f"hits{nh}")
            if os.environ.get("K9D_DEBUG_RIM"):
                import sys as _sys
                print(f"    (rim) ang {np.degrees(ang):4.0f} gb {gb:.3f} score {score:6.1f} {dbg_}", file=_sys.stderr, flush=True)
            for av in avoid:
                if isinstance(av, tuple):          # v2: a narrow avoid (one side only, see tow_to): 12 deg either way
                    if np.cos(ang - av[0]) > np.cos(np.radians(float(av[2]) if len(av) > 2 else 12.0)):
                        score -= 30.0
                elif np.cos(ang - av) > 0.5:
                    score -= 30.0
            if score > bscore:
                best, bscore = u, score
        u = best
        if os.environ.get("K9D_DEV_RIM_YAW"):             # development harness only: force the rim side
            a_ = np.radians(float(os.environ["K9D_DEV_RIM_YAW"]))
            u = np.array([np.cos(a_), np.sin(a_)])
        flat = "plate" in low
        bowl = "bowl" in low and not flat
        g = c + u * (R - (float(os.environ.get("K9D_PLATE_RIN", "0.008")) if flat else 0.004))
        hi_g, lo_g = hi[2], lo[2]
        if os.environ.get("K9D_RIM_LOCAL", "1") != "0":
            # v2 (general): the rim's own height where the fingers close, not the highest point of the whole thing (a
            # plate lying tipped 14 deg on something: its near rim 1.7 cm below its far rim, the fingers closed above it
            # on nothing, twice, on three layouts)
            near_g = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.02]
            if len(near_g) >= 8:
                hi_g = min(hi[2], float(near_g[:, 2].max()))
                lo_g = max(lo[2], min(float(np.percentile(near_g[:, 2], 2)), hi_g - 0.004)) if flat else lo[2]
        zg = hi_g - (float(os.environ.get("K9D_PLATE_DZ", "0.006")) if flat else
                     (0.018 if (hi[2] - lo[2] > 0.045 and "bowl" in low) else 0.012))
        tilt = 0.0
        if flat:
            zg = max(zg, lo_g + 0.012) if lo_g < hi_g - 0.012 else zg
            if os.environ.get("K9D_PLATE_TILT", "25") != "0" and table_z is not None:
                zg = lo_g + float(os.environ.get("K9D_PLATE_ZG", "0.006"))      # low on the rim: the tipped pinch crosses it
            tilt = np.radians(float(os.environ.get("K9D_PLATE_TILT", "25")))
        elif bowl:
            # version 2: a bowl held by its rim tips in the hand (its weight hangs ~R off the pinch). Deeper fingers, and
            # the hand tipped so the pads lie along the sloping wall, hold it level (settings tested on development seeds)
            # v2: 2.4 cm down the wall (was 1.2-1.8): the pads hold more of it (a bowl on a stove slipped out of a
            # 1.2 cm pinch on the way down to the plate every time; at 2.4 cm 4/4, and 71/80 vs 68/80 on 40 bowl tasks)
            # v2: 3.0 cm (was 2.4): the position-controlled fingers squeeze a 2.6 mm wall with only ~1-2 N; at 2.4 cm the
            # bowl turned on to 68 deg in the pinch while rising to carry height (contacts measured); at 3.0 cm the pads
            # also bear on the wall's lower part and it stays at the ~15 deg where wall and pads lie flat together
            # v2 (04:36): 2.4 cm. A/B on the layouts where bowls slipped (seed 8801): 1.8 cm 13/16, pads tipped 15 deg
            # 10/16, 2.7-3.0 cm 9/16 (deep: the pads meet the leaning wall far apart in height and the squeeze turns
            # it); on fresh layouts (36 bowl tasks) 1.8 = 2.4 cm (33/36). But at 1.8-2.0 cm the lip rides above the pads
            # and a set-down bowl stayed hooked on the open hand (seed 9001, 4 cells). 2.4 cm: 7/8 on both sets.
            zg = hi_g - float(os.environ.get("K9D_BOWL_ZG", "0.024"))
            # v2: the fingertips reach 1.7 cm below the grip point: keep them 4 mm above the bowl's own bottom (it stands
            # on whatever is there: a box under it stopped the outer finger 1.5 cm short at 3.0 cm on a 4.8 cm bowl)
            zg = max(zg, lo[2] + float(os.environ.get("K9D_BOWL_TIP_CLEAR", "0.021")))
            if os.environ.get("K9D_FINGER_FLOOR", "1") != "0":
                # v2 (general): the fingertips reach 1.7 cm below the grip point. The outer finger, just outside the
                # wall, must stay 4 mm above whatever is under it (seen: a bowl on a box, the finger landed on the box's
                # top and the hand stopped 1.5 cm short)
                fo = g + u * 0.016
                und = S[(np.linalg.norm(S[:, :2] - fo, axis=1) < 0.018) & (S[:, 2] < zg + 0.005)] if len(S) else S
                sups = ([float(und[:, 2].max())] if len(und) else []) + ([float(table_z)] if table_z is not None else [])
                if sups:
                    zg = max(zg, max(sups) + 0.021)
            tilt = np.radians(float(os.environ.get("K9D_BOWL_TILT", "0")))
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim", top=hi[2], bottom=lo[2], center=c, R=R,
                    out=u, tilt=tilt)
    if "pan" in low and "japan" not in low:
        # a frying pan: pinch its handle (the part that sticks out farthest from the round body), across the handle
        cb = body_centre(P)                 # the round body (its handle is worn away), not the raised handle's end
        rall = np.linalg.norm(P[:, :2] - cb, axis=1)
        far = P[np.argmax(rall), :2]
        hv = (far - cb) / (np.linalg.norm(far - cb) + 1e-9)
        L = rall.max()
        nv = np.array([-hv[1], hv[0]])
        best = None
        backs = (0.05, 0.035, 0.065, 0.08, 0.095, 0.11)
        if os.environ.get("K9D_PAN_ROOT", "1") != "0":
            # v2 (general): a long handle pinched near its end holds the body's weight on a long lever; the twist about
            # the fingers' closing line is resisted only by friction across the pads and the pan turned out of the
            # hand on the way up (seen 4 times). Pinch it near its root, the hand just clear of the body.
            along = (P[:, :2] - cb) @ hv
            back_side = P[along < -0.02]
            R_body = float(np.percentile(np.linalg.norm(back_side[:, :2] - cb, axis=1), 95)) if len(back_side) > 20 else 0.6 * L
            r_g = [R_body + d_ for d_ in (0.035, 0.045, 0.055, 0.07, 0.085)]
            backs = tuple(L - r for r in r_g if 0.03 <= L - r <= L - R_body - 0.02) or backs
        for k, back in enumerate(backs):
            g = cb + hv * (L - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03]
            if os.environ.get("K9D_PAN_ROOT", "1") != "0":
                # the handle's own height there (not the body's rim nearby)
                q_ = P[:, :2] - g
                near = P[(np.abs(q_ @ hv) < 0.012) & (np.abs(q_ @ nv) < 0.025)]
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
        if os.environ.get("K9D_PINCH_SIDES", "1") != "0" and rw * rh > 0:
            # v2 (general, box-shaped things): a pinch square to a box's faces closes flat on two of them; one across
            # its diagonal meets two corners, the squeeze turns it and it slides out (seen: a milk carton pinched 30 deg
            # off its sides, the fingers stopped 6.2 cm apart on a 5.0 x 5.6 cm carton, it fell out on the way). Its
            # width "across the diagonal" as the cameras see it can even look narrower than across its faces (only two
            # faces and the top are seen), so the narrowest way was a diagonal. When the outline fills its rectangle
            # (a box), only ways within 20 deg of its two face directions are considered
            hull_ = cv2.convexHull((P[:, :2] * 1000).astype(np.float32))
            fill_ = float(cv2.contourArea(hull_)) / float(rw * rh)
            if fill_ > float(os.environ.get("K9D_PINCH_SIDES_FILL", "0.7")):
                def _adist(a, b):
                    return abs(((a - b + np.pi / 2) % np.pi) - np.pi / 2)
                lim_ = np.radians(float(os.environ.get("K9D_PINCH_SIDES_DEG", "20")))
                keep_ = [a for a in angs if min(_adist(a, rect_ang), _adist(a, rect_ang + np.pi / 2)) <= lim_]
                faces_ = [rect_ang] + ([float((rect_ang + np.pi / 2) % np.pi)] if max(rw, rh) / 1000.0 < 0.07 else [])
                if (keep_ and len(avoid) and os.environ.get("K9D_PINCH_SIDES_YIELD", "0") != "0"
                        and all(any(abs(np.cos(a - float(av))) > np.cos(np.radians(30)) for av in avoid
                                    if not isinstance(av, tuple)) for a in faces_)):
                    # v2 (general): every way square to the box's faces was tried and found blocked (the hand stopped
                    # short there: seen, a butter box's only face pinch blocked twice, 8-10 cm short, and the box was
                    # never picked). Then the other ways are allowed again, as before this rule
                    import sys as _sys
                    print(f"    (pinch-sides) yielded: the face ways were blocked", file=_sys.stderr, flush=True)
                    keep_ = []
                if keep_:
                    new_ = keep_ + [float((rect_ang + np.pi / 2) % np.pi)]
                    if len(keep_) < len(angs) or all(_adist(a, new_[-1]) > 1e-3 for a in angs):
                        import sys as _sys
                        print(f"    (pinch-sides) fired: {len(angs)} ways -> {len(new_)} (fill {fill_:.2f})", file=_sys.stderr, flush=True)
                    angs = new_
    # v2 (general): a top that narrows to a ridge (a carton's gable roof) only offers sloping faces across the ridge;
    # along the ridge its upright end faces stand as wide as the body. Pinched across the ridge, a milk carton was
    # missed or swung round in the hand (seen); across its end faces it holds. Ways across a ridge are left out when
    # another way fits the hand
    ridge = {}
    if os.environ.get("K9D_RIDGE", "1") != "0" and h > 0.06:
        top_r = P[P[:, 2] > hi[2] - 0.012]
        body_r = P[(P[:, 2] < hi[2] - 0.035) & (P[:, 2] > lo[2] + 0.3 * h)]
        if len(top_r) >= 8 and len(body_r) >= 20:
            Xr = top_r[:, :2] - top_r[:, :2].mean(0)
            evr = np.linalg.eigh(Xr.T @ Xr)[1]
            m_r, d_r = evr[:, 0], evr[:, 1]                  # across the top's long line, and along it
            te_m, te_d = float(np.ptp(Xr @ m_r)), float(np.ptp(Xr @ d_r))
            be_m = float(np.ptp(body_r[:, :2] @ m_r))
            if be_m > 0.03 and te_m < 0.4 * be_m and te_d > 2.0 * te_m:
                for ang in angs:
                    ridge[ang] = abs(np.cos(ang) * m_r[0] + np.sin(ang) * m_r[1]) > np.cos(np.radians(45))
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
        flat_ok = [a for a in angs if not ridge.get(a, False) and ws0[a] <= 0.068]
        if flat_ok and len(flat_ok) < len(angs):
            # (a ridge's ways are not the narrowest that count; the full width across its end faces is what the hand
            # meets there: measured over the whole top slice, not a thin strip of few points)
            wmin = min(ws0[a] for a in flat_ok)
        else:
            wmin = min(ws0.values())
        for ang in angs:
            if flat_ok and len(flat_ok) < len(angs) and ridge.get(ang, False):
                continue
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
                taper = 0.0
                if os.environ.get("K9D_PINCH_TAPER", "1") != "0":
                    # v2 (general): the finger pads hold on faces that stand upright under them. Faces that lean toward
                    # each other (a carton's sloping roof, seen: pinched across it, the milk swung round in the hand to
                    # lie flat) squeeze the thing out of the fingers: how much narrower it gets across the pads' height
                    up_ = P[(P[:, 2] > zg + 0.003) & (P[:, 2] < zg + 0.012)]
                    dn_ = P[(P[:, 2] > zg - 0.006) & (P[:, 2] < zg + 0.003)]
                    if len(up_) >= 4 and len(dn_) >= 4:
                        wu, _ = pinch_width(up_, c2, n, -1, 9)
                        wd, _ = pinch_width(dn_, c2, n, -1, 9)
                        if wu is not None and wd is not None:
                            taper = max(0.0, float(wd) - float(wu))
                pad_off = 0.0
                if os.environ.get("K9D_PAD_SUPPORT", "1") != "0":
                    # v2 (general): the finger pads (1.6 cm wide) must lie on the thing over their whole width. At its
                    # very end, or across a corner, one pad meets the end face: the line is shorter there, the squeeze
                    # turns it and it drops (seen: a cream cheese box taken 3.5 cm off its middle at 22 deg, fingers
                    # at 33 mm on a 42 mm box). Measured in thin strips at both edges of the pads
                    for e_ in (-0.008, 0.008):
                        we_, _ = pinch_width(band if len(band) >= 4 else above, c2 + tv * e_, n, -1, 9, half_w=0.003)
                        if we_ is None or we_ < 0.8 * wc:
                            pad_off = max(pad_off, 1.0 if we_ is None else float(1.0 - we_ / max(wc, 1e-6)))
                cands.append((wc, ang, zg, cc, nh, zi, abs(sh), ws, taper, pad_off))
    if not cands:
        if os.environ.get("K9D_WIDE_TRY", "1") == "0":
            return dict(p=np.array([c[0], c[1], hi[2] - 0.02]), yaw=0.0, kind="pinch", top=hi[2], bottom=lo[2], width=None)
        # v2 (general, any object): the thing is wider than the hand can open, whichever way it is taken through its
        # middle. A thing narrows toward its sides: pinch it along a CHORD, the grip line moved off its middle to where
        # its cross-section fits between the fingers (as near the middle as fits: there its sides are least slanted
        # under the finger pads, so friction holds). The pick then feels its way: if the fingers land on its top, the
        # line is moved a little further out and tried again (the cameras see things a little wider than they are).
        zt = hi[2] - min(0.025, max(0.012, h / 2))
        above = P[P[:, 2] > zt - 0.017]
        if len(above) < 4:
            above = P
        # (v2, 3 Dec, tried and NOT kept: 7.7 cm. On a 10.6 cm can a 7.4 cm chord meets the sides at 45.7 deg, at the
        # fingers' friction limit; 7.7 cm is 42.6 deg - but the fingers then land on the can's top more often, and each
        # feel-the-way-down step moves the line 5 mm out to a narrower chord. Paired over 25 episodes: 4 gained, 3 lost)
        fit = float(os.environ.get("K9D_CHORD_FIT", "0.074"))
        ch = []
        for ang in angs:
            if any(abs(np.cos(ang - av)) > np.cos(np.radians(30)) for av in avoid):
                continue
            n = np.array([np.cos(ang), np.sin(ang)])
            tv = np.array([-n[1], n[0]])
            span = (above[:, :2] - c) @ tv
            for sgn in (1.0, -1.0):
                lim = float(span.max()) if sgn > 0 else float(-span.min())
                for sh in np.arange(0.0, max(0.0, lim - 0.006), 0.003):
                    c2 = c + tv * (sgn * sh)
                    w, off = pinch_width(above, c2, n, -1, 9, half_w=0.006)
                    if w is None:
                        break
                    if w <= fit:
                        if w >= 0.02:                               # (less than 2 cm of it left: nothing to hold)
                            cc = c2 + n * off
                            nh = gripper_hits(S, np.array([cc[0], cc[1], zt]), ang, opening=0.08)
                            ch.append(((nh > 0, round(float(sh), 3), nh), float(ang), cc, float(w), tv * sgn))
                        break
        if ch:
            _, ang, cc, w, outv = min(ch, key=lambda x: x[0])
            return dict(p=np.array([cc[0], cc[1], zt]), yaw=float(ang), kind="pinch", top=hi[2], bottom=lo[2], width=None,
                        chord=np.asarray(outv, float), chord_w=float(w))
        # no chord either: through the middle with the fingers fully open, the narrowest way not yet tried
        wsf = []
        for ang in angs:
            n = np.array([np.cos(ang), np.sin(ang)])
            w, _ = pinch_width(above, c, n, -1, 9)
            wsf.append((9.0 if w is None else float(w), float(ang)))
        wsf.sort()
        if len(avoid):                       # after an empty grasp: the way most square to those tried, then narrowest
            pick_a = max(wsf, key=lambda wa: (round(min(abs(np.sin(wa[1] - av)) for av in avoid), 1), -wa[0]))[1]
        else:
            pick_a = wsf[0][1]
        return dict(p=np.array([c[0], c[1], zt]), yaw=float(pick_a), kind="pinch", top=hi[2], bottom=lo[2], width=None,
                    wide=True)
    wz = {}
    for w, ang, zg, cc, nh, zi, sh, ws, tp, po in cands:
        wz[zi] = min(wz.get(zi, 9), w)
    Wb = max(wz.values())
    graded = os.environ.get("K9D_HITS_GRADED", "1") != "0"

    def score(cd):
        w, ang, zg, cc, nh, zi, sh, ws, tp, po = cd
        if graded:
            # v2 (general): a handful of camera points in the gripper's way (a light thing's rim under the hand's
            # edge, the thing's own lower edge not taken into it, noise) is not a wall: the penalty grows with the
            # number of points and is the full one from 10 on. (All-or-nothing, 4 such points made a grasp at the very
            # end of a box win over every grasp near its middle; it then turned out of the fingers)
            sc = -100.0 * min(1.0, nh / 10.0) - 0.3 * min(nh, 50)
        else:
            sc = -100.0 * (nh > 0) - 0.3 * min(nh, 50)
        sc -= 60.0 * min(1.0, po / 0.2) if po > 0 else 0.0
        for av in avoid:                                      # version 2: a pinch that was blocked is not tried again
            if abs(np.cos(ang - av)) > np.cos(np.radians(30)):
                sc -= 60.0
        if Wb > 0.03 and wz[zi] < 0.55 * Wb:
            sc -= 20.0                                       # a thin neck or cap: poor grasp
        if rect_ang is not None:                              # square to the box's sides beats a diagonal
            d = abs((ang - rect_ang + np.pi / 2) % np.pi - np.pi / 2)
            sc -= 25.0 * min(d, 0.5)
        return (sc - 2.0 * zi - 40.0 * (w - wz[zi]) - 30.0 * sh - 20.0 * max(0.0, ws - w - 0.01)
                - 500.0 * max(0.0, tp - 0.006) - 30.0 * ridge.get(ang, False))
    if os.environ.get("K9D_DEBUG_PINCH"):
        for cd in sorted(cands, key=score, reverse=True)[:int(os.environ.get("K9D_DEBUG_PINCH_N", "12"))]:
            w_, a_, z_, c_, nh_, zi_, sh_, ws_, tp_, po_ = cd
            print(f"    PINCH sc {score(cd):7.2f} ang {np.degrees(a_):5.1f} sh {sh_:.3f} nh {nh_:3d} w {w_:.3f} ws {ws_:.3f} taper {tp_:.3f} pad_off {po_:.2f} c ({c_[0]:.3f},{c_[1]:.3f}) z {z_:.3f}")
    w, ang, zg, cc, nh, zi, sh, ws, tp, po = max(cands, key=score)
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
        self.base_xy = np.asarray(self.arm.sense.calib.base_pos[:2], float)   # where the robot stands (setup fact)
        self.base_z = float(self.arm.sense.calib.base_pos[2])
        self.scene = scene
        self.table_z = scene.table_z
        self.ent = dict(entities)
        self.S = scene.P.copy()             # current perceived points of the whole scene (above the table)
        self.held = None
        self.rgbd = None                    # K9D-v2 colour only: the colour "depth camera" (rgbdepth.RGBDepth)
        self.hurry = False                  # v2: short of steps for the rest of the plan (vexec sets it): faster moves

    # ---------------------------------------------------------------- perception
    def look(self, cams=("agentview", "robot0_eye_in_hand"), stride=1):
        if self.rgbd is not None:
            return self._look_rgb()
        import perceive as pc
        views = vscene.observe(self.sim, cams, stride=stride, obs=pc.render_obs(self.env, cams))
        sc = vscene.Scene(self.sim, views, table_z=self.table_z, bounds=self.scene.bounds)
        return sc

    def _look_rgb(self):
        """K9D-v2 (colour only): the hand camera's picture now, with depth from its own recent pictures (a short
        sideways circle first if the hand has not moved enough to the side), added to the point map; the scene is
        the map (what the hand camera measured, minus what it has since seen to be gone)."""
        rd = self.rgbd
        v = rd.add(self.arm.t)
        if not rd.has_baseline(v, need=3):
            h = float(v["T"][2, 3]) - self.table_z
            rad = float(np.clip(0.13 * h, 0.02, 0.035))
            self.log(f"    (colour look: a {100 * rad:.1f} cm triangle for depth)")
            rd.scan(self.arm, radius=rad, n=3, max_n=2)
            v = rd.add(self.arm.t)
        d = rd.depth(v, strict=os.environ.get("K9D_RGB_STRICT_LOOK", "1") == "1")
        self._last_view = v
        views = []
        if d is not None and (d > 0).sum() > 200:
            rd.fuse(v, d)
            v = dict(v)
            v["depth"] = d
            views.append(v)
        return vscene.Scene(self.sim, views, table_z=self.table_z, bounds=self.scene.bounds, extra=(rd.P, rd.C))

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

    FIXTURE_WORDS = ("stove", "burner", "caddy", "cabinet", "shelf", "rack", "microwave", "sink", "counter", "drawer")

    def next_min(self, target):
        """v2 (general): least distance of a thing's middle from the edge of what it is put next to. Beside a small
        movable thing (a plate, a mug), close by: its own half width plus 1.8 cm (checked on every next-to area of
        LIBERO-PRO and LIBERO-90: 'right of the plate' wants the middle within ~7 cm of the plate's edge). Beside a
        fixture (a stove, a desk caddy) the area meant is farther out: 'in front of the stove' wants the middle 7-15 cm
        out, 'right of the caddy' 3-13 cm; a small box put 6 cm out was short of it). 9 cm there."""
        kind = self.ent[target].kind.lower() if target in self.ent else ""
        m = float(os.environ.get("K9D_NEXT_MIN", "0"))
        if any(w in kind for w in self.FIXTURE_WORDS):
            # v2: 11 cm (was 9): the middle of the 7-15 cm, not its near end (a plate towed there that stopped a few
            # cm short, or slid on the last push, ended at the area's very edge or outside it, seen)
            m = max(m, float(os.environ.get("K9D_NEXT_FIXTURE", "0.11")))
        return m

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
                R_box = max(R, 0.5 * float(np.linalg.norm(np.ptp(own, axis=0))))
                sd_ = getattr(self, "_stand_dims", {}).get(self.held.get("name"))
                if os.environ.get("K9D_PLATE_TRUE_R", "1") != "0" and sd_ is not None and float(sd_[1]) > 0.06:
                    # Fix 44, 3 Dec (general, geometry): the plate's own radius is half its width as it stood. The box
                    # round the tipped plate, corner to corner, is up to 1.41 times its width (a disc of width D tipped
                    # by a: D cos a x D x D sin a), so the radius was taken 2-3 cm too big and the plate, falling flat
                    # from its low edge, landed 3-5 cm farther from the hand than planned (seen: a plate pushed to a
                    # stove's front landed 5.2 cm from the area's middle, outside it)
                    R_ = min(R_box, max(R, 0.5 * float(sd_[1])))
                    if R_box - R_ > 0.005 and not self.held.get("_true_r_said"):
                        self.held["_true_r_said"] = True
                        self.log(f"  held {self.held.get('name')}: tipped; it lands one radius from its low edge: radius "
                                 f"{100 * R_:.1f} cm (its width as it stood), not {100 * R_box:.1f} cm (the box round it tipped)")
                    R = R_
                else:
                    R = R_box
                foot = low + v / np.linalg.norm(v) * R
        return dict(off=foot - gp[:2], bottom=H[:, 2].min() - gp[2], top=H[:, 2].max() - gp[2],
                    radius=float(np.max(np.linalg.norm(H[:, :2] - gp[:2], axis=1))))

    def held_offset(self, surf, target=None):
        """Where the held object really is, from the cameras, relative to its model (xyz shift), or None."""
        sc = self.look()
        O = sc.P
        if not len(O):
            return None
        Hm = self.held_points()
        O = O[O[:, 2] > max(surf + 0.012, Hm[:, 2].min() - 0.008)]      # only what hangs at the held object's height
        if (target is not None and target in self.ent and len(O) and len(self.ent[target].P)
                and os.environ.get("K9D_HELD_OFF_TGT", "1") != "0"):
            # v2 (general): not the target's own points: lowered into a basket next to its wall, the wall (within the
            # 4 cm searched) matched the held model shifted toward it; the hand was "corrected" 2.9 cm toward the wall
            # and the can was let go on the wall's top and fell out over it (seen)
            from vfixtures import group_of
            Tg = group_of(self.S, self.ent[target].P, box=0.25) if len(self.S) else self.ent[target].P
            Tg = Tg if len(Tg) >= len(self.ent[target].P) else self.ent[target].P
            dT, _ = cKDTree(Tg).query(O, k=1, distance_upper_bound=0.008)
            O = O[~np.isfinite(dT)]
            if not len(O):
                return None
        if not len(O):
            return None
        dd, _ = cKDTree(Hm).query(O, k=1, distance_upper_bound=0.04)
        near = O[np.isfinite(dd)]
        if len(near) < 25:
            return None
        Hs = Hm
        if os.environ.get("K9D_HELD_OFF_REV", "0") != "0":
            # v2 (general): the model holds only the sides the cameras saw when it was taken; now they see the other
            # side of it. Matched point to point, the model's one side was slid onto the other side seen now: a can
            # held dead in the middle "sat 2.9 cm off", the hand was moved toward a basket's wall and the can let go
            # on the wall fell out (simulator truth: 3 mm off). A round thing (its top about as wide as long) looks the
            # same from every side: its model is completed round about its own axis for the comparison
            top_ = Hm[Hm[:, 2] > Hm[:, 2].max() - 0.012]
            if len(top_) >= 20:
                ex_ = np.ptp(top_[:, :2], axis=0)
                if float(ex_.max()) < 1.25 * float(ex_.min()) + 0.005:
                    c_ = (top_[:, :2].min(0) + top_[:, :2].max(0)) / 2
                    Q_ = Hm[:: max(1, len(Hm) // 800)]
                    rot_ = [Q_]
                    for a_ in (np.pi / 2, np.pi, 3 * np.pi / 2):
                        ca_, sa_ = np.cos(a_), np.sin(a_)
                        R_ = Q_.copy()
                        R_[:, :2] = (Q_[:, :2] - c_) @ np.array([[ca_, sa_], [-sa_, ca_]]) + c_
                        rot_.append(R_)
                    Hs = np.vstack([Hm] + rot_[1:])
        tree = cKDTree(Hs)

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
        if os.environ.get("K9D_DEBUG_HOFF"):
            print(f"    HOFF near {len(near)} model {len(Hm)} base {base} best {best} shift {np.round(bt, 3).tolist()}", flush=True)
            np.savez(f"/tmp/dump/hoff_{self.arm.t}.npz", near=near, Hm=Hm, bt=bt, hand=self.arm.pos())
        if best < 1.25 * base + 5 or np.linalg.norm(bt[:2]) < 0.004:
            return None
        g_ = (self.held or {}).get("grasp") or {}
        if g_.get("kind") == "pinch" and os.environ.get("K9D_HELD_OFF_PINCH", "1") != "0":
            # v2 (general): pinched between the pads, a rigid thing cannot sit a centimetre off along the line the
            # fingers close on - they touch it on both sides. A shift that way is the match going wrong (a model seen
            # from one side compared with a view from the other side), not the thing (seen: 2 cm that way, truth 3 mm)
            ax_ = np.array([np.cos(self.arm.yaw()), np.sin(self.arm.yaw())])
            if abs(float(bt[:2] @ ax_)) > float(os.environ.get("K9D_HELD_OFF_PINCH", "0.01")):
                self.log(f"  held {self.held['name']}: the cameras' fit puts it {100 * float(bt[:2] @ ax_):.1f} cm along the "
                         f"fingers' closing line - not possible while pinched: not corrected")
                return None
        # keep the model in step with what was seen
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        self.held["local"] = self.held["local"] + bt @ Rz
        return bt

    # ---------------------------------------------------------------- motion
    def _foot_offsets(self):
        """v2: the held thing's outline seen from above, as offsets (xy) from the grip point, thinned to a 1.5 cm grid."""
        H = self.held_points()
        off = H[:, :2] - self.arm.pos()[:2]
        _, idx = np.unique(np.floor(off / 0.015).astype(int), axis=0, return_index=True)
        return off[idx]

    def _foot_on(self):
        return bool(self.held) and os.environ.get("K9D_FOOT_CORRIDOR", "1") != "0"

    def obstacle_top(self, a, b, width, exclude):
        S = self.others(exclude)
        if not len(S):
            return self.table_z
        if self._foot_on():
            # v2 (general): what the held thing itself would pass over, from its own outline as the hand moves a -> b
            # (3 cm margin), not a circle of its farthest point's radius around the hand. A bowl held by its rim lies
            # off to one side of the hand: the circle took in a cabinet top 9 cm beside the bowl's real path, the bowl
            # was lifted 25 cm instead of 10 and slipped out of the fingers on the long way across (seen)
            F = self._foot_offsets()
            a_, b_ = np.asarray(a, float)[:2], np.asarray(b, float)[:2]
            nk = max(2, int(np.ceil(np.linalg.norm(b_ - a_) / 0.015)) + 1)
            C = a_ + (b_ - a_) * np.linspace(0.0, 1.0, nk)[:, None]
            pts = (C[:, None, :] + F[None, :, :]).reshape(-1, 2)
            d, _ = cKDTree(pts).query(S[:, :2], k=1, distance_upper_bound=float(os.environ.get("K9D_FOOT_MARGIN", "0.03")))
            sel = np.isfinite(d)
            return float(S[sel, 2].max()) if np.any(sel) else self.table_z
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

    def stretched(self, q4_max=None):
        """version 2: the elbow (joint 4) near its straight stop. There the arm cannot move its hand along its own
        length (a singular pose): moves toward the base stall ("stopped 0.3 m short")."""
        arm = self.arm
        q4 = float(arm.qnow()[3])
        return q4 > (float(os.environ.get("K9D_Q4_STRAIGHT", "-0.35")) if q4_max is None else q4_max)

    def unstretch(self):
        """Bend the elbow out of its straight stop: move the hand down and in toward the base a little (going down
        still works there, and once the elbow bends, coming in works too)."""
        import mujoco
        arm = self.arm
        bid = lambda nm: mujoco.mj_name2id(arm.m, mujoco.mjtObj.mjOBJ_BODY, nm)
        b_wrist, b_shoulder = bid("robot0_link6"), bid("robot0_link2")
        # v2: before a move starts, an elbow already near straight (-0.54 rad, seen) went fully straight on the way and
        # the arm stuck there for 150 steps: bend it while that still works
        if (os.environ.get("K9D_UNSTRETCH_JP", "1") != "0"
                and self.stretched(float(os.environ.get("K9D_UNSTRETCH_Q4", "-0.6")))):
            # v2 (general): at the straight stop the controller cannot move the hand along the arm, so moving the wrist
            # toward the shoulder (below) often does nothing three times over (seen: 3 x 12 steps, then still stuck).
            # The arm's own kinematics give a pose a little nearer the base with the elbow well bent; a path straight
            # in joint space gets there (its first steps bend the elbow, which moves the hand across the arm)
            cur = arm.pos()
            r = cur[:2] - self.base_xy
            rn = float(np.linalg.norm(r)) + 1e-9
            for d_in in (0.03, 0.06, 0.09, 0.12):
                p = np.array([cur[0] - r[0] / rn * d_in, cur[1] - r[1] / rn * d_in, cur[2] + 0.02])
                try:
                    err, rerr, mg, q1 = arm.ik(p, arm.rot(), prefer="margin")
                except Exception:
                    break
                if err < 0.01 and rerr < 0.08 and mg > 0.2 and q1[3] < -0.7:
                    self.log(f"    the arm stands straight out (elbow at its stop): {100 * d_in:.0f} cm in toward the base, "
                             f"elbow bent, along a joint-space path")
                    arm.joint_path(q1, n=5)
                    break
        for _ in range(3):
            if not self.stretched(float(os.environ.get("K9D_UNSTRETCH_Q4", "-0.6"))):
                return
            # move the hand (its turn kept) so that the wrist comes straight toward the shoulder: that bends the elbow
            # (the robot's own body positions: its forward kinematics)
            w, sh = arm._link_now(b_wrist), arm._link_now(b_shoulder)
            v = sh - w
            v /= np.linalg.norm(v) + 1e-9
            q4 = float(arm.qnow()[3])
            if q4 > float(os.environ.get("K9D_Q4_TRUE_STRAIGHT", "-0.47")) and os.environ.get("K9D_UNSTRETCH_OUT", "1") != "0":
                # v2 (general, from the arm's own geometry): this arm is truly straight with its elbow at -0.47 rad
                # (shoulder to wrist 71.9 cm); between there and the joint's stop at -0.07 the elbow is bent the OTHER
                # way and the wrist is nearer the shoulder again (70.5 cm at the stop). On that side, pulling the wrist
                # in drives the elbow into its stop - the arm sticks (seen many times: 'bringing the wrist toward the
                # shoulder' three times over, nothing moved). The way back is out first: push the wrist away from the
                # shoulder until the arm is straight, hold a moment (the controller's own posture pull then bends the
                # elbow the right way), and only then come in.
                self.log(f"    the elbow is bent past straight ({q4:.2f} rad; straight is -0.47): wrist out to straight first, then in")
                arm.goto(arm.pos() - v * 0.04, R=arm.rot(), tol=0.01, max_n=int(os.environ.get("K9D_UNSTRETCH_OUT_N", "8")), rtol=0.3)
                arm.hold(int(os.environ.get("K9D_UNSTRETCH_HOLD", "3")))
                w = arm._link_now(b_wrist)
                v = sh - w
                v /= np.linalg.norm(v) + 1e-9
            tgt = arm.pos() + v * 0.07
            self.log(f"    the arm stands straight out (elbow at its stop): bringing the wrist 7 cm toward the shoulder")
            arm.goto(tgt, R=arm.rot(), tol=0.015, max_n=12, rtol=0.3)

    def up_from(self, cur, dz):
        """version 2: where to lift the hand to (dz up from cur): straight up, or, far out, up while coming in toward
        the base, so that the arm never ends up straight against its elbow stop."""
        up = np.array([cur[0], cur[1], cur[2] + dz])
        ex = self.reach(up[:2], up[2]) - 0.64
        if ex > float(os.environ.get("K9D_STRETCH", "9")) - 0.64:
            r = up[:2] - self.base_xy
            up[:2] -= r / (np.linalg.norm(r) + 1e-9) * min(0.10, ex)
        return up

    def unjam(self, yaw):
        """v2 (general): a joint at its stop (an elbow folded tight after working right by the base, the wrist joints
        twisted to their ends) leaves the controller unable to steer the hand: every later move crawls (seen: after
        turning a stove knob near the base, joints 5 and 6 sat at their stops and three moves ran out of steps 8-11 cm
        short of their targets). The arm's own kinematics find the same hand position, turned as the next move wants,
        with every joint well inside its range; a path straight in joint space takes the arm there."""
        arm = self.arm
        thr = float(os.environ.get("K9D_JAM_MARGIN", "0.05"))
        mg = np.array(arm.joint_margins(), float)
        if bool(self.stretched(float(os.environ.get("K9D_UNSTRETCH_Q4", "-0.6")))):
            mg[3] = 9.0                       # a straight elbow is unstretch's business (a folded one is this one's)
        if os.environ.get("K9D_DEBUG_JAM"):
            print(f"    JAM check t={arm.t} margins {np.round(mg, 2).tolist()}", flush=True)
        if float(np.min(mg)) >= thr:
            return
        j = int(np.argmin(mg))
        cur = arm.pos()
        best = None
        for yw in (arm.best_yaw(yaw), arm.best_yaw(yaw) + np.pi):
            for dz in (0.04, 0.08, 0.0):
                p = np.array([cur[0], cur[1], cur[2] + dz])
                try:
                    err, rerr, mgn, q1 = arm.ik(p, rdown(yw), prefer="margin")
                except Exception:
                    continue
                q0_ = arm.qnow()
                low = min(float(arm.fk(q0_ + (q1 - q0_) * f)[0][2]) for f in (0.2, 0.4, 0.6, 0.8))
                if os.environ.get("K9D_DEBUG_JAM"):
                    print(f"    JAM cand yaw {np.degrees(yw):.0f} dz {dz}: err {err:.3f} rerr {rerr:.3f} margin {mgn:.2f} low {low - cur[2]:+.3f} q1 {np.round(q1, 2).tolist()}", flush=True)
                if err > 0.01 or rerr > 0.08:
                    continue
                # the way there must not take the hand down into what is around it
                if low < cur[2] - 0.02:
                    continue
                if best is None or mgn > best[0]:
                    best = (mgn, q1, yw, dz)
        if best is None or best[0] < thr + 0.15:
            return
        self.log(f"    joint {j + 1} is at its stop ({mg[j]:.2f} rad from it): moving the arm to an easy pose for the same "
                 f"hand position (all joints {best[0]:.2f}+ rad from their stops) along a joint-space path")
        arm.joint_path(best[1], n=int(os.environ.get("K9D_JAM_STEPS", "6")))

    def transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        if os.environ.get("K9D_UNSTRETCH", "1") != "0":
            self.unstretch()
        if os.environ.get("K9D_UNJAM", "0") != "0":
            self.unjam(yaw)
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
        if (hi and self.held and "plate" in self.ent[self.held["name"]].kind.lower()
                and os.environ.get("K9D_PLATE_SWING", "1") != "0"):
            # v2 (general): a plate held by its rim hangs from the pinch as from a hinge: carried level, it swings down
            # at a touch or a jolt (to ~50 deg, measured), its far edge then up to ~0.8 of its width below the fingers.
            # Over a bowl a level-carried plate's far edge dropped onto the bowl's rim and the plate was knocked out of
            # the fingers (seen in a recording); every way over things is planned for the swung plate
            hang = max(hang, float(os.environ.get("K9D_PLATE_SWING_F", "0.75")) * float(hi["radius"]))
        elif (hi and self.held and (self.held.get("grasp") or {}).get("kind") == "rim"
              and os.environ.get("K9D_RIM_SWING", "1") != "0"):
            # v2 (general): a bowl pinched by its rim hangs from the pinch as from a hinge too: the jolt as a carry
            # starts tips it ~10 deg in the fingers (measured: 6 to 15 deg, its bottom 1.2 cm lower), its far side then
            # some 3 cm below where it hung level. A way across planned for the level bowl dragged it over the top of
            # an open drawer's side wall (17-69 N, 32 steps of a 300-step task, seen). Every way over things is
            # planned for the tipped bowl (its far side ~1.4 radii from the pinch: hi["radius"] is about 2 radii)
            hang = hang + float(os.environ.get("K9D_RIM_SWING_F", "0.18")) * float(hi["radius"])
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
        if hi and os.environ.get("K9D_RISE_CLEAR", "1") != "0" and z_safe > cur[2] + 0.02:
            if self._out_from_under(z_safe):
                cur = arm.pos()
        via = None
        if os.environ.get("K9D_TRANSIT_IK", "1") != "0" and z_safe > cur[2] - 0.05:
            # v2 (general): high and far out, a hand pointing down puts the wrist above it and the arm straight at its
            # elbow stop, where it cannot steer (seen: 150 steps stuck going over an open top drawer). The arm's own
            # kinematics check the way across at z_safe; where it is not an easy reach, it goes nearer the base
            Rd = rdown(yaw)

            def pull_in(q, z):
                if self.reach_ok(np.array([q[0], q[1], z]), Rd):
                    return None
                r = np.asarray(q, float) - self.base_xy
                rn = float(np.linalg.norm(r)) + 1e-9
                for d_in in np.arange(0.02, 0.221, 0.02):
                    q2 = np.asarray(q, float) - r / rn * d_in
                    if self.reach_ok(np.array([q2[0], q2[1], z]), Rd):
                        return q2
                return None
            fr = [cur[:2] + (np.asarray(xy) - cur[:2]) * f for f in (0.0, 0.25, 0.5, 0.75)]
            moved_in = [pull_in(q, z_safe) for q in fr]
            if any(m is not None for m in moved_in):
                k = max(range(len(fr)), key=lambda i: -1.0 if moved_in[i] is None else float(np.linalg.norm(moved_in[i] - fr[i])))
                via = moved_in[k]
                self.log(f"    transit: the way across at z {z_safe:.2f} is not an easy reach for the arm: by "
                         f"({via[0]:.3f},{via[1]:.3f}), {100 * float(np.linalg.norm(via - fr[k])):.0f} cm nearer its base")
        # v2 (general): the hand turns to its new heading WHILE it travels; the legs on the way do not wait for the turn
        # (it runs at only 3-4 deg a step: a quarter turn stood still for 20-25 steps at the start of many picks, e.g.
        # "going down 2 cm first": 24 steps). Only the last leg waits for what is left of it
        rt_leg = 3.2 if os.environ.get("K9D_TRANSIT_TURN", "1") != "0" else 0.15
        rt_across = 0.5 if os.environ.get("K9D_TRANSIT_TURN", "1") != "0" else 0.12
        vm = 0.6 if hi and hi["top"] - hi["bottom"] > 0.1 else 1.0      # tall things held near the top: no jerks
        if hi and self.held and any(k in self.ent[self.held["name"]].kind.lower() for k in ("plate", "moka", "pot")):
            vm = 0.45              # a plate held by its rim, a moka pot held by its top: they swing out of the fingers if rushed
            if "plate" in self.ent[self.held["name"]].kind.lower():
                # (option, fix 34: slower plate carries, NOT KEPT: gained 0, lost 3 out of steps; the slips stayed)
                vm = float(os.environ.get("K9D_PLATE_CARRY_VM", "0.45"))
            if "plate" in self.ent[self.held["name"]].kind.lower() and (self.held.get("grasp") or {}).get("tilt"):
                vm = float(os.environ.get("K9D_PLATE_TILT_VM", "0.45"))   # the tipped pinch creeps shut with time (see _pick)
                if hi["bottom"] > -float(os.environ.get("K9D_PLATE_LEVEL_DZ", "0.04")):
                    # v2 (general): held level in the tipped pinch (its bottom within 4 cm of the fingers), it does not
                    # swing; what loses it is the slow creep of the pads along the sloping rim (~0.1 mm a step until it
                    # pops out, measured): carry it at full speed. A plate hanging tipped from a shallow pinch swings
                    # out of the fingers on a quick move (seen): that one stays slow
                    vm = float(os.environ.get("K9D_PLATE_LEVEL_VM", "1.0"))
        elif (hi and self.held and ((self.held.get("grasp") or {}).get("kind") == "rim")
              and os.environ.get("K9D_RIM_CARRY_SLOW", "0") != "0"):
            # v2 (general): so does a bowl pinched by its rim (its weight hangs ~5 cm off the pinch and the fingers
            # squeeze its thin wall gently): it tipped 9-21 deg and fell out on a quick move across (seen)
            vm = float(os.environ.get("K9D_RIM_CARRY_VMAX", "0.5"))
        if via is not None:
            # up while moving in to the via point, then on from there (the rest below as before)
            arm.goto([via[0], via[1], z_safe], yaw=yaw, tol=0.025, max_n=50, rtol=rt_leg, vmax=vm)
            cur = arm.pos()
        xy_ = np.asarray(xy, float)
        if (via is None and os.environ.get("K9D_SLANT_RISE", "1") != "0" and z_safe > cur[2] + 0.04
                and self.reach(cur[:2], cur[2]) >= 0.38 and float(np.linalg.norm(xy_ - cur[:2])) > 0.06
                and not (z_safe - z_end > 0.03
                         and self._line_clear(cur[:2], z_safe, xy_, z_end, hang + clearance, width, exclude))):
            # v2 (general): up and then across are two moves, each starting and stopping on its own (a 22 cm rise and a
            # 24 cm way across took 18 + 19 steps, seen on a 300-step drawer task that ran out a few steps short).
            # Where nothing stands within the held thing's width under the slanted line (its hang and the clearance kept
            # as on the level way), the hand goes up and across at once, from as low as that allows; only as far up
            # straight first as it takes for that line to be clear. Not where the slanted way passes past the arm's
            # easy reach (as for the level way, below)
            lim_ = float(os.environ.get("K9D_STRETCH_PATH", "0.69"))
            for dz in np.arange(0.0, z_safe - cur[2] - 0.035, 0.02):
                z0 = cur[2] + dz
                if max(self.reach(cur[:2] + (xy_ - cur[:2]) * f, z0 + (z_safe - z0) * f)
                       for f in np.linspace(0.0, 1.0, 9)) > lim_:
                    continue
                if self._line_clear(cur[:2], z0, xy_, z_safe, hang + clearance, width, exclude):
                    self.log(f"    transit: up and across at once" + (f" (after {100 * dz:.0f} cm straight up)" if dz >= 0.01 else ""))
                    if dz >= 0.01:
                        arm.goto([cur[0], cur[1], z0], yaw=yaw, tol=0.02, max_n=30, rtol=rt_leg, vmax=vm)
                    arm.goto([xy_[0], xy_[1], z_safe], yaw=yaw, tol=0.025, max_n=70, rtol=rt_across, vmax=vm)
                    arm.goto([xy_[0], xy_[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)
                    return
        if z_safe > cur[2] + 0.01:
            first = np.array([cur[0], cur[1], z_safe])
            if self.reach(cur[:2], cur[2]) < 0.38:           # folded close to the base: rise while moving out
                r = cur[:2] - self.base_xy
                first[:2] += r / (np.linalg.norm(r) + 1e-9) * min(0.08, np.linalg.norm(np.asarray(xy) - cur[:2]))
            elif self.reach(cur[:2], z_safe) > float(os.environ.get("K9D_STRETCH", "9")) and self._too_far_in(cur, z_safe) > 0.005:
                # version 2: far out, rising straight up stretches the arm to its elbow stop, where it can no longer
                # steer (it then stalls there: "stopped 0.3 m short"). Rise while coming in toward the base instead
                r = cur[:2] - self.base_xy
                rn = float(np.linalg.norm(r)) + 1e-9
                sh_z = self.base_z + self.SHOULDER_Z
                v = z_safe + self.WRIST_UP - sh_z
                h_ok = float(np.sqrt(max(0.0, 0.65 ** 2 - v ** 2)))
                d_in = float(np.clip(rn - h_ok, 0.0, 0.14))       # v2: only as far in as needed (was at least 3 cm)
                first[:2] -= r / rn * d_in
                self.log(f"    transit: far out ({self.reach(cur[:2], z_safe):.2f} m): rising while coming {d_in * 100:.0f} cm in")
            if self.fast() and os.environ.get("K9D_HURRY_LOOSE", "0") != "0" and float(first[2]) > cur[2] + 0.05:
                # (DEV option, off: the rise aims 3 cm past its height and counts as done within 3.5 cm. Tested: 2/7 vs
                # 3/7 on the drawer + bowl task; the rim-held bowl was jolted out of the fingers once)
                arm.goto([first[0], first[1], float(first[2]) + 0.03], yaw=yaw, tol=0.035, max_n=40, rtol=rt_leg, vmax=vm)
            else:
                arm.goto(first, yaw=yaw, tol=0.02, max_n=40, rtol=rt_leg, vmax=vm)
            cur = arm.pos()
        # version 2: the way across must not pass where the arm would stand straight (far out and high): if it would,
        # go down here first to the lowest height that still clears everything on the way
        hz = max(z_safe, cur[2])
        worst = max(self.reach(cur[:2] + (np.asarray(xy) - cur[:2]) * f, hz) for f in np.linspace(0.0, 1.0, 9))
        z_min = max(top + hang + clearance, z_end)
        if worst > float(os.environ.get("K9D_STRETCH_PATH", "0.69")) and hz > z_min + 0.02:
            self.log(f"    transit: the way across at z {hz:.2f} reaches {worst:.2f} m: going down to z {z_min:.2f} first")
            arm.goto([cur[0], cur[1], z_min], yaw=yaw, tol=0.02, max_n=30, rtol=rt_leg, vmax=vm)
            cur = arm.pos()
            z_safe = z_min
        if z_safe - z_end > 0.03 and self._line_clear(cur[:2], z_safe, np.asarray(xy), z_end, hang + clearance, width, exclude):
            # nothing under the slanted way down: go across and down at once
            arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=80, rtol=0.06, vmax=vm)
            return
        # (DEV option, off: the way across counts as done within 4 cm when short of time)
        arm.goto([xy[0], xy[1], z_safe], yaw=yaw, tol=0.04 if (self.fast() and os.environ.get("K9D_HURRY_LOOSE", "0") != "0")
                 else 0.025, max_n=70, rtol=rt_across, vmax=vm)
        arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)

    def _overhang(self, rise):
        """What a thing in the hand could meet on its way straight up by `rise` (as the cameras saw the scene last):
        (those points, the points standing at its own height now, its middle, its radius, a counter of the points over
        a given middle). None when nothing is above anywhere near."""
        H = self.held_points() if self.held else np.zeros((0, 3))
        S = self.S
        if not len(S) or len(H) < 5:
            return None
        hc = (H[:, :2].min(0) + H[:, :2].max(0)) / 2
        hr = float(np.max(np.linalg.norm(H[:, :2] - hc, axis=1)))
        cur = self.arm.pos()
        zb, zt = float(H[:, 2].min()), float(max(H[:, 2].max(), cur[2] + 0.02))
        O = S[np.linalg.norm(S[:, :2] - hc, axis=1) < hr + 0.26]
        if not len(O):
            return None
        dh, _ = cKDTree(H).query(O, k=1, distance_upper_bound=0.02)
        O = O[~np.isfinite(dh)]                              # not the held thing itself (seen under the hand)
        over = O[(O[:, 2] > zt + 0.012) & (O[:, 2] < zt + rise + 0.01)]      # what could be met on the way up
        if len(over) < 5:
            return None
        band = O[(O[:, 2] > zb - 0.004) & (O[:, 2] < zt + 0.012)]             # what stands at its own height now

        def n_over(c):
            return int(np.sum(np.linalg.norm(over[:, :2] - np.asarray(c)[:2], axis=1) < hr + 0.015))
        return over, band, hc, hr, n_over

    def _out_from_under(self, z_safe):
        """v2 (general): before rising with a thing in the hand, the space straight above it must be free. Under an
        overhang (an open drawer, a shelf; seen: a bowl taken out to an easy reach ended under the open top drawer, was
        lifted into the drawer's floor and knocked out of the fingers, on every layout of that task) the hand first
        moves sideways at its present height to the nearest spot from where the way up is free. The place's own
        target counts too (it may be what hangs over). Returns True if the hand was moved."""
        arm = self.arm
        cur = arm.pos()
        rise = float(z_safe - cur[2])
        oh = self._overhang(rise)
        if oh is None:
            return False
        over, band, hc, hr, n_over = oh
        n0 = n_over(hc)
        if n0 < 5:
            return False
        if os.environ.get("K9D_DEBUG_OVER"):
            m_ = np.linalg.norm(over[:, :2] - hc, axis=1) < hr + 0.015
            H_ = self.held_points()
            np.savez("/tmp/dump/over_dbg.npz", S=self.S, H=H_, over=over[m_], cur=cur, C=getattr(self, "_lift_look").C if getattr(self, "_lift_look", None) is not None else np.zeros((0, 3)), P=getattr(self, "_lift_look").P if getattr(self, "_lift_look", None) is not None else np.zeros((0, 3)))
            print(f"    OVER n {n0} hand {np.round(cur, 3)} held c {np.round(hc, 3)} r {hr:.3f} z {H_[:, 2].min():.3f}..{H_[:, 2].max():.3f} | over x "
                  f"{over[m_, 0].min():.3f}..{over[m_, 0].max():.3f} y {over[m_, 1].min():.3f}..{over[m_, 1].max():.3f} z {over[m_, 2].min():.3f}..{over[m_, 2].max():.3f}")
        best = None
        for d in np.arange(0.02, 0.221, 0.02):
            for a in np.linspace(0, 2 * np.pi, 16, endpoint=False):
                v = np.array([np.cos(a), np.sin(a)])
                c = hc + v * d
                if n_over(c) >= 3:
                    continue
                hand = cur[:2] + v * d
                if not (0.34 < self.reach(hand, cur[2]) < 0.72):
                    continue
                if len(band):
                    q = band[:, :2] - hc
                    tt = np.clip(q @ v, 0, d)
                    if np.any(np.linalg.norm(q - np.outer(tt, v), axis=1) < hr + 0.01):
                        continue                              # something in the way of the sideways move
                key = (d, float(np.linalg.norm(hand - self.base_xy)))
                if best is None or key < best[0]:
                    best = (key, hand, d)
            if best is not None:
                break
        if best is None:
            self.log(f"    transit: something hangs over the held thing ({n0} points up to {100 * rise:.0f} cm above it) "
                     f"and no free spot is near: rising here")
            return False
        _, hand, d = best
        self.log(f"    transit: something hangs over the held thing ({n0} points within {100 * rise:.0f} cm above it): "
                 f"{100 * d:.0f} cm sideways to ({hand[0]:.3f},{hand[1]:.3f}) before rising")
        arm.goto([hand[0], hand[1], cur[2]], yaw=arm.yaw(), tol=0.012, max_n=30, rtol=0.2, vmax=0.6)
        return True

    def _line_clear(self, a, za, b, zb, below, width, exclude):
        """Does the straight way from (a, za) to (b, zb) keep `below` m above everything (within width sideways)?"""
        S = self.others(exclude)
        if not len(S):
            return True
        tree = cKDTree(S[:, :2])
        F = self._foot_offsets() if self._foot_on() else None
        for f in np.linspace(0.0, 1.0, 13):
            q = a + (b - a) * f
            z = za + (zb - za) * f
            if F is not None:
                # v2: under the held thing's own outline there (see obstacle_top)
                hits = tree.query_ball_point(q[:2] + F, float(os.environ.get("K9D_FOOT_MARGIN", "0.03")))
                idx = sorted({i for h_ in hits for i in h_})
            else:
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
        sc = self.look(cams=("robot0_eye_in_hand",))
        self.grow_entity(name, sc)

    def measure_held_rgb(self):
        """Colour version: where the held thing really sits in the fingers, from one hand-camera picture: its outline
        (it hangs right under the camera) meets the plane of its top (known from its model) at its true place. The
        model taken before the grasp (a bowl's middle from a part of its rim) and the slide while the fingers close
        put it 1-2 cm off (seen: bowls set down 1.3-2 cm beside the spot); the model is moved to the outline's middle."""
        if self.rgbd is None or not self.held or os.environ.get("K9D_RGB_HELD_FIX", "1") == "0":
            return
        import rgbflat, rgbmarks, rgbdepth
        v = rgbdepth.view_of(self.env, rgbdepth.WRIST)
        rob = rgbmarks.robot_pixels(self.sim, v)
        H = self.held_points()
        own = H[: len(H) // 2]
        z_top = float(np.percentile(own[:, 2], 95))
        r = rgbflat.silhouette_centre(v, own, z_top, rob=rob)
        if r is None:
            self.log("  held (colour): its outline is not clear in the hand camera's picture: model kept")
            return
        cxy, rad, npx, res = r
        top = own[own[:, 2] > z_top - 0.012]
        mc = (top[:, :2].min(0) + top[:, :2].max(0)) / 2
        dlt = cxy - mc
        if np.linalg.norm(dlt) > float(os.environ.get("K9D_RGB_HELD_MAX", "0.04")) or res > 0.008:
            self.log(f"  held (colour): outline middle {100 * np.linalg.norm(dlt):.1f} cm from the model's (fit {1000 * res:.1f} mm): not used")
            return
        gp, yaw = self.arm.pos(), self.arm.yaw()
        c, s_ = np.cos(yaw), np.sin(yaw)
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        Hn = H + np.array([dlt[0], dlt[1], 0.0])
        self.held["local"] = (Hn - gp) @ Rz
        self.log(f"  held (colour): its outline seen from the hand camera puts it {100 * dlt[0]:.1f},{100 * dlt[1]:.1f} cm from "
                 f"the model: model moved (r {100 * rad:.1f} cm)")

    def look_at_entity(self, name, why=""):
        """Colour version: look at a thing from straight above it with the hand empty (nothing held hides it), once:
        the first look often saw a target at the edge of the hand camera's picture, and with a thing held the target
        is hidden under it (a held bowl hides a 20+ cm wide disc of the table from the hand camera)."""
        if self.rgbd is None or self.held or name not in self.ent:
            return
        seen = getattr(self, "_seen_above", set())
        if name in seen:
            return
        self._seen_above = seen | {name}
        e = self.ent[name]
        if not len(e.P):
            return
        c = (e.P[:, :2].min(0) + e.P[:, :2].max(0)) / 2
        cur = self.arm.pos()
        # the hand camera sits ~5 cm out along the hand from the fingers: from where the camera looks straight at it
        cam_off = np.zeros(2)
        try:
            K_, T_ = __import__("perceive")._intrinsics(self.sim, "robot0_eye_in_hand", 256, 256)
            cam_off = (T_[:2, 3] - cur[:2])
        except Exception:
            pass
        xy = c - cam_off
        top = float(np.percentile(e.P[:, 2], 95))
        z = max(cur[2], top + float(os.environ.get("K9D_LOOK_ABOVE_H", "0.22")))
        if np.linalg.norm(xy - cur[:2]) < 0.04 and abs(z - cur[2]) < 0.05:
            return
        self.log(f"  {name}: a look at it from above with the hand empty{(' (' + why + ')') if why else ''}")
        self.transit(xy, z, self.arm.yaw())
        sc = self.refresh()
        n0 = len(e.P)
        self.grow_entity(name, sc)
        self.log(f"    {name}: {n0} -> {len(e.P)} points")
        if getattr(self, "_last_view", None) is not None:
            self._above_view = getattr(self, "_above_view", {})
            self._above_view[name] = self._last_view

    def grow_entity(self, name, sc, margin=None):
        """The entity's points, completed from a new look: the new view's segments that are mostly made of the old
        points join it (within margin of its old extent). The colour version's first look often saw a thing at the
        edge of the hand camera's picture only in part (a plate 12 of its 20 cm): there the margin is wider."""
        e = self.ent[name]
        if margin is None:
            margin = float(os.environ.get("K9D_GROW_RGB", "0.07")) if self.rgbd is not None else 0.025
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
        # v2 (general): a movable thing seen only in part when the task began (its shape from the planner's frame fitted
        # poorly, or what was matched is much smaller than that shape: seen, a 2.4 cm sliver of a 6.6 cm can, the
        # rest hidden; the grasp was planned 2.7 cm off its middle, twice). From near, a segment that holds only a
        # little of the old points may be the whole thing: it joins if the whole then stays within the thing's size
        ref_ext = getattr(e, "ref_ext", None)
        cur_ext = np.ptp(e.P, axis=0)
        partial = (ref_ext is not None and os.environ.get("K9D_GROW_PARTIAL", "1") != "0"
                   and any(k_ in e.kind.lower() for k_ in ("bowl", "plate", "mug", "cup", "ramekin", "bottle", "can", "box",
                                                            "carton", "jar", "book", "moka", "pan", "fruit"))
                   and (getattr(e, "fit", 1.0) < float(os.environ.get("K9D_GROW_PARTIAL_FIT", "0.7"))
                        or float(max(cur_ext[0], cur_ext[1])) < 0.7 * float(max(ref_ext[0], ref_ext[1]))
                        # (v2: or a sliver of it: a box seen as a 0.6 cm strip of its 4 cm side, seen)
                        or (float(min(ref_ext[0], ref_ext[1])) > 0.02
                            and float(min(cur_ext[0], cur_ext[1])) < 0.5 * float(min(ref_ext[0], ref_ext[1])))))
        for k in np.unique(labs[labs > 0]):
            inseg = np.where(sc.lab == k)[0]
            frac = np.isin(inseg, j).mean()
            if frac > 0.4:
                keep.append(k)
            elif partial and frac > 0.1:
                U = np.vstack([e.P, sc.P[inseg]])
                eu = np.ptp(U, axis=0)
                if (float(max(eu[0], eu[1])) <= float(max(ref_ext[0], ref_ext[1])) + 0.015
                        and float(eu[2]) <= float(ref_ext[2]) + 0.015):
                    keep.append(k)
                    self.log(f"  {name}: seen only in part before ({100 * float(max(cur_ext[0], cur_ext[1])):.1f} of "
                             f"{100 * float(max(ref_ext[0], ref_ext[1])):.1f} cm); a segment of the near look that holds "
                             f"{100 * frac:.0f}% of it fits its size: taken as the rest of it")
        if keep:
            newP = sc.P[np.isin(sc.lab, keep)]
            lo, hi = e.P.min(0) - margin, e.P.max(0) + margin
            if partial:
                # (the window may grow to the thing's whole size: the part seen can be at one edge of it)
                spare = np.maximum(np.asarray(ref_ext, float) - cur_ext, 0.0)
                lo, hi = e.P.min(0) - np.maximum(margin, spare), e.P.max(0) + np.maximum(margin, spare)
            newP = newP[np.all(newP > lo, axis=1) & np.all(newP < hi, axis=1)]
            if len(newP) > 10:
                if self.rgbd is not None and len(newP) > 0.6 * len(e.P):
                    # colour version: a nearer look measures better than the first one (depth error grows with the
                    # square of the distance): the new points replace the old ones
                    e.P = np.unique(np.round(newP / 0.003).astype(np.int64), axis=0) * 0.003
                else:
                    e.P = np.unique(np.round(np.concatenate([e.P, newP]) / 0.003).astype(np.int64), axis=0) * 0.003

    def pick(self, name, tries=2, insert_side=None):
        self.arm.tilt_R = None
        if getattr(self, "_unsure", {}).get(name) is not None and os.environ.get("K9D_FOLLOW_PUSH", "1") != "0":
            # v2: pushed earlier but not seen then (the hand hid it): look for it along that push now
            P0_, d_, tr_ = self._unsure.pop(name)
            self.refresh()
            self._unsure_retry = True
            try:
                self.follow_push(name, P0_, d_, tr_)
            finally:
                self._unsure_retry = False
        return self._pick(name, tries=tries, insert_side=insert_side)

    def arm_clear_yaw(self, p, yaw, S, name="", allow_flip=True):
        """v2 (general): the arm itself must fit where the hand goes. The same grasp can be made with the hand turned
        half round (the fingers swap); the wrist and forearm then stand on the other side of it. Seen: the forearm came
        down on a cabinet's top edge beside the thing (72 N), the hand stopped 2.7 cm short, the next side was tried and
        the time ran out. From the robot's own model and the camera points: the turn (of the two) whose forearm, wrist
        and hand touch nothing; None if neither does."""
        arm = self.arm
        if os.environ.get("K9D_ARM_HITS", "1") == "0" or not len(S):
            return yaw
        near = S[(np.linalg.norm(S[:, :2] - np.asarray(p)[:2], axis=1) < 0.45) & (S[:, 2] > p[2] + 0.03)]
        if len(near) < 5:
            return yaw
        out = []
        out_first = float((yaw + np.pi) % (2 * np.pi) - np.pi)
        for y in (yaw, yaw + np.pi):
            y = float((y + np.pi) % (2 * np.pi) - np.pi)
            res = arm.ik(np.asarray(p, float), rdown(y))
            ok = res[0] < 0.01 and res[1] < 0.08
            if (not ok and os.environ.get("K9D_NEAR_TIP", "1") != "0"
                    and self.reach(np.asarray(p)[:2], float(np.asarray(p)[2])) < float(os.environ.get("K9D_NEAR_TIP_R", "0.45"))):
                # v2 (general): near the base, pointing straight down may be past the elbow's stop where a small tip is
                # not (see _near_tip): judge this turn as it will be made (turning the hand half round instead cost
                # 40-50 steps of wrist turning, seen)
                T_ = self._near_tip(p, y, quiet=True)
                if T_ is not None:
                    res = arm.ik(np.asarray(p, float), T_ @ rdown(y), prefer="margin")
                    ok = res[0] < 0.01 and res[1] < 0.08
            if y != out_first and abs(arm.q7_pred(y, np.asarray(p)[:2])) > arm.Q7_LIM:
                ok = False                      # turned half round, the wrist would end past its stop (see best_yaw)
            if os.environ.get("K9D_DEBUG_ARM"):
                print(f"    ARM p {np.round(p, 3).tolist()} yaw {np.degrees(y):.0f} ik err {res[0]:.3f} {res[1]:.3f} q {np.round(res[3], 2).tolist()} now {np.round(arm.qnow(), 2).tolist()}")
            hits = arm.arm_hits(res[3], near) if ok else 10 ** 6
            if ok and os.environ.get("K9D_ARM_SWEEP", "0") != "0":
                # v2 (general): also on the way down to it (the hand 4 and 8 cm above): there the forearm stands higher
                # and can meet an overhang the final pose clears (seen: a bowl in a drawer under a cabinet's top - the
                # final pose read clear, the hand stopped 2.7 cm short on the way down)
                for dz_ in (0.04, 0.08):
                    q_ = np.asarray(p, float) + np.array([0.0, 0.0, dz_])
                    r_ = arm.ik(q_, rdown(y))
                    if r_[0] < 0.01 and r_[1] < 0.08:
                        hits = max(hits, arm.arm_hits(r_[3], near))
            out.append((y, hits, ok))
        # (a few points within the 8 mm margin is no collision: a forearm really coming down on a cabinet's edge
        # counted 50-230; and turning the hand half round costs 40-50 steps of wrist turning, seen)
        lim = int(os.environ.get("K9D_ARM_HITS_N", "30"))
        if out[0][1] < lim:
            return out[0][0]
        if not out[0][2] and not out[1][2] and os.environ.get("K9D_ARMCLEAR_NOIK", "1") != "0":
            # v2 (general): the arm's own solver found no pose for either turn (seen close to the base, on a low table,
            # where the arm folds tight - the grasp there then worked): that says nothing about the arm touching
            # anything, so the side is not ruled out on it
            return out[0][0]
        if allow_flip and out[1][2] and out[1][1] < lim:
            self.log(f"  {name}: with the hand this way round the forearm would touch something ({out[0][1]} points): "
                     f"turned half round instead")
            return min([out[1][0] + k * 2 * np.pi for k in (-1, 0, 1)], key=lambda y_: abs(y_ - arm.yaw()))
        self.log(f"  {name}: the arm would touch something either way round here ({out[0][1]} / "
                 f"{out[1][1] if out[1][2] else 'out of reach'} points; hand at {np.degrees(out[0][0]):.0f} deg)")
        self._armclear_last = (int(out[0][1]), int(out[1][1]) if out[1][2] else 10 ** 6)
        return None

    def _pick(self, name, tries=2, insert_side=None):
        arm = self.arm
        if self.held and self.held["name"] == name:
            return
        if self.held:
            raise SkillError(f"already holding {self.held['name']}")
        e = self.ent[name]
        blocked = list(getattr(self, "_pick_avoid", {}).pop(name, []))     # v2: sides found blocked beforehand
        slipped = False
        for attempt in range(tries):
            self.relocate(name)
            S = self.others(exclude=(name,))
            g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z, cur_yaw=self.arm.yaw())
            p = g["p"].copy()
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            for it_ in range(3):
                # v2: a side where the arm itself would not fit is not tried at all (see arm_clear_yaw). Only where
                # there are other sides to choose from (a round rim); a box is pinched the one way it fits the hand.
                # Another side of a rim first; the hand turned half round (slow) only as the last way out
                y_ = self.arm_clear_yaw(p, yaw, S, name, allow_flip=(g.get("kind") != "rim" or it_ == 2))
                if y_ is not None:
                    yaw = y_
                    break
                if g.get("kind") != "rim":
                    break
                # v2 (general): only that side (12 deg either way), not a third of the rim: the forearm touching a
                # cabinet's edge at one side says little about the sides next to it (seen: the near side of a bowl in
                # an open drawer read 35 points, one over the limit; the whole near half was ruled out and it was taken
                # from the far side, 0.81 m out, where the arm stood straight and the task ran out of steps)
                # (only when it is a near thing: a few points over the limit. A forearm well into something there is
                # in it at the sides next to it as well - seen: three neighbouring sides tried one after another, all
                # blocked, then a grasp that stopped short, and the task ran out of steps)
                n_hit = min(getattr(self, "_armclear_last", (10 ** 6, 10 ** 6)))
                near_ = n_hit < 2 * int(os.environ.get("K9D_ARM_HITS_N", "30"))
                # (25 deg either way: the arm's model of what it touches misses some of it - a side 15 deg from a
                # blocked one passed the check and the hand stopped 2.7 cm short there, seen)
                blocked.append((float(g["yaw"]), "narrow", float(os.environ.get("K9D_ARMCLEAR_DEG", "25")))
                               if (os.environ.get("K9D_ARMCLEAR_NARROW", "1") != "0" and near_) else float(g["yaw"]))
                g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z, cur_yaw=self.arm.yaw())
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
            xy_h = p[:2].copy()
            rmax = float(os.environ.get("K9D_HOVER_REACH", "0.70"))
            if rmax > 0 and self.reach(xy_h, hover) > rmax:
                # v2 (general): still past easy reach (the far side of a bowl in an open drawer, 0.75 m): the arm stood
                # straight against its elbow stop there, and from that pose it could not steer back in toward the base
                # (stalled 70 of the task's 220 steps when the closer look moved the grasp to the near side). Look from
                # a little nearer the base: the hand camera still sees it
                r_ = xy_h - self.base_xy
                rn_ = float(np.linalg.norm(r_)) + 1e-9
                d_ = 0.0
                while d_ < 0.10 and self.reach(xy_h - r_ / rn_ * d_, hover) > rmax:
                    d_ += 0.01
                xy_h = xy_h - r_ / rn_ * d_
                self.log(f"  {name}: looking from {100 * d_:.0f} cm nearer the base (above it is past easy reach)")
            self.transit(xy_h, hover, yaw, exclude=(name,))
            self.closeup(name)
            S = self.others(exclude=(name,))
            g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z, cur_yaw=self.arm.yaw())
            p = g["p"].copy()
            if os.environ.get("K9D_DUMP_PLATE") and "plate" in e.kind.lower():      # DEVELOPMENT ONLY (never in a real run)
                try:
                    E_ = getattr(arm, "E", None)
                    tp_ = {n_: np.array(E_.sim.data.body_xpos[i_]) for n_, i_ in E_.obj_body_id.items()} if E_ is not None else {}
                    np.savez(f"{os.environ['K9D_DUMP_PLATE']}_{os.getpid()}_{arm.t}.npz", P=e.P, S=S, gp=g["p"], gc=g.get("center"),
                             gR=g.get("R"), gyaw=g["yaw"], truth=tp_.get("plate_1", np.zeros(3)), base=self.base_xy)
                except Exception as ex_:
                    self.log(f"    (dump-plate failed: {ex_})")
            if g.get("tilt") and "plate" in e.kind.lower():
                # the tipped pinch holds a plate longer, for a high lift onto something; for a short low carry the
                # plain rim pinch is surer to catch it
                nt = getattr(self, "next_target", None)
                high = nt in self.ent and float(np.percentile(self.ent[nt].P[:, 2], 90)) > self.table_z + 0.04
                self._plate_high = getattr(self, "_plate_high", {})
                self._plate_high[name] = bool(high)
                if os.environ.get("K9D_PLATE_TILT_HIGH", "0") == "0":
                    # v2 (general; fix 25, 3 Dec): the plain rim pinch for every plate lift, high targets too. The
                    # tipped pinch failed to take the plate on 15 of 27 dev layouts (the tipped hand stopped ~2 cm
                    # short, or closed on nothing, on the sides the arm cannot hold it tipped); the plain one, on the
                    # same layouts, lifted it onto a cabinet's top on 16 of 27 (11 gained, 7 lost: those slipped out on
                    # the high carry). Low targets already took the plain pinch (onto a stove: every round)
                    high = False
                if (attempt > 0 and getattr(self, "_tip_tried", {}).get(name)
                        and os.environ.get("K9D_PLATE_TIP_FALLBACK", "0") != "0"):
                    # (option, off: after a failed tipped try, the plain pinch on the next side. Tested on the 14
                    # layouts where the tipped pinch failed: 5 of 14 (the failed tipped try costs ~100 steps and can
                    # push the plate; the plain pinch from the start: 13 of 14). NOT KEPT)
                    high = False
                    self.log(f"  {name}: the tipped pinch did not take it: the plain rim pinch this time")
                if not high and (os.environ.get("K9D_PLATE_TILT_ALL", "0") != "1" or getattr(self, "_tow_only", False)):
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=None, cur_yaw=self.arm.yaw())
                    g["tilt"] = 0.0
                    p = g["p"].copy()
                    dd_ = float(os.environ.get("K9D_PLATE_PLAIN_DEEP", "0"))
                    if attempt == 0 and dd_ > 0:
                        # (option, off: the first plain try 6 mm deeper, as deep as the retry. The fingers still close
                        # 37-39 mm apart and the wide-pinch rule below lets go anyway: 0 of 10. NOT KEPT)
                        p[2] -= dd_
            lo_, hi_ = e.P.min(0), e.P.max(0)
            if not hasattr(self, "_stand_dims"):
                self._stand_dims = {}
            self._stand_dims[name] = (float(hi_[2] - max(lo_[2], self.table_z)), float(max(hi_[0] - lo_[0], hi_[1] - lo_[1])))
            if g.get("center") is not None:
                self.log(f"  rim centre ({g['center'][0]:.3f},{g['center'][1]:.3f}) R {g['R']:.3f}")
            self.log(f"  sweep {g.get('sweep')} want {want}") if g.get("kind") == "pinch" else None
            if g.get("chord") is not None:
                self.log(f"  {name} is wider than the hand opens: chord pinch, {100 * g['chord_w']:.1f} cm across, off its middle")
            self.log(f"  grasp plan {name}: {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} "
                     f"w={g.get('width')} obj x {lo_[0]:.3f}..{hi_[0]:.3f} y {lo_[1]:.3f}..{hi_[1]:.3f} z {lo_[2]:.3f}..{hi_[2]:.3f} n={len(e.P)}")
            Q = self.wedged(name, g) if attempt == 0 and not getattr(self, "_slid", {}).get(name) else None
            if Q is not None and os.environ.get("K9D_PINCH_SHIFT", "1") != "0":
                g2 = self.shift_pinch(name, g)
                if g2 is not None:
                    g, Q = g2, None
                    p = g["p"].copy()
            if Q is not None:
                self._slid = getattr(self, "_slid", {})
                self._slid[name] = True
                if self.slide_free(name, Q):
                    S = self.others(exclude=(name,))
                    hover = max(g["p"][2] + 0.12, g["top"] + 0.10)
                    self.transit(footprint_centre(e.P), hover, arm.yaw(), exclude=(name,))
                    self.closeup(name)
                    S = self.others(exclude=(name,))
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z, cur_yaw=self.arm.yaw())
                    p = g["p"].copy()
                    self.log(f"  grasp plan {name} (after pushing it free): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} w={g.get('width')}")
            H = self.hand_hits_g(name, g) if (os.environ.get("K9D_MAKE_ROOM") and attempt == 0 and Q is None
                                            and not getattr(self, "_pushed", {}).get(name)) else None
            if H is not None and np.ptp(e.P[:, 2]) < 0.2 and float(np.max(np.ptp(e.P[:, :2], axis=0))) < 0.16:
                self._pushed = getattr(self, "_pushed", {})
                self._pushed[name] = True
                if self.push_away(name, H):
                    hover = max(g["p"][2] + 0.12, g["top"] + 0.10)
                    self.transit(footprint_centre(e.P), hover, arm.yaw(), exclude=(name,))
                    self.closeup(name)
                    S = self.others(exclude=(name,))
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z, cur_yaw=self.arm.yaw())
                    p = g["p"].copy()
                    self.log(f"  grasp plan {name} (after making room): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} w={g.get('width')}")
            if attempt == 1:
                p[2] -= 0.006
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            y_ = self.arm_clear_yaw(p, yaw, self.others(exclude=(name,)), name)
            if (y_ is None and g.get("kind") == "rim" and attempt == 0
                    and os.environ.get("K9D_REPLAN_ARMCLEAR", "1") != "0"):
                # v2 (general): the closer look shows the arm would run into something on this side: another side now,
                # before the hand goes down there (seen: the hand went down anyway, stopped 1.5 cm short, the next side
                # was taken from there, and the task ran out of steps 1.6 cm above the plate)
                n_hit = min(getattr(self, "_armclear_last", (10 ** 6, 10 ** 6)))
                near_ = n_hit < 2 * int(os.environ.get("K9D_ARM_HITS_N", "30"))
                g0, p0_, yaw0 = g, p.copy(), yaw
                blocked.append((float(g["yaw"]), "narrow", float(os.environ.get("K9D_ARMCLEAR_DEG", "25"))) if near_
                               else float(g["yaw"]))
                g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped,
                                 table_z=self.table_z, cur_yaw=self.arm.yaw())
                p = g["p"].copy()
                yaw = arm.best_yaw(g["yaw"], at=p[:2])
                y_ = self.arm_clear_yaw(p, yaw, self.others(exclude=(name,)), name)
                n2 = min(getattr(self, "_armclear_last", (10 ** 6, 10 ** 6))) if y_ is None else 0
                if y_ is None and n2 >= n_hit:
                    g, p, yaw = g0, p0_, yaw0           # no better: back to the first one
                    blocked.pop()
                self.log(f"  grasp plan {name} (another side, the arm clear of things): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) "
                         f"yaw={np.degrees(g['yaw']):.0f}")
            if y_ is not None:
                yaw = y_
            if (g.get("kind") == "pinch" and attempt == 0 and attempt + 1 < tries and os.environ.get("K9D_ROOM_FIRST", "0") != "0"
                    and not getattr(self, "_pushed", {}).get(name)
                    and np.ptp(e.P[:, 2]) < 0.2 and float(np.max(np.ptp(e.P[:, :2], axis=0))) < 0.16):
                # (DEV option, off: tested on the cheese-into-drawer task, 0/2 - the push itself had to come down between the
                # box and the drawer's front and took 140 steps) what the room-after-a-block rule below does, before the first try when the hand's housing
                # would plainly come down on something (many points well above the fingers' height): a box is pinched
                # across its narrow side only, and the try would stop where the block is (seen: 15 cm short on an opened
                # drawer's front beside a cream cheese box, ~60 steps lost, then the push, then out of steps)
                H0_ = self.hand_hits_g(name, g)
                if H0_ is not None:
                    nh0_ = int(np.sum(H0_[:, 2] - float(g["p"][2]) > 0.06))
                    if nh0_ >= int(os.environ.get("K9D_ROOM_FIRST_N", "30")):
                        self._pushed = getattr(self, "_pushed", {})
                        self._pushed[name] = True
                        self.log(f"  {name}: the hand's housing would come down on something next to it ({nh0_} points well "
                                 f"above the fingers): making room first")
                        if self.push_away(name, H0_, dist=self.room_needed(g, H0_)):
                            continue                  # plan the pinch again where it now lies
            arm.tilt_R = None
            tipR = (self._near_tip(p, yaw, name) if (os.environ.get("K9D_NEAR_TIP", "1") != "0"
                    and not (g.get("tilt") and self.reach(p[:2], p[2]) > 0.45)) else None)   # (far: not a plate's own tipped pinch)
            if tipR is not None:
                arm.tilt_R = tipR
            if os.environ.get("K9D_DEBUG_GRASP"):     # (development only)
                import sys as _sys
                print(f"    (dbg-grasp) {name} attempt {attempt} yaw plan {np.degrees(g['yaw']):.0f} chosen {np.degrees(yaw):.0f} "
                      f"armclear {None if y_ is None else round(float(np.degrees(y_)))} near-tip {'yes' if tipR is not None else 'no'} "
                      f"p {np.round(p, 3).tolist()} hand now {np.round(arm.pos(), 3).tolist()} q {np.round(arm.qnow(), 2).tolist()}",
                      file=_sys.stderr, flush=True)
            if (g.get("kind") == "rim" and os.environ.get("K9D_RIM_REACH", "1") != "0" and tipR is None
                    and not self.reach_ok(p, rdown(yaw), margin=0.03)):
                # v2 (general): far out, the deeper rim pinch can lie past what the arm reaches with its elbow bent (the
                # hand then stops short and the next side is tried, seen); a pinch up to 1.2 cm higher still holds
                for dz in (0.006, 0.012):
                    q_ = p + np.array([0.0, 0.0, dz])
                    if self.reach_ok(q_, rdown(yaw), margin=0.03):
                        self.log(f"  {name}: the pinch {100 * dz:.1f} cm higher (deeper is past an easy reach)")
                        p = q_
                        break
            want = min(0.08, g.get("sweep", g["width"]) + 0.024) if g.get("kind") in ("pinch", "handle") and g.get("width") else None
            if abs((yaw - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > np.radians(10):
                cur = arm.pos()                   # turn the hand up here, clear of everything, before going down
                arm.goto([p[0], p[1], self._reach_z(p, yaw, max(cur[2], p[2] + 0.08), name)], yaw=yaw, tol=0.01, max_n=25,
                         rtol=0.05, open_to=want)
            arm.goto([p[0], p[1], self._reach_z(p, yaw, p[2] + 0.05, name)], yaw=yaw, tol=0.01, max_n=40, rtol=0.06,
                     open_to=want, xy_first=True)
            tight = g.get("kind") == "pinch" and g.get("sweep") is not None and g["sweep"] > 0.052
            if g.get("kind") == "pinch":    # centre precisely just above it (the arm drifts at long reach), then go down
                zc = max(p[2] + 0.02, g["top"] + 0.037)
                arm.goto([p[0], p[1], zc], yaw=yaw, tol=0.002 if tight else 0.003, max_n=30 if tight else 25,
                         vmax=0.4, rtol=0.03, settle=3 if tight else 2, open_to=want)
            tip_air = bool(g.get("tilt") and "plate" in e.kind.lower() and os.environ.get("K9D_PLATE_TIP_AIR", "1") != "0")
            if tip_air:
                self._tip_tried = getattr(self, "_tip_tried", {})
                self._tip_tried[name] = True
                # v2 (general, a thin flat thing's tipped pinch): part-close and tip the hand in the air just above the
                # spot, set it there to the mm, then straight down onto it. Tipped at the bottom, with the fingers open
                # wide and already resting on the table and the plate's floor, the outer finger pressed on the table
                # and pushed the hand 8-15 mm up and aside; the inner finger then passed over the rim (seen on 3 of 5
                # layouts: closed on nothing, 100 steps lost). (v2: on by default: plate onto a cabinet's top 4/8 vs 1/8 on
                # 8 layouts, the 5 other plate tasks unchanged, 40/40 same outcomes; traced: tipped at the bottom, the outer
                # finger pressed on the table with ~40 N and the hand slid 1.7 cm aside)
                oa_ = float(os.environ.get("K9D_PLATE_AIR_OPEN", "0.03"))
                tin_ = float(os.environ.get("K9D_PLATE_TIP_IN", "0"))
                if tin_ > 0 and g.get("out") is not None:
                    # (option, general: the tipped pinches that held had closed 3-5 mm inside the planned spot, toward
                    # the plate's middle; held exactly on the spot they missed. Aim that much inside)
                    o2_ = np.asarray(g["out"], float)[:2]
                    p[:2] = p[:2] - o2_ / (np.linalg.norm(o2_) + 1e-9) * tin_
                    self.log(f"  {name}: tipped pinch aimed {1000 * tin_:.0f} mm inside the rim spot")
                arm.set_opening(oa_)
                xa_ = np.array([np.cos(yaw), np.sin(yaw)])
                tgt_a = -g["tilt"] if xa_ @ g["out"] > 0 else g["tilt"]
                pa = np.array([p[0], p[1], p[2] + float(os.environ.get("K9D_PLATE_TIP_DZ", "0.025"))])
                if os.environ.get("K9D_DEBUG_TIP_IK"):         # (development: can the arm hold the tipped pose here?)
                    import sys as _sys
                    for yy_ in (yaw, yaw + np.pi):
                        xa2_ = np.array([np.cos(yy_), np.sin(yy_)])
                        tg2_ = -g["tilt"] if xa2_ @ g["out"] > 0 else g["tilt"]
                        c2_, s2_ = np.cos(tg2_), np.sin(tg2_)
                        R2_ = rdown(yy_) @ np.array([[c2_, 0.0, s2_], [0.0, 1.0, 0.0], [-s2_, 0.0, c2_]])
                        for pp_, nm_ in ((pa, "above"), (p, "at")):
                            try:
                                e_, r_, m_, q_ = arm.ik(pp_, R2_, prefer="margin")
                                e2_, r2_, m2_, q2_ = arm.ik(pp_, R2_, prefer="near")
                                print(f"    (tip-ik) yaw {np.degrees(yy_):.0f} tilt {np.degrees(tg2_):.0f} {nm_}: margin-sol err {e_:.3f} "
                                      f"rerr {r_:.3f} margin {m_:.2f} | near-sol err {e2_:.3f} rerr {r2_:.3f} margin {m2_:.2f} "
                                      f"q {np.round(q2_, 2).tolist()} | now q {np.round(arm.qnow(), 2).tolist()} chosen {yy_ == yaw}",
                                      file=_sys.stderr, flush=True)
                            except Exception as ex_:
                                print(f"    (tip-ik) failed {ex_}", file=_sys.stderr, flush=True)
                arm.goto(pa, yaw=yaw, tol=0.004, max_n=30, vmax=0.5, rtol=0.05, open_to=oa_)
                # (the turn of the hand is commanded at full rate whatever vmax says, the hold of its place only up to
                # vmax: at a slow vmax, far out, the turn carried the hand 1-3 cm off the spot and down onto the table
                # while "holding" there, seen; K9D_PLATE_TIP_VMAX gives the hold the same authority as the turn)
                tv_ = os.environ.get("K9D_PLATE_TIP_VMAX")
                stable_ = os.environ.get("K9D_PLATE_TIP_STABLE", "0") != "0"
                # (v2, option: traced far out, a plate's tipped pinch: turned 12.5 deg a stage, the turn carried the hand
                # 1.2-2.6 cm off the spot and down onto the table though no joint was near its stop; in 6 stages of ~4 deg
                # it stayed within 2 mm. The hold after it then chased the last 2-5 deg and the carried-over integral
                # term pushed the hand 1-3 cm away again: held loosely in angle, with the integral started afresh)
                ns_ = 6 if stable_ else int(os.environ.get("K9D_PLATE_TIP_STAGES", "2"))
                for f_ in [(k_ + 1) / ns_ for k_ in range(ns_)]:
                    arm.tilt = tgt_a * f_
                    arm.goto(pa, yaw=yaw, tol=0.003, max_n=5 if stable_ else int(os.environ.get("K9D_PLATE_TIP_N", "6")),
                             rtol=0.02, vmax=float(tv_) if tv_ else 0.3, open_to=oa_)
                if stable_:
                    arm._I_p = None
                if os.environ.get("K9D_DEBUG_TIP_IK"):
                    import sys as _sys
                    print(f"    (tip-ik) after the tilt: hand {np.round(arm.pos(), 3).tolist()} (want {np.round(pa, 3).tolist()}) q "
                          f"{np.round(arm.qnow(), 2).tolist()} margins {np.round(arm.joint_margins(), 2).tolist()}", file=_sys.stderr, flush=True)
                arm.goto(pa, yaw=yaw, tol=0.002, max_n=12, vmax=float(tv_) if tv_ else 0.2,
                         rtol=0.12 if stable_ else float(os.environ.get("K9D_PLATE_TIP_HOLD_RTOL", "0.03")), settle=2, open_to=oa_)
                if os.environ.get("K9D_DEBUG_TIP_IK"):
                    print(f"    (tip-ik) after the hold: hand {np.round(arm.pos(), 3).tolist()} q {np.round(arm.qnow(), 2).tolist()} "
                          f"margins {np.round(arm.joint_margins(), 2).tolist()}", file=_sys.stderr, flush=True)
                dr_t = float(np.linalg.norm(arm.pos()[:2] - pa[:2]))
                if (os.environ.get("K9D_PLATE_TIP_RECENTER", "0") != "0"
                        and dr_t > float(os.environ.get("K9D_PLATE_TIP_RECENTER_D", "0.010"))):
                    # v2 (option, general: a plate's tipped pinch): tipping in the air carries the hand off the spot. A
                    # few mm is part of how this pinch works (held exactly on the spot, the descent stops on the outer
                    # finger: seen); a centimetre or more toward the plate's middle puts the low finger over the rim, and
                    # the way down stops 1.5-2.5 cm short (seen on ~1 in 3 layouts: then another side, ~100 steps). Up
                    # 1.2 cm and back over the spot first
                    cur_t = arm.pos()
                    arm.goto([cur_t[0], cur_t[1], max(cur_t[2], pa[2]) + 0.012], yaw=yaw, tol=0.004, max_n=6, rtol=0.03,
                             vmax=0.25, open_to=oa_)
                    arm.goto([pa[0], pa[1], pa[2] + 0.012], yaw=yaw, tol=0.003, max_n=10, rtol=0.03, vmax=0.2, settle=2,
                             open_to=oa_)
                    self.log(f"  {name}: the tipped hand drifted {100 * dr_t:.1f} cm off the spot: back over it before going down")
                if os.environ.get("K9D_DEBUG_TIP_IK"):
                    print(f"    (tip-ik) drift before the way down: {1000 * dr_t:.1f} mm", file=_sys.stderr, flush=True)
                if (os.environ.get("K9D_PLATE_TIP_GIVEUP", "0") != "0" and attempt + 1 < tries
                        and dr_t > float(os.environ.get("K9D_PLATE_TIP_GIVEUP_D", "0.017"))):
                    # (option, off: tipping in the air carried the hand 21-28 mm off the spot on two of the sides where
                    # the tipped pinch then failed; past 17 mm, another side. With the plain-pinch fallback: 7 of 14 of
                    # those layouts; the third failing side drifts only 14 mm. The decision comes at ~100 steps, too
                    # late for the rest. NOT KEPT)
                    self.log(f"  {name}: tipping the hand carried it {1000 * dr_t:.0f} mm off the spot (it cannot hold the "
                             f"tipped pose here): another side")
                    cur_t = arm.pos()
                    arm.goto([cur_t[0], cur_t[1], cur_t[2] + 0.03], yaw=yaw, tol=0.015, max_n=10)
                    arm.tilt = 0.0
                    blocked.append(float(g["yaw"]))
                    continue
                if os.environ.get("K9D_PLATE_TIP_CLAMP", "0") != "0" and g.get("out") is not None:
                    # v2 (option, general: a plate's tipped pinch): tipping in the air carries the hand outward, away
                    # from the plate's middle, and down. The pinch is tuned on that: on the 26 layouts where it held,
                    # the hand stood 7-15 mm out and ~10 mm down when the way down began. On the side where it drifts
                    # 20-28 mm out and 16-19 mm down (one in three layouts), the low finger met the table and the hand
                    # stopped 2 cm short (7 of 7), or the fingers closed outside the rim (5 of 6). Measured, not
                    # guessed: past 17 mm out, the hand is brought back to 12 mm out (and to 10 mm down) first
                    u_t = np.asarray(g["out"], float)[:2]
                    u_t = u_t / (np.linalg.norm(u_t) + 1e-9)
                    cur_t = arm.pos()
                    rad_t = float((cur_t[:2] - pa[:2]) @ u_t)
                    cmax_ = float(os.environ.get("K9D_PLATE_TIP_CLAMP_MAX", "0.017"))
                    if rad_t > cmax_:
                        cto_ = float(os.environ.get("K9D_PLATE_TIP_CLAMP_TO", "0.012"))
                        tz_ = max(cur_t[2], pa[2] - 0.010)
                        tgt_t = np.array([cur_t[0] - u_t[0] * (rad_t - cto_), cur_t[1] - u_t[1] * (rad_t - cto_), tz_])
                        arm.goto(tgt_t, yaw=yaw, tol=0.002, max_n=8, rtol=0.03, vmax=0.2, settle=1, open_to=oa_)
                        self.log(f"  {name}: the tipped hand went {1000 * rad_t:.0f} mm out (and {1000 * (pa[2] - cur_t[2]):.0f} mm down): "
                                 f"back to {1000 * cto_:.0f} mm out before going down")
                arm.goto(p, yaw=yaw, tol=0.003, max_n=25, vmax=0.25, settle=2, open_to=oa_)
            else:
                arm.goto(p, yaw=yaw, tol=0.004, max_n=50, vmax=0.3 if tight else (0.85 if (self.fast() and "plate" not in e.kind.lower()) else 0.6),
                         settle=2, open_to=want, xy_first=True)
            if g.get("chord") is not None:
                # v2 chord pinch: feel the way down. Fingers resting on the thing's top (the hand stops high): lift a
                # little, move the grip line 5 mm further off its middle, down again (at most 5 times)
                for k in range(5):
                    if arm.pos()[2] - p[2] < 0.010:
                        break
                    p[:2] += g["chord"] * float(os.environ.get("K9D_CHORD_STEP", "0.005"))
                    cur = arm.pos()
                    arm.goto([p[0], p[1], cur[2] + 0.012], yaw=yaw, tol=0.004, max_n=10, vmax=0.4)
                    arm.goto(p, yaw=yaw, tol=0.004, max_n=25, vmax=0.3, settle=2)
                    self.log(f"  chord pinch of {name}: fingers were resting on it; grip line {1000 * float(os.environ.get('K9D_CHORD_STEP', '0.005')) * (k + 1):.1f} mm further out, "
                             f"hand now {100 * (arm.pos()[2] - p[2]):.1f} cm above the planned depth")
            if g.get("kind") == "pinch" and 0.003 < np.linalg.norm(arm.pos()[:2] - p[:2]) < 0.012:
                arm.goto(p, yaw=yaw, tol=0.0025, max_n=10, vmax=0.25, open_to=want)

            dp = arm.pos() - p
            high_ok = 0.012 if g.get("kind") == "rim" else 0.026      # a rim needs the fingers well down its wall
            if g.get("kind") == "pinch" and os.environ.get("K9D_PINCH_LOW_HIGH", "1") != "0":
                # v2 (general): on a low thing the pads hold only what lies between them: 7 mm too high on a 1.5 cm
                # box (far out, where the hand sags and stops short) left the pads on its top edge and it slipped out
                # as the hand rose (seen). At most a third of its height too high, then once more down to the plan
                # (its height as measured: top of its points above the table, or above its lowest point when it stands
                # on something; the grasp plan carries no bottom, and the 5 cm stand-in made every box "tall": a 1.5 cm
                # cream cheese closed 12 mm high was not retried and stayed on the table, seen)
                h_thing = float(self._stand_dims.get(name, (0.05, 0))[0]) if os.environ.get("K9D_PINCH_H_MEASURED", "1") != "0" \
                    else float(g.get("top", p[2]) - g.get("bottom", p[2] - 0.05))
                retry_high = min(high_ok, max(0.004, h_thing / 3.0))
            else:
                retry_high = high_ok
            if (np.linalg.norm(dp[:2]) > 0.012 or dp[2] > retry_high) and np.linalg.norm(dp[:2]) < 0.025 and dp[2] < 0.05:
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
                if (g.get("kind") == "pinch" and attempt + 1 < tries and os.environ.get("K9D_ROOM_AFTER_BLOCK", "1") != "0"
                        and not getattr(self, "_pushed", {}).get(name)):
                    # v2 (general): a box is pinched across its narrow side only, so "another side" is the same pinch
                    # again and stops at the same place (seen: twice 15 cm short, the hand's wide housing on an opened
                    # drawer's front beside the box). What the hand's housing or a finger would hit there: push the box
                    # away from it, as far as the housing needs, then plan the pinch again
                    self.refresh()
                    H = self.hand_hits_g(name, g)
                    if H is not None and np.ptp(e.P[:, 2]) < 0.2 and float(np.max(np.ptp(e.P[:, :2], axis=0))) < 0.16:
                        self._pushed = getattr(self, "_pushed", {})
                        self._pushed[name] = True
                        if self.push_away(name, H, dist=self.room_needed(g, H)):
                            blocked.pop()             # with room made, its own side is the one to take
                continue
            if g.get("tilt") and not tip_air:
                # a plate's rim is a shallow slope: level fingers squeezing across it wedge it out of the hand. With the
                # fingers part closed (outer one outside the edge, inner one above the rim), tip the hand so the outer
                # finger goes low and the inner one high, then close: both then press inside their friction cones
                arm.set_opening(0.03)
                xa = np.array([np.cos(arm.yaw()), np.sin(arm.yaw())])
                tgt = -g["tilt"] if xa @ g["out"] > 0 else g["tilt"]
                hold_p, hold_yaw = arm.pos(), arm.yaw()
                fastt = self.fast() and "plate" not in e.kind.lower()
                for f in ((0.5, 1.0) if fastt else (0.34, 0.67, 1.0)):     # v2: a bowl's rim: two moves of 3 steps
                    arm.tilt = tgt * f
                    arm.goto(hold_p, yaw=hold_yaw, tol=0.003, max_n=3 if fastt else 4, rtol=0.02, vmax=0.5 if fastt else 0.3)
            if g.get("kind") == "rim" and os.environ.get("K9D_PRECISE", "1") != "0" and not tip_air:
                # v2 (general): a rim pinch must close where it was planned, within a few mm across the wall (a hand
                # 9-14 mm outside it closed on the wall's edges at different heights: the thing hung level in a weak
                # pinch and slid out within 20-30 steps; on the plan it turns to lie flat against the pads and holds).
                # Far out (arm near straight) the hand drifts 1-1.5 cm going down and the catch-up overshoots: settle
                # it slowly onto the spot first
                # v2 (general, root cause of bowls sliding out of the hand): ... and at the planned DEPTH. The way down
                # overshoots by up to 1 cm (the move's integral action winds up on the approach); 6-11 mm too deep, the
                # inside fingertip (it reaches 9 mm below the pads) lands on the part of a bowl's wall that curves in to
                # its floor instead of the pads on the upright wall: pressed on that slope the bowl creeps down between
                # the fingers (opening 11 -> 8 mm over 15 steps) and drops (traced on three layouts; every bowl that
                # slid out had been closed on 6+ mm too deep, none of those closed within 5 mm). The fingers are still
                # open here: rising to the planned height is free
                # (not a plate: its low tipped pinch was tuned with the hand ending 3-4 mm under the plan; brought up
                # to the plan the fingers closed over the rim on nothing, twice, seed 9601)
                zfix = os.environ.get("K9D_RIM_Z", "1") != "0" and "plate" not in e.kind.lower()
                for _ in range(2):
                    off = arm.pos() - p
                    deep = zfix and off[2] < -float(os.environ.get("K9D_RIM_Z_TOL", "0.0025"))
                    if np.linalg.norm(off[:2]) <= float(os.environ.get("K9D_PRECISE_TOL", "0.003")) and not deep:
                        break
                    arm.goto([p[0], p[1], p[2] if (zfix or off[2] >= 0) else arm.pos()[2]], yaw=yaw, tol=0.0025, max_n=12,
                             vmax=float(os.environ.get("K9D_PRECISE_V", "0.15")), rtol=0.05, settle=2, open_to=want)
            off = arm.pos() - p
            self.log(f"  {name}: closing at {1000 * off[0]:.0f},{1000 * off[1]:.0f},{1000 * off[2]:.0f} mm off the plan, "
                     f"reach {self.reach(arm.pos()[:2], arm.pos()[2]):.2f} m")
            gp0 = arm.pos()
            arm.set_grip(True, 10, early=g.get("width") if g.get("kind") == "pinch" else None,
                         hold_i=g.get("kind") == "rim" and "plate" not in e.kind.lower())
            ta = float(os.environ.get("K9D_BOWL_TILT_AFTER", "0"))
            if ta and g.get("kind") == "rim" and "bowl" in e.kind.lower() and not g.get("tilt") and g.get("out") is not None:
                # v2 (general): a bowl's wall leans outward; level pads close on it at two edges of different height (the
                # wall wedged slanted between them, fingers 8-10 mm apart). Held like that it creeps in the pinch and
                # can slide out (measured). With the fingers shut on the wall and the bowl still standing, tip the hand
                # so the pads lie along the wall: they then close flat on it (fingers ~4 mm apart) and it holds firmly,
                # hanging level. (The hand is set level again before it lets go, see place.)
                xa = np.array([np.cos(arm.yaw()), np.sin(arm.yaw())])
                tgt_t = -np.radians(ta) if xa @ np.asarray(g["out"], float)[:2] > 0 else np.radians(ta)
                hold_p, hold_yaw = arm.pos(), arm.yaw()
                o_before = arm.opening()
                arm.tilt = tgt_t
                arm.goto(hold_p, yaw=hold_yaw, tol=0.003, max_n=5, rtol=0.03, vmax=0.3)
                arm.hold(2)
                self.log(f"  {name}: hand tipped {ta:.0f} deg along its wall: fingers {1000 * o_before:.1f} -> {1000 * arm.opening():.1f} mm apart")
            if (tip_air and g.get("kind") == "rim" and not getattr(self, "_tow_only", False) and g.get("out") is not None
                    and os.environ.get("K9D_PLATE_THIN_RETRY", "1") != "0"
                    and arm.opening() < float(os.environ.get("K9D_PLATE_THIN", "0.009"))
                    and arm.max_steps - arm.t > int(os.environ.get("K9D_PLATE_THIN_LEFT", "150"))
                    and not getattr(self, "_thin_retry", {}).get(name)):
                # v2 (general, a plate's tipped rim pinch for a high lift; on: +1, 0 lost on 28 seeds): shut under 9 mm apart, the fingers
                # hold only the rim's thin lip, or nothing. In 113 past such lifts every one slipped out on the way up or
                # was empty, and the slow retry after it (looked for again, planned again from above) closed again ~160
                # steps later: none of the 92 lifts that made it had needed a second grip, there was no time left to
                # carry it. Instead, right here: open to the air opening, up 1.2 cm, d mm toward the plate's middle from
                # where the hand is, down to the planned depth, close again
                self._thin_retry = getattr(self, "_thin_retry", {})
                self._thin_retry[name] = True
                o_thin_ = arm.opening()
                u_ = np.asarray(g["out"], float)[:2]
                u_ = u_ / (np.linalg.norm(u_) + 1e-9)
                d_in_ = float(os.environ.get("K9D_PLATE_THIN_IN", "0.005"))
                cur_ = arm.pos()
                arm.set_opening(oa_)
                arm.goto([cur_[0], cur_[1], cur_[2] + 0.012], yaw=yaw, tol=0.003, max_n=8, rtol=0.03, vmax=0.3, open_to=oa_)
                sh_ = np.zeros(2)
                if os.environ.get("K9D_PLATE_THIN_FOLLOW", "1") != "0":
                    # (the closing fingers push the plate: it was seen to slide 0.5-1.2 cm away; the new spot follows it)
                    self._last_reloc = None
                    self.refresh()
                    self.relocate(name, search=0.04)
                    if getattr(self, "_last_reloc", None) is not None and self._last_reloc[0] == name:
                        sh_ = np.asarray(self._last_reloc[1], float)[:2]
                p2_ = np.array([cur_[0] + sh_[0] - u_[0] * d_in_, cur_[1] + sh_[1] - u_[1] * d_in_, p[2]])
                arm.goto([p2_[0], p2_[1], p2_[2] + 0.012], yaw=yaw, tol=0.002, max_n=8, rtol=0.03, vmax=0.2, settle=2, open_to=oa_)
                arm.goto(p2_, yaw=yaw, tol=0.003, max_n=20, vmax=0.25, settle=2, open_to=oa_)
                gp0 = arm.pos()
                arm.set_grip(True, 10)
                self.log(f"  {name}: the fingers closed {1000 * o_thin_:.1f} mm apart (on the rim's thin lip, or nothing): opened, "
                         f"{1000 * d_in_:.0f} mm toward its middle, closed again: {1000 * arm.opening():.1f} mm apart")
            if (g.get("kind") == "rim" and "plate" in e.kind.lower() and not getattr(self, "_tow_only", False)
                    and os.environ.get("K9D_PLATE_WIDE_RETRY", "1") != "0"
                    and (g.get("tilt") or os.environ.get("K9D_PLATE_WIDE_RETRY_PLAIN", "1") != "0")   # (option, off: keep a
                    # plain pinch's first wide grip; onto a cabinet's top 6 of 10 vs 6 of 10; for low targets only, the
                    # plate push gained 4 of 16 but onto a stove lost 6 of 17 (slips, missed grips). NOT KEPT)
                    and arm.opening() > float(os.environ.get("K9D_PLATE_WIDE", "0.022"))
                    # (fix 33, 3 Dec: another side costs ~80 steps; with fewer than 170 left the first wide grip is kept,
                    # as there is no time for a second try and the carry. Was 120. Paired, 29 plate-push layouts: it
                    # acted once and gained it, lost 0)
                    and attempt + 1 < tries and arm.max_steps - arm.t > int(os.environ.get("K9D_PLATE_RETRY_LEFT", "170"))):
                # v2 (general): a plate's rim pinched across its whole width (the fingers ~3 cm apart: one at the rim's
                # root, one at its edge) holds the plate level but loosely; lifted and carried it slid out of the
                # fingers on the way (seen: 30-31 mm apart, every such lift onto a stove or cabinet). Pinched on the
                # rim itself the fingers close to 5-10 mm and the plate hangs firmly. Another side of the rim instead
                self.log(f"  {name}: the fingers closed {1000 * arm.opening():.0f} mm apart on its rim (across the whole "
                         f"rim, a loose pinch): letting go and taking another side")
                arm.set_grip(False, 5)
                cur_ = arm.pos()
                arm.goto([cur_[0], cur_[1], cur_[2] + 0.04], yaw=arm.yaw(), tol=0.015, max_n=10)
                blocked.append(float(g["yaw"]))
                arm.tilt = 0.0
                continue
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
            # v2 (general): gripped far from its middle (a rim, a handle), it swings in the fingers if the hand jerks:
            # ramp every move while it is held (Arm.carry_slew; ends when the fingers open)
            lever = float(np.linalg.norm((local[:, :2].min(0) + local[:, :2].max(0)) / 2))
            if lever > float(os.environ.get("K9D_CARRY_LEVER", "0.03")):
                arm.carry_slew = float(os.environ.get("K9D_CARRY_SLEW", "0.25"))
            if getattr(self, "_tow_only", False) and arm.opening() > 0.003:
                # v2 (general): gripped to be moved along the table, not lifted (see tow_to)
                self.held = dict(name=name, yaw=yaw, grasp=g, local=local, local0=local.copy(), open0=float(arm.opening()),
                                 towed=True)
                e.moved = True
                return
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
            come_in = None
            if self.reach(cur[:2], cur[2]) >= 0.36 and self.reach(up[:2], up[2]) > float(os.environ.get("K9D_STRETCH", "9")):
                # version 2: far out, the arm must not end up straight against its elbow stop: come in toward the base,
                # but only after lifting straight up (lifting while coming in dragged a bowl out of the fingers against
                # the wall of the drawer it stood in)
                r = cur[:2] - self.base_xy
                come_in = up.copy()
                come_in[:2] -= r / (np.linalg.norm(r) + 1e-9) * min(0.08, self.reach(up[:2], up[2]) - 0.64)
            lift_v = 0.6 if not flat else float(os.environ.get("K9D_PLATE_LIFT_V", "0.4"))
            if flat and g.get("tilt"):
                # v2: the tipped pinch for a high lift creeps shut on the sloping rim (the pads slide along it, ~0.1 mm a
                # step, measured) until the rim pops out: the sooner it is up and across, the surer
                lift_v = float(os.environ.get("K9D_PLATE_TILT_LIFT_V", "0.4"))
            arm.goto(up, yaw=yaw, tol=0.01, max_n=25, vmax=lift_v)
            if come_in is not None:
                arm.goto(come_in, yaw=yaw, tol=0.015, max_n=15, vmax=0.5)
            if arm.opening() > 0.003 and self.lifted(P0, local):     # fingers shut on nothing read below 3 mm
                self.held = dict(name=name, yaw=yaw, grasp=g, local=local, local0=local.copy(), open0=float(arm.opening()))
                e.moved = True
                self.remodel_held(P0)
                if os.environ.get("K9D_PLATE_HANG_DEFAULT", "1") != "0":
                    # v2 (general; fix 26, 3 Dec): see _plate_hang_default. Plate onto a cabinet's top: 9 of the 10
                    # layouts that failed after fix 25 (slipped out on the high carry, its hang unseen) then held, 0 lost
                    self._plate_hang_default(name, g)
                self.measure_held_rgb()
                arm.slip_watch = arm.opening() if arm.opening() > float(os.environ.get("K9D_SLIP_MIN", "0.006")) else 0.0
                cur = arm.pos()
                if self.reach(cur[:2], cur[2]) < float(os.environ.get("K9D_NEAR_BASE", "0.40")):
                    # version 2: picked right in front of the arm's base, the elbow and wrist sit at their stops and every
                    # next move crawls: first move out to an easy reach (away from the base, a little up)
                    r = cur[:2] - self.base_xy
                    rh = r / (np.linalg.norm(r) + 1e-9)
                    d_out = float(os.environ.get("K9D_NEAR_BASE_OUT", "0.10"))
                    oh = self._overhang(0.22) if os.environ.get("K9D_RISE_CLEAR", "1") != "0" else None
                    if oh is not None:
                        # v2 (general): ... but not to a spot under something (seen: straight out lay under the drawer
                        # that had just been opened; the bowl was then lifted into the drawer's floor). The way out
                        # nearest to straight out, up to 75 deg either side, whose end has nothing above it
                        _, _, hc_, _, n_over = oh
                        ok_ = None
                        for da in (0, 25, -25, 50, -50, 75, -75):
                            ca, sa = np.cos(np.radians(da)), np.sin(np.radians(da))
                            v = np.array([ca * rh[0] - sa * rh[1], sa * rh[0] + ca * rh[1]])
                            if n_over(hc_ + v * d_out) < 3 and n_over(hc_ + v * d_out * 0.5) < 3:
                                ok_ = (da, v)
                                break
                        if ok_ is None:
                            rh = None
                            self.log(f"  {name} was picked close to the arm's base; every way out ends under something: staying here")
                        elif ok_[0]:
                            rh = ok_[1]
                            self.log(f"  {name} was picked close to the arm's base: straight out lies under something, "
                                     f"moving out {ok_[0]:+d} deg to the side of that")
                    if rh is not None:
                        out = np.array([cur[0], cur[1], cur[2] + 0.03])
                        out[:2] += rh * d_out
                        self.log(f"  {name} was picked close to the arm's base: moving out to an easy reach first")
                        arm.goto(out, yaw=arm.yaw(), tol=0.02, max_n=25, rtol=0.3)
                if arm.tilt_R is not None and os.environ.get("K9D_NEAR_TIP_LEVEL", "1") != "0":
                    # v2: tipped to reach it near the base: level the hand again here, slowly, before it is carried
                    # (left tipped, the quick carry turned the hand on by another 17 deg; the bowl twisted the fingers
                    # open and fell, seen)
                    # (v2: the pinch turns the thing WITH the hand - a mug's wall between the pads does not pivot:
                    # levelled from 28 deg, the mug hung 27 deg tipped, traced. How the hand stood while it still stood
                    # upright is kept; place() tips the hand back so before it lets go)
                    self.held["tip_R"] = arm.rot().copy()
                    arm.tilt_R = None
                    cur = arm.pos()
                    arm.goto(cur, yaw=arm.yaw(), tol=0.01, max_n=12, rtol=0.03, vmax=0.3)
                    self.log(f"  {name}: hand levelled again before the carry")
                return
            self.log(f"  grasp of {name} failed (try {attempt + 1}): opening {arm.opening():.4f}")
            on_air = arm.opening() < 0.004
            slipped = slipped or arm.opening() > 0.008       # it was between the fingers but did not come up
            arm.set_grip(False, 6)
            arm.tilt = 0.0
            if os.environ.get("K9D_RETRY_NEW", "1") == "1":
                # v2: never the same grasp twice: the next try takes another side; and when the fingers closed on
                # nothing, the object is not where it was thought to be: look for it again first
                blocked.append(float(g["yaw"]))
                if on_air and attempt + 1 < tries:
                    self.clear_view()
                    self.refresh(moved=(name,))
                    if self.find_again(name, radius=0.06):
                        self.log(f"  {name} looked for again after an empty grasp")
                    continue
            self.refresh(moved=(name,))
        raise SkillError(f"could not grasp {name}")

    def lifted(self, P0, local):
        """After lifting: is the object gone from where it stood (cameras)? Fingers closed on air or on an edge that
        slipped leave it in place."""
        if self.rgbd is not None:
            # colour version: a look costs a scan movement; the fingers' opening (their joint sensor, checked by the
            # caller: not shut) says something is held, and the slip watch catches a drop on the way. Where it stood
            # is now empty: its points leave the point map
            rd = self.rgbd
            if len(rd.P) and len(P0):
                d_, _ = cKDTree(P0).query(rd.P, k=1, distance_upper_bound=0.008)
                keep = ~np.isfinite(d_)
                rd.P, rd.C = rd.P[keep], rd.C[keep]
                self.S = self.S[~np.isfinite(cKDTree(P0).query(self.S, k=1, distance_upper_bound=0.008)[0])]
            self.log("  lift check (colour version): the fingers are not shut: held")
            return True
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
            Rb = pc_.robot_cloud(self.sim)       # (the robot's own shape at its worked-out joint angles)
            if len(col):
                dr_, _ = cKDTree(Rb).query(col, k=1)
                print(f"    lift col pts: z {col[:,2].min():.3f}..{col[:,2].max():.3f} dist to robot {np.percentile(dr_, [0, 50, 100]).round(3)} xy dist to hand {np.percentile(np.linalg.norm(col[:, :2] - gp[:2], axis=1), [0, 50, 100]).round(3)}")
        top = P0[P0[:, 2] > P0[:, 2].min() + 0.008]            # its visible body, not the underside it stood on
        d_now, _ = cKDTree(now).query(top, k=1) if len(top) else (np.zeros(0), None)
        top = top[d_now > 0.02]                               # parts that would have moved away if lifted
        # look along each camera ray: is the spot still filled (the object stayed), seen through (it came along),
        # or hidden behind the arm? Hidden spots do not count either way.
        import perceive as pc

        def filled(Pts, tol_=0.012):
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
                fil |= ok & (np.abs(d - z) < tol_)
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
        if os.environ.get("K9D_DEV_LIFT_STILL"):          # (development: how much still looks filled after a lift)
            near_ = (float(np.mean(cKDTree(now).query(col, k=1)[0] < 0.015)) if len(col) else 0.0)
            s4_, g4_ = filled(tt, 0.004)
            s6_, g6_ = filled(tt, 0.006)
            print(f"    (lift still) col {len(col)} still {int(still.sum())}/{n} = {still.sum() / max(n, 1):.2f}; col near the "
                  f"model {near_:.2f}; lift {100 * lift_dz:.1f} cm; strict 4 mm {s4_.sum() / max(len(tt), 1):.2f} "
                  f"6 mm {s6_.sum() / max(len(tt), 1):.2f} of {len(tt)}", flush=True)
        if len(col) >= 15:
            exact = filled(tt, 0.006)[0] if (n >= 10 and os.environ.get("K9D_LIFT_STILL_VETO", "1") != "0") else None
            if exact is not None and exact.sum() > float(os.environ.get("K9D_LIFT_STILL_F", "0.8")) * n:
                # v2 (general): something new hangs by the hand, but the cameras see the thing itself still standing
                # exactly where it stood (its top within 6 mm): what hangs there is something else that moved (seen: the
                # finger landed on a bowl beside a flat box and pushed it; the bowl's rim, now in new places, was taken
                # for the box come up. The box stayed, the plan carried an empty hand and "placed" it). (Within 6 mm,
                # not the 12 mm used below: a bowl lifted but hanging 3.6 cm low in the fingers still filled 89% of
                # where it stood within 12 mm, none of it within 6 mm; the box left standing: 97% within 6 mm)
                self.log(f"  {len(col)} new points by the hand, but {exact.sum() / n:.0%} of the object is still exactly "
                         f"where it stood: not lifted")
                return False
            return True
        if n >= 10 and still.sum() > 0.6 * n:
            self.log(f"  {still.sum() / n:.0%} of the object is still where it stood: not lifted")
            return False
        if n >= 10:
            self.log(f"  nothing hangs under the hand ({len(col)} points) and where it stood is empty: pushed away, not lifted")
            return False
        self.log(f"  lift check: hidden from the cameras ({len(col)} points under the hand): taking it as lifted")
        return True

    def _slide_blocked(self, c, end, R, O, hand_half=None):
        """Would pushing a flat thing of radius R from c to end sweep into anything (O: other points above the table)?
        The fingers go down behind it; the hand above them is wide, so only tall things matter there."""
        hand_half = getattr(self, "_slide_hand_half", 0.11) if hand_half is None else hand_half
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
        hand = (along > -0.05) & (along < dist + 0.03) & (across < hand_half) & (O[:, 2] > self.table_z + 0.03)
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
        narrow = getattr(self, "_slide_hand_half", 0.11) < 0.1
        if narrow:
            # v2: closed fingers in line with the push, aimed through its middle: the hand ~7.6 cm across the way
            # instead of ~22 cm (two open fingers side by side), so it fits between things that stand by the way
            yaw = arm.best_yaw(float(np.arctan2(u[1], u[0])), at=start)
            start = c - u * (R + 0.02)
        else:
            yaw = arm.best_yaw(float(np.arctan2(u[1], u[0])) + np.pi / 2, at=start)
        z = self.table_z + 0.011
        if narrow:
            arm.set_grip(True, 4)
        else:
            arm.set_grip(False, 3)
        self.transit(start, z + 0.06, yaw, exclude=(name,))
        if narrow:
            arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.5, xy_first=True)
            stop = start + u * dist
            arm.goto([stop[0], stop[1], z], yaw=yaw, tol=0.006, max_n=60, vmax=0.4)
            cur = arm.pos()
            arm.goto([cur[0] - u[0] * 0.02, cur[1] - u[1] * 0.02, z + 0.08], yaw=yaw, tol=0.02, max_n=20)
            self.refresh(moved=(name,))
            self.ent[name].moved = True
            return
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

    def _drag_path(self, c, spot, R, O, soft=None):
        """v2 (general): a way along the table for a flat thing of radius R dragged from c to spot, around whatever
        stands in the way (the straight way and one bend were often all blocked by a box and a bowl beside the plate:
        it was then lifted by its rim and slipped out of the hand). A* over 1 cm cells: a cell is free when the thing's
        rim keeps 8 mm from everything low and the hand above it keeps 5 cm from everything tall (its housing rides ~4
        cm above the table); the way found is cut down to as few straight stretches as stay free. None: no way."""
        import heapq
        tz = self.table_z
        c, spot = np.asarray(c, float), np.asarray(spot, float)
        if os.environ.get("K9D_DUMP_DRAG"):
            self._dump_k = getattr(self, "_dump_k", 0) + 1
            np.savez(os.environ["K9D_DUMP_DRAG"] + f"_{self._dump_k}.npz", c=c, spot=spot, R=R, O=O, tz=tz, base=self.base_xy,
                     bounds=np.array(self.scene.bounds, float))
        L = O[:, :2] if len(O) else np.zeros((0, 2))
        under = np.linalg.norm(L - c, axis=1) < R if len(L) else np.zeros(0, bool)    # what it leans on now
        lowp = L[~under]
        tall = O[(O[:, 2] > tz + 0.042) & ~under][:, :2] if len(O) else np.zeros((0, 2))
        cell = 0.01
        lo = np.minimum(c, spot) - 0.25
        hi = np.maximum(c, spot) + 0.25
        blo, bhi = self.scene.bounds
        lo = np.maximum(lo, np.asarray(blo[:2], float) + R)
        hi = np.minimum(hi, np.asarray(bhi[:2], float) - R)
        nx, ny = int((hi[0] - lo[0]) / cell) + 1, int((hi[1] - lo[1]) / cell) + 1
        if nx < 2 or ny < 2:
            return None
        gx, gy = np.meshgrid(lo[0] + np.arange(nx) * cell, lo[1] + np.arange(ny) * cell, indexing="ij")
        G = np.c_[gx.ravel(), gy.ravel()]
        free = np.ones(len(G), bool)
        if len(lowp):
            dl_ = cKDTree(lowp).query(G, k=1)[0]
            free &= dl_ > R + 0.008
            if os.environ.get("K9D_DRAG_SOFT_ENDS", "1") != "0":
                # v2 (general): near its start and its goal the thing may pass closer to what stands there (3 mm clear
                # instead of 8): a goal spot that is itself free by the caller's own measure (4 mm) was unreachable
                # when a box stood 7.2 cm from it - the ring of cells around the spot all read as blocked, "no clear
                # way", and the plate was lifted by its rim instead and slipped (seen)
                near_end = (np.linalg.norm(G - c, axis=1) < 0.08) | (np.linalg.norm(G - spot, axis=1) < 0.08)
                free |= near_end & (dl_ > R + 0.003)
        if len(tall):
            free &= cKDTree(tall).query(G, k=1)[0] > 0.05
        pen = np.zeros(len(G))
        if soft is not None and len(soft):
            # v2 (general): small loose things (see _plowable) may be shoved along, at a cost: the way goes around them
            # where it can and through them where it must (straight through a bowl beside the way, a plate pushed the
            # bowl ahead into the very spot, rode up on it and stalled 4 cm short, seen)
            ds_ = cKDTree(soft[:, :2]).query(G, k=1)[0]
            lim_ = R + 0.008
            pen = np.where(ds_ < lim_, 2.0 + 6.0 * (lim_ - ds_) / lim_, 0.0)
        pen = pen.reshape(-1)
        rch = np.array([self.reach(g, tz + 0.012) for g in G])
        free &= (rch < 0.76) & (np.linalg.norm(G - self.base_xy, axis=1) > 0.30)
        free = free.reshape(nx, ny)
        pen = pen.reshape(nx, ny)

        def idx(p):
            return (int(np.clip(round((p[0] - lo[0]) / cell), 0, nx - 1)), int(np.clip(round((p[1] - lo[1]) / cell), 0, ny - 1)))
        s0, g0 = idx(c), idx(spot)
        # it may start (and end) close to things: the cells right around both ends count as free
        for (i0, j0) in (s0, g0):
            free[max(0, i0 - 2):i0 + 3, max(0, j0 - 2):j0 + 3] = True
        if not free[g0]:
            return None
        nb = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
        dist = {s0: 0.0}
        prev = {}
        pq = [(0.0, s0)]
        while pq:
            _, u = heapq.heappop(pq)
            if u == g0:
                break
            du = dist[u]
            for di, dj in nb:
                v = (u[0] + di, u[1] + dj)
                if not (0 <= v[0] < nx and 0 <= v[1] < ny) or not free[v]:
                    continue
                nd = du + (1.4142 if di and dj else 1.0) * (1.0 + pen[v])
                if nd < dist.get(v, 1e18):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(pq, (nd + np.hypot(v[0] - g0[0], v[1] - g0[1]), v))
        if g0 not in dist:
            return None
        cells = [g0]
        while cells[-1] != s0:
            cells.append(prev[cells[-1]])
        pts = [np.array([lo[0] + i * cell, lo[1] + j * cell]) for i, j in cells[::-1]]
        pts[0], pts[-1] = c, spot

        cell_pen = [float(pen[i_, j_]) for i_, j_ in cells[::-1]]

        def clear(a, b, i0=None, j0=None):
            n = max(2, int(np.linalg.norm(b - a) / 0.005))
            cap = max(cell_pen[i0:j0 + 1]) if i0 is not None else 0.0
            for f in np.linspace(0.0, 1.0, n):
                k_ = idx(a + (b - a) * f)
                if not free[k_] or pen[k_] > cap + 1e-9:
                    return False
            return True
        out = []
        i = 0
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not clear(pts[i], pts[j], i, j):
                j -= 1
            out.append(pts[j])
            i = j
        return out

    def _tow_path(self, c, spot, R, O, off, yaw, soft=None, way=None):
        """v2: a way along the table for a flat thing of radius R towed by its rim from c to spot (see tow_to): the
        thing's own way as for a drag (_drag_path), with the hand - it rides on the rim, `off` from the thing's middle,
        its wide housing along `yaw` - kept clear of everything tall all along. None: no way."""
        tz = self.table_z
        tall = O[O[:, 2] > tz + 0.042] if len(O) else O
        if len(tall):
            # the thing itself and what it leans on are not in the hand's way
            tall = tall[np.linalg.norm(tall[:, :2] - c, axis=1) > R + 0.004]
        ux = np.array([np.cos(yaw), np.sin(yaw)])
        uy = np.array([-ux[1], ux[0]])
        tree = cKDTree(tall[:, :2]) if len(tall) else None

        def hand_clear(q):
            if tree is None:
                return True
            h = np.asarray(q, float) + off
            idx = tree.query_ball_point(h, 0.125)
            if not idx:
                return True
            r = tall[idx][:, :2] - h
            return not bool(np.any((np.abs(r @ ux) < 0.112) & (np.abs(r @ uy) < 0.045)))

        def seg_clear(a, b):
            n = max(2, int(np.linalg.norm(np.asarray(b) - np.asarray(a)) / 0.01) + 1)
            return all(hand_clear(np.asarray(a) + (np.asarray(b) - np.asarray(a)) * f) for f in np.linspace(0.0, 1.0, n))
        if way is None:
            blocked_ = self._drag_blocked_plate(c, spot, R, O) or (soft is not None and len(soft) and self._drag_blocked_plate(c, spot, R, soft))
            way = [np.asarray(spot, float)] if not blocked_ else self._drag_path(c, spot, R, O, soft=soft)
        if way is None:
            return None
        prev = np.asarray(c, float)
        for q in way:
            if not seg_clear(prev, q):
                return None
            prev = np.asarray(q, float)
        return way

    def _drag_blocked_plate(self, c, end, R, O):
        """Would a flat thing of radius R moved from c to end run into anything low or tall? (its own disc only)"""
        v = np.asarray(end, float) - np.asarray(c, float)
        dist = float(np.linalg.norm(v))
        if dist < 1e-6 or not len(O):
            return False
        u = v / dist
        q = O[:, :2] - c
        along = q @ u
        seg = np.linalg.norm(q - np.outer(np.clip(along, 0.0, dist), u), axis=1)
        under = np.linalg.norm(q, axis=1) < R
        return bool(np.any((seg < R + 0.006) & ~under))

    def _tow_avoid(self, spot, R, O, c=None, way=None):
        """v2: rim sides (yaw, rad) not to grip a plate by for towing it to `spot`: where the hand, riding on the rim,
        would end in something (its wide housing in things taller than 5 cm, its outer finger in anything standing 1 cm
        up, or beyond an easy reach), and the side it goes toward: held there, the pinch pulls the plate after it and
        the plate slides out of the fingers (seen 5 of 5 times, 12-17 cm short), held behind, the fingers push it."""
        tz = self.table_z
        tall = O[O[:, 2] > tz + 0.05] if len(O) else O
        low = O[O[:, 2] > tz + 0.010] if len(O) else O
        tT = cKDTree(tall[:, :2]) if len(tall) else None
        tL = cKDTree(low[:, :2]) if len(low) else None
        bad = []
        for a in np.radians(np.arange(0, 360, 15)):
            u = np.array([np.cos(a), np.sin(a)])
            v = np.array([-u[1], u[0]])
            h = np.asarray(spot, float) + u * (R - 0.008)
            hit = False
            if tT is not None:
                idx = tT.query_ball_point(h, 0.125)
                if idx:
                    r = tall[idx][:, :2] - h
                    hit = bool(np.sum((np.abs(r @ u) < 0.11) & (np.abs(r @ v) < 0.045)) >= 5)
            if not hit and tL is not None:
                f = h + u * 0.03
                idx = tL.query_ball_point(f, 0.03)
                if idx:
                    r = low[idx][:, :2] - f
                    hit = bool(np.sum((np.abs(r @ u) < 0.015) & (np.abs(r @ v) < 0.015)) >= 5)
            if not hit and self.reach(h, tz + 0.015) > 0.775:
                hit = True
            if hit:
                bad.append(float(a))
        if c is not None and os.environ.get("K9D_TOW_BEHIND", "1") != "0":
            mv = np.asarray(spot, float) - np.asarray(c, float)
            mv = mv / (np.linalg.norm(mv) + 1e-9)
            if way is not None and len(way):
                # v2: along the planned way (it bends round what stands there): the sides from which the hand would
                # pull the plate after it for more than a quarter of the way
                pts = [np.asarray(c, float)] + [np.asarray(q, float) for q in way]
                segs = [(pts[i + 1] - pts[i]) for i in range(len(pts) - 1)]
                tot = sum(float(np.linalg.norm(sg)) for sg in segs) + 1e-9

                def pull_share(a):
                    u_ = np.array([np.cos(a), np.sin(a)])
                    return sum(float(np.linalg.norm(sg)) for sg in segs
                               if float(np.linalg.norm(sg)) > 1e-6 and float(u_ @ (sg / np.linalg.norm(sg))) > 0.3) / tot
                lead = [float(a) for a in np.radians(np.arange(0, 360, 15))
                        if pull_share(a) > float(os.environ.get("K9D_TOW_PULL_SHARE", "0.25")) and float(a) not in bad]
            else:
                lead = [float(a) for a in np.radians(np.arange(0, 360, 15))
                        if float(np.array([np.cos(a), np.sin(a)]) @ mv) > 0.3 and float(a) not in bad]
            if len(bad) + len(lead) < 24:
                bad = bad + lead
        return bad if len(bad) < 24 else []

    def tow_to(self, name, ref, rel):
        """v2 (general): move a flat thing (a plate) along the table to the rel side of ref by its rim: the fingers
        close on the rim as for a lift, but it stays on the table and goes where the hand goes, around whatever stands
        in the way. The table carries its weight, so the pinch only has to pull it along (lifted by its rim a plate
        tips in the fingers and slides out of them, seen on many layouts; pressed on its floor and dragged it follows
        the fingertips only on some tables). Returns True when it ends at the spot; False: not done (lift it instead)."""
        if os.environ.get("K9D_TOW", "1") == "0":
            return False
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
        spot = ctr + d * (ext + max(R + 0.025, self.next_min(ref)))
        ns = getattr(self, "_next_spot", None)
        if ns is not None and ns[:3] == (name, ref, rel):
            spot = ns[3].copy()
        else:
            spot = self._free_next_spot(name, ref, rel, spot, d, R, ctr, ext, "towing")
        for it in range(2):
            dist = float(np.linalg.norm(spot - c))
            if dist < (0.025 if it else 0.012):
                return True
            if arm.max_steps - arm.t < 110:
                return False
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            soft = None
            if (os.environ.get("K9D_PLOW", "1") != "0" and self._drag_blocked_plate(c, spot, R, O)
                    and self._drag_path(c, spot, R, O) is None):
                # v2 (general): small loose things in the way are pulled through: the plate shoves them along (see _plowable)
                pm_ = self._plowable(O, name, c, (spot - c) / (np.linalg.norm(spot - c) + 1e-9))
                if pm_.any():
                    O2, S2 = O[~pm_], O[pm_]
                    if not self._drag_blocked_plate(c, spot, R, O2) or self._drag_path(c, spot, R, O2, soft=S2) is not None:
                        self.log(f"  towing {name}: only small loose things stand in the way ({int(pm_.sum())} points, up to "
                                 f"{100 * float(S2[:, 2].max() - self.table_z):.0f} cm tall): pulling it through, they go along")
                        O, soft = O2, S2
            if self._drag_blocked_plate(c, spot, R, O) and self._drag_path(c, spot, R, O, soft=soft) is None:
                self.log(f"  towing {name}: no clear way along the table" + ("" if it else "; lifting it instead"))
                return False
            P_pre = e.P.copy()
            self.next_target = None                       # (a plain rim pinch, as for a low carry)
            if os.environ.get("K9D_TOW_SIDE", "1") != "0":
                # v2 (general): the hand rides on the rim all the way, so where it ends is the spot plus the hand's
                # offset: rim sides that would put the hand's housing or its outer finger into what stands next to the
                # spot are not gripped (seen: gripped on the side toward a stove, the hand ran into the stove's front
                # 4 cm short of the spot and stalled; the plate was then lifted instead and slipped)
                way0 = None
                if os.environ.get("K9D_TOW_PATH_SIDE", "1") != "0":
                    try:
                        bl0 = self._drag_blocked_plate(c, spot, R, O) or (soft is not None and len(soft)
                                                                            and self._drag_blocked_plate(c, spot, R, soft))
                        way0 = [np.asarray(spot, float)] if not bl0 else self._drag_path(c, spot, R, O, soft=soft)
                    except Exception:
                        way0 = None
                av_ = self._tow_avoid(spot, R, O, c, way=way0)
                if av_:
                    if not hasattr(self, "_pick_avoid"):
                        self._pick_avoid = {}
                    self._pick_avoid[name] = [(a_, "narrow") for a_ in av_]
                    self.log(f"  towing {name}: not by the rim on the side{'s' if len(av_) > 1 else ''} at "
                             + ", ".join(f"{np.degrees(a):.0f}" for a in av_) + " deg (the hand would end in something there)")
                if os.environ.get("K9D_TOW_RIDE_CHECK", "0") != "0" and way0 is not None:
                    # v2 (general): the hand's own way along with the plate, side by side, before the grip. The way
                    # was checked only after the fingers had closed on the rim (seen: gripped, "no clear way along with
                    # it", let go, 50-100 steps gone, then out of steps carrying the plate). The same check, from each
                    # side the hand may take: those with no clear way are not gripped; none left: lifted instead
                    seen_ = {int(round(np.degrees(a_))) % 360 for a_ in (av_ or [])}
                    rb_ = []
                    for a_ in np.radians(np.arange(0, 360, 15)):
                        if int(round(np.degrees(a_))) % 360 in seen_:
                            continue
                        off_ = np.array([np.cos(a_), np.sin(a_)]) * (R - 0.008)
                        try:
                            ok_ = self._tow_path(c, spot, R, O, off_, float(a_), soft=soft, way=way0) is not None
                        except Exception:
                            ok_ = True
                        if not ok_:
                            rb_.append(float(a_))
                    if rb_:
                        if len(seen_) + len(rb_) >= 24:
                            self.log(f"  towing {name}: from no side of its rim would the hand have a clear way along "
                                     f"with it (checked before the grip); lifting it instead")
                            getattr(self, "_pick_avoid", {}).pop(name, None)
                            return False
                        if not hasattr(self, "_pick_avoid"):
                            self._pick_avoid = {}
                        self._pick_avoid[name] = list(self._pick_avoid.get(name, [])) + [(a_, "narrow") for a_ in rb_]
                        self.log(f"  towing {name}: not by the rim on the side{'s' if len(rb_) > 1 else ''} at "
                                 + ", ".join(f"{np.degrees(a):.0f}" for a in rb_)
                                 + " deg either (the hand would have no clear way along with it)")
            self._tow_only = True
            try:
                self._pick(name)
            except SkillError as ex:
                self.log(f"  towing {name}: its rim could not be gripped ({ex})")
                return False
            finally:
                self._tow_only = False
            if not self.held or not self.held.get("towed"):
                # (the grip did not hold and the pick lifted an empty hand, or it was lifted after all)
                if self.held:
                    return False
                continue
            gp = arm.pos()
            yaw = arm.yaw()
            off = gp[:2] - c
            way = self._tow_path(c, spot, R, O, off, yaw, soft=soft)
            if way is None:
                self.log(f"  towing {name}: gripped at its rim, but the hand has no clear way along with it; let go")
                arm.set_grip(False, 6)
                self.held = None
                arm.goto([gp[0], gp[1], gp[2] + 0.06], yaw=yaw, tol=0.015, max_n=12)
                return False
            self.log(f"  towing {name} {100 * dist:.0f} cm by its rim toward the {rel} of {ref}"
                     + (", by " + ", ".join(f"({q[0]:.3f},{q[1]:.3f})" for q in way[:-1]) if len(way) > 1 else ""))
            # the hand keeps the height it gripped at: a few mm higher the fingers ride up the rim's slope and close
            # over its edge (seen: the hand drifted 6 mm up over 25 cm of travel, the fingers went from 30 to 3 mm
            # apart and the plate stayed behind 6 cm short). Short hops, the height corrected before each
            z_tow = gp[2] + float(os.environ.get("K9D_TOW_UP", "0.0"))
            z_bias = 0.0
            stalled = False
            # ... and the fingers do not go on squeezing as hard as they can: a full squeeze across the rim's slope
            # slowly levers its edge up over the outer finger (seen: 33 -> 13 mm apart and the plate tipped 10 deg over
            # 70 steps); let loose, a pull on the rim's inner slope tips the plate up (seen). The fingers' target is
            # set back to about 1 cm tighter than where they met the rim: a light squeeze that ends there
            o0 = float(arm.opening())
            if os.environ.get("K9D_TOW_HOLD", "0") != "0":
                k_back = int(np.clip(round((o0 - float(os.environ.get("K9D_TOW_TIGHT", "0.010"))) / 0.010), 0, 6))
                if k_back:
                    arm.hold(k_back, grip=-1.0)      # (each step moves the fingers' target 1 cm apart)
                arm.grip = 0.0                       # then the target stays where it is
            # (tried on the development layouts: held lighter, the plate tipped up 20-23 deg on its rim and stayed
            # behind; the full squeeze with the hand's height held kept it, so the squeeze stays as it is)
            prev_q = np.asarray(c, float)
            from skills import Slipped
            slipped_ = False
            if os.environ.get("K9D_TOW_SLIP", "1") != "0" and o0 > 0.004:
                # v2 (general): the fingers shut on nothing means the plate has slid out of them: stop there, not at
                # the end of the way with an empty hand (seen: 12-17 cm of towing with nothing, then a second tow)
                arm.slip_floor = 0.0018
            try:
                for q in way:
                    q = np.asarray(q, float)
                    nh = max(1, int(np.ceil(np.linalg.norm(q - prev_q) / float(os.environ.get("K9D_TOW_HOP", "0.03")))))
                    for k in range(1, nh + 1):
                        h = prev_q + (q - prev_q) * k / nh
                        z_bias = float(np.clip(z_bias - 0.7 * (arm.pos()[2] - z_tow), -0.012, 0.004))
                        left_ = arm.goto([h[0] + off[0], h[1] + off[1], z_tow + z_bias], yaw=yaw, tol=0.006 if k == nh else 0.012,
                                         max_n=20, vmax=float(os.environ.get("K9D_TOW_V", "0.45")))
                        if left_ > 0.025:
                            stalled = True
                            break
                    if stalled:
                        self.log(f"  towing {name}: the hand stalled {100 * left_:.0f} cm short")
                        break
                    prev_q = q
            except Slipped:
                slipped_ = True
                stalled = True
                self.log(f"  towing {name}: it slid out of the fingers on the way (t={arm.t})")
            finally:
                arm.slip_floor = 0.0
            cur = arm.pos()
            open_end = arm.opening()
            arm.set_grip(False, 6)
            self.held = None
            moved = np.array([cur[0] - gp[0], cur[1] - gp[1], 0.0])
            e.P = P_pre + moved
            e.moved = True
            arm.goto([cur[0], cur[1], cur[2] + 0.07], yaw=yaw, tol=0.015, max_n=14)
            self.refresh(moved=(name,))
            moved_P = e.P
            e.P = P_pre
            if not self.find_again(name, near=(c + moved[:2]), radius=0.15):
                e.P = moved_P
                self.relocate(name)
            c = centre(e.P)
            self.log(f"  towing {name}: now {100 * float(np.linalg.norm(spot - c)):.1f} cm from the spot"
                     f" (fingers {1000 * open_end:.0f} mm apart at the end)")
            if stalled and not slipped_:
                return float(np.linalg.norm(spot - c)) < 0.025
        return float(np.linalg.norm(spot - c)) < 0.03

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
        spot = ctr + d * (ext + max(R + 0.025, self.next_min(ref)))   # (see place: next to)
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.006]
        ns = getattr(self, "_next_spot", None)
        if ns is not None and ns[:3] == (name, ref, rel) and os.environ.get("K9D_SLIDE_FREE_SPOT", "1") != "0":
            spot = ns[3].copy()          # v2: the free spot the slide already chose for this same move
            O = O[:0]
        if len(O):                       # something already lies there: the nearest clear spot on that side
            pp = np.array([-d[1], d[0]])
            # v2: farther out first, and at most 1 cm sideways (a 2-3 cm sideways shift took a plate out of the area
            # in front of the stove, seen); nothing free: the spot as it is (then lifted there if no way is clear)
            lats = (0.0, 0.01, -0.01) if os.environ.get("K9D_SLIDE_FREE_SPOT", "1") != "0" else (0.0, 0.01, -0.01, 0.02, -0.02, 0.03, -0.03)
            cands = sorted(((a, b) for a in (0.0, 0.01, -0.008, 0.02, 0.03, 0.04) for b in lats),
                           key=lambda ab: abs(ab[0]) + 2.5 * abs(ab[1]))
            for a, b in cands:
                q = spot + d * a + pp * b
                if not np.any(np.linalg.norm(O[:, :2] - q, axis=1) < R + 0.004):
                    if a or b:
                        self.log(f"  dragging {name}: the spot is taken; ({q[0]:.3f},{q[1]:.3f}) instead")
                    spot = q
                    break
        probed = False
        for it in range(4):
            P_pre = e.P.copy()                   # its shape before this drag (for finding it after, see _after_drag)
            dist = float(np.linalg.norm(spot - c))
            # v2 (general): near enough (the area next to a thing is several cm across); another drag of a few cm
            # only risks the fingertips landing on the rim and shoving it away (seen: 3 cm off after the first drag,
            # 10 cm off after the second)
            if dist < (float(os.environ.get("K9D_DRAG_NEAR", "0.025")) if it > (1 if probed else 0) else 0.012):
                return True
            if it >= int(os.environ.get("K9D_DRAG_TRIES", "1")) + (1 if probed else 0):
                # v2 (general): one drag; if it did not land, lift it the short rest of the way (a second drag from
                # an inexact look at it shoved the plate 10 cm off, seen; lifting from nearby is short)
                self.log(f"  dragging {name}: {100 * dist:.0f} cm short after the drag; lifting it the rest of the way")
                return False
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            path = [spot]
            if self._drag_blocked(c, spot, R, O):
                if os.environ.get("K9D_DRAG_ASTAR", "1") != "0":
                    pw = self._drag_path(c, spot, R, O)
                    if pw is None:
                        self.log(f"  dragging {name}: no clear way" + ("" if it else "; lifting it instead"))
                        return it > 0
                    path = pw
                    self.log(f"  dragging {name}: around what is in the way, by " +
                             ", ".join(f"({q[0]:.3f},{q[1]:.3f})" for q in pw[:-1]))
                else:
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
            if len(path) > 1 and os.environ.get("K9D_DRAG_ONEGO", "1") != "0":
                # v2: along all the stretches in one go: the fingers stay pressed on its floor at the bends (lifting and
                # setting them down again at each bend cost ~40 steps a bend, and the episode ran out)
                P = e.P
                mid = P[np.linalg.norm(P[:, :2] - c, axis=1) < 0.025]
                zf = float(np.median(mid[:, 2])) if len(mid) >= 5 else self.table_z + 0.007
                zp = zf - float(os.environ.get("K9D_DRAG_PRESS", "0.0015"))
                yh = self._drag_hand(c, path[0], O)
                yaw = arm.best_yaw(yh if yh is not None else float(np.arctan2(path[0][1] - c[1], path[0][0] - c[0])), at=c)
                if arm.grip < 0 or arm.opening() > 0.01:
                    arm.set_grip(True, 6)
                self.transit(c, max(zf + 0.05, float(P[:, 2].max()) + 0.03), yaw, exclude=(name,))
                arm.goto([c[0], c[1], zp + 0.012], yaw=yaw, tol=0.004, max_n=25, vmax=0.5, xy_first=True)
                arm.goto([c[0], c[1], zp], yaw=yaw, tol=0.003, max_n=12, vmax=0.3)
                h0 = arm.pos()
                if it == 0 and not probed and os.environ.get("K9D_DRAG_PROBE", "0") != "0":
                    # v2 (general): does it follow the fingertips on this table? Drag the first 7 cm, lift a little,
                    # look. If it stayed behind, lift it instead, from where it is (seen: on one table the plate moved
                    # 8 cm while the hand went 26; the drag cost 180 steps and the lift after it ran out of time)
                    pts_ = [np.asarray(c, float)[:2]] + [np.asarray(q, float)[:2] for q in path]
                    left, pr = float(os.environ.get("K9D_DRAG_PROBE_D", "0.07")), None
                    for a_, b_ in zip(pts_[:-1], pts_[1:]):
                        L_ = float(np.linalg.norm(b_ - a_))
                        if L_ >= left:
                            pr = a_ + (b_ - a_) * (left / max(L_, 1e-9))
                            break
                        left -= L_
                    if pr is not None:
                        probed = True
                        arm.goto([pr[0], pr[1], zp], yaw=yaw, tol=0.006, max_n=30, vmax=0.4)
                        cur = arm.pos()
                        hand_go = float(np.linalg.norm(cur[:2] - h0[:2]))
                        # looked at with the fingertips still pressed on it (lifting and pressing again, the tips
                        # landed off its floor and the rest of the drag left it behind, seen)
                        self.refresh(moved=(name,))
                        P_keep = e.P
                        e.P = P_pre
                        found = self.find_again(name, near=c, radius=0.15)
                        c_new = centre(e.P) if found else c
                        came = float(np.linalg.norm(np.asarray(c_new)[:2] - np.asarray(c)[:2]))
                        self.log(f"  dragging {name}: the hand went {100 * hand_go:.0f} cm, it came {100 * came:.0f} cm")
                        if found and came < 0.5 * hand_go:
                            arm.goto([cur[0], cur[1], cur[2] + 0.05], yaw=yaw, tol=0.015, max_n=12)
                            self.log(f"  dragging {name}: it does not follow the fingers here; lifting it instead")
                            e.moved = True
                            return False
                        e.P = P_keep + np.array([cur[0] - h0[0], cur[1] - h0[1], 0.0]) if not found else e.P
                        # it follows: on along the way from here, still pressed
                        h0 = arm.pos()
                        P_pre = e.P.copy()
                stalled = False
                for q in path:
                    left_ = arm.goto([q[0], q[1], zp], yaw=yaw, tol=0.006, max_n=50, vmax=0.4)
                    if left_ > float(os.environ.get("K9D_DRAG_STALL", "0.03")) and os.environ.get("K9D_DRAG_STALL_STOP", "1") != "0":
                        # v2 (general): the hand could not get on (it pushes a plate that does not slide here, on a
                        # grippier table): no use going on along the way (seen: 180 steps of stalling, then out of time)
                        stalled = True
                        self.log(f"  dragging {name}: the hand stalled {100 * left_:.0f} cm short of a bend: it does not slide here")
                        break
                cur = arm.pos()
                e.P = e.P + np.array([cur[0] - h0[0], cur[1] - h0[1], 0.0])
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                self.refresh(moved=(name,))
                e.moved = True
                self._after_drag(name, cur, P_pre)
                c = centre(e.P)
                if stalled:
                    return False                         # lifted instead (see the caller)
                continue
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
                self._after_drag(name, cur, P_pre)
                c = centre(e.P)
        return True

    def _after_drag(self, name, hand, P_pre=None):
        """v2 (general): where the dragged plate really is. It can lag the fingertips by a few cm; its points, moved
        along with the hand, are then off. Its own shape is slid over what no other thing claims near the hand
        (find_again), else the old local follow (relocate) (seen: 3 cm behind the hand; the next drag from the old
        estimate landed the fingertips on its rim and shoved it 10 cm away)."""
        if os.environ.get("K9D_DRAG_REFIND", "1") != "0" and hasattr(self, "find_again"):
            e = self.ent[name]
            moved_P = e.P
            if P_pre is not None and len(P_pre) >= 20:
                e.P = P_pre                  # its own shape: the points moved with the hand may have grown into a neighbour
            if self.find_again(name, near=np.asarray(hand, float)[:2], radius=0.30):
                return
            e.P = moved_P
        self.relocate(name)

    def slide_to(self, name, ref, rel):
        try:
            return self._slide_to(name, ref, rel)
        finally:
            self._slide_hand_half = 0.11

    def _free_next_spot(self, name, ref, rel, spot, d, R, ctr, ext, verb):
        """v2 (general): the spot next to ref must be free. "In front of the stove" is an area (its middle 7-15 cm out,
        see next_min), not a point: if something stands on the default spot, the nearest free spot in that area,
        farther out first and only a little sideways (seen: a cream cheese box 9 cm from the spot, the plate's disc
        overlapped it, every way there read as blocked, the plate was lifted by its rim instead and slipped out of
        the fingers twice; a 3 cm sideways shift took a plate out of the area meant)."""
        if os.environ.get("K9D_SLIDE_FREE_SPOT", "1") == "0":
            return spot
        O0 = self.others(exclude=(name, ref))
        O0 = O0[O0[:, 2] > self.table_z + 0.006][:, :2]
        if not len(O0):
            return spot
        tO = cKDTree(O0)

        def free(q):
            return not tO.query_ball_point(q, R + 0.004)
        if free(spot):
            return spot
        base_out = float((spot - ctr) @ d)
        lat_d = np.array([-d[1], d[0]])
        cands = []
        for da in np.arange(-0.01, 0.0401, 0.005):
            if base_out + da < ext + R + 0.015:
                continue
            for dl in np.arange(-0.01, 0.0101, 0.005):
                q = ctr + d * (base_out + da) + lat_d * dl + lat_d * float((spot - ctr) @ lat_d)
                if free(q):
                    cands.append((abs(da) + 2.5 * abs(dl), q))
        if not cands:
            return spot
        q = min(cands, key=lambda t: t[0])[1]
        self.log(f"  {verb} {name}: the spot {rel} of {ref} is taken; the nearest free one ({q[0]:.3f},{q[1]:.3f}), "
                 f"{100 * float(np.linalg.norm(q - spot)):.0f} cm from it")
        self._next_spot = (name, ref, rel, q.copy())
        return q

    def _plowable(self, O, name, c, u):
        """v2 (general): which of the points O (above the table) belong to small loose things a flat thing pushed along
        the table from c in direction u can simply shove along: compact things (at most 16 cm across, 7.5 cm tall)
        that are not in the plan (the planner names what matters), ahead of the thing's middle (behind it the hand
        comes down). Things on a table are light (a bowl, a box or a plate of a few grams here): a plate pushed into
        them moves them. Seen: every way for a plate to the front of a stove read as blocked by a cream cheese box
        and a bowl beside it; lifted by its rim instead it slipped out of the fingers (5 of 6 rounds). Returns a mask."""
        from scipy import ndimage
        m = np.zeros(len(O), bool)
        if not len(O):
            return m
        tz = self.table_z
        cell = 0.01
        lo = O[:, :2].min(0) - 0.02
        ij = np.floor((O[:, :2] - lo) / cell).astype(int)
        G = np.zeros(ij.max(0) + 2, bool)
        G[ij[:, 0], ij[:, 1]] = True
        lab, n = ndimage.label(G, structure=np.ones((3, 3), bool))       # (things 1 cm apart stay apart)
        pl = lab[ij[:, 0], ij[:, 1]]
        plan = [e.P for k, e in self.ent.items() if k != name and len(e.P)]
        near_plan = np.zeros(len(O), bool)
        if plan:
            d_, _ = cKDTree(np.concatenate(plan)).query(O, k=1, distance_upper_bound=0.012)
            near_plan = np.isfinite(d_)
        ahead = (O[:, :2] - np.asarray(c, float)) @ np.asarray(u, float) > 0.0
        for k in range(1, n + 1):
            sel = pl == k
            if not sel.any():
                continue
            Q = O[sel]
            ext = float(np.max(np.ptp(Q[:, :2], axis=0)))
            hgt = float(Q[:, 2].max() - tz)
            # (fix 42, 3 Dec: only things under 4.5 cm tall are shoved along (was 7.5): a plate towed into a bowl (5-6 cm
            # tall) does not push it, it stalls 3-4 cm short, and the time lost then runs the lift fallback out of steps
            # (goal_swap-5: 9 of 27 dev seeds). Paired, 27 seeds: 18 -> 22 (gained 7, lost 3); 16 other plate/box
            # pushes: no change)
            if (ext < 0.16 and hgt < float(os.environ.get("K9D_PLOW_MAX_H", "0.045")) and not near_plan[sel].any()
                    and ahead[sel].mean() > 0.8):
                m |= sel
        return m

    def _slide_to(self, name, ref, rel):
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
        spot = ctr + d * (ext + max(R + 0.025, self.next_min(ref)))   # (see place: next to)
        spot = self._free_next_spot(name, ref, rel, spot, d, R, ctr, ext, "sliding")
        detoured = False
        for it in range(3):
            dist = float(np.linalg.norm(spot - c))
            if dist < 0.015:
                return True
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            if (it == 0 and os.environ.get("K9D_SLIDE_NARROW", "1") != "0" and self._slide_blocked(c, spot, R, O)
                    and "plate" in e.kind.lower()):
                self._slide_hand_half = 0.045
                if not self._slide_blocked(c, spot, R, O) or self._slide_waypoint(c, spot, R, O) is not None:
                    self.log(f"  sliding {name}: with the fingers closed in line with the push (a narrow hand), the way is clear")
                else:
                    self._slide_hand_half = 0.11
            if os.environ.get("K9D_DUMP_SLIDE"):          # development: what a slide was planned from
                np.savez(os.environ["K9D_DUMP_SLIDE"] + f"_{it}.npz", c=c, spot=spot, R=R, O=O, base=self.base_xy,
                         tz=self.table_z, lo=self.scene.bounds[0], hi=self.scene.bounds[1])
            if self._slide_blocked(c, spot, R, O) and os.environ.get("K9D_PLOW", "1") != "0" and "plate" in e.kind.lower():
                u_p = (spot - c) / (np.linalg.norm(spot - c) + 1e-9)
                pm_ = self._plowable(O, name, c, u_p)
                if pm_.any() and not self._slide_blocked(c, spot, R, O[~pm_]):
                    Q_ = O[pm_]
                    self.log(f"  sliding {name} {dist * 100:.0f} cm toward the {rel} of {ref}: only small loose things stand in "
                             f"the way ({len(Q_)} points, up to {100 * float(Q_[:, 2].max() - self.table_z):.0f} cm tall): "
                             f"pushing it straight through, they go along")
                    self._push_flat(name, c, spot, R)
                    self.relocate(name)
                    c = centre(e.P)
                    continue
            if self._slide_blocked(c, spot, R, O):
                w = None if detoured else self._slide_waypoint(c, spot, R, O)
                if w is None:
                    v_ = spot - c
                    u_ = v_ / (np.linalg.norm(v_) + 1e-9)
                    q_ = O[:, :2] - (c - u_ * (R + 0.03))
                    al, ac = q_ @ u_, np.abs(q_ @ np.array([-u_[1], u_[0]]))
                    pm = (al > -0.03) & (al < dist + 2 * R + 0.03) & (ac < R + 0.01)
                    hm = (al > -0.05) & (al < dist + 0.03) & (ac < 0.11) & (O[:, 2] > self.table_z + 0.03)
                    what = O[pm | hm]
                    self.log(f"  sliding {name}: something is in the way ({int(pm.sum())} points in its path, {int(hm.sum())} "
                             f"tall points by the hand's path; nearest at {np.round(what[np.argmin(np.linalg.norm(what[:, :2] - c, axis=1))], 3) if len(what) else '-'})")
                    if it == 0 and os.environ.get("K9D_TOW", "1") != "0" and "plate" in e.kind.lower():
                        # v2 (general): towed by its rim instead, along a way planned around what stands there
                        if self.tow_to(name, ref, rel):
                            return True
                        if os.environ.get("K9D_TOW_FINISH_PUSH", "1") != "0" and self.arm.max_steps - self.arm.t > 60:
                            # v2 (general): the tow may have brought it most of the way before it slid out of the fingers
                            # (seen: 7 cm short, then lifted by its rim, which slipped too, out of steps): a short straight
                            # push from behind finishes it, small loose things shoved along
                            self.relocate(name)
                            c2 = centre(e.P)
                            ns_ = getattr(self, "_next_spot", None)
                            sp2 = ns_[3].copy() if (ns_ is not None and ns_[:3] == (name, ref, rel)) else spot
                            rem = float(np.linalg.norm(sp2 - c2))
                            if 0.012 < rem < 0.15:
                                O2 = self.others(exclude=(name,))
                                O2 = O2[O2[:, 2] > self.table_z + 0.006]
                                u2 = (sp2 - c2) / rem
                                pm2 = self._plowable(O2, name, c2, u2) if len(O2) else np.zeros(0, bool)
                                st2_ = c2 - u2 * (R + 0.03)
                                z2_ = self.table_z + 0.011
                                yaw2_ = self.arm.best_yaw(float(np.arctan2(u2[1], u2[0])) + np.pi / 2, at=st2_)
                                far2_ = (os.environ.get("K9D_TOW_FINISH_REACH", "1") != "0"
                                         and not all(self.reach_ok(np.array([q_[0], q_[1], z2_]), rdown(yaw2_), margin=0.03)
                                                     for q_ in (st2_, st2_ + u2 * rem)))
                                if far2_:
                                    # v2 (general): a push whose start (behind the thing) or end the arm reaches only straight
                                    # against its elbow stop is not tried (seen: a plate towed to 9 cm short of its spot at
                                    # the edge of the arm's reach; the push from behind it stood the arm straight five times
                                    # over and the task ran out of steps). Towed once more instead, from where it is now
                                    # (gripped on its near side, pulled)
                                    self.log(f"  sliding {name}: {100 * rem:.0f} cm still to go after the tow, but a push from "
                                             f"behind it is past the arm's easy reach")
                                    if (os.environ.get("K9D_TOW_AGAIN", "1") != "0" and self.arm.max_steps - self.arm.t > 70
                                            and not getattr(self, "_towed_again", False)):
                                        self._towed_again = True
                                        self.log(f"  towing {name} once more, from where it lies now")
                                        try:
                                            if self.tow_to(name, ref, rel):
                                                return True
                                        finally:
                                            self._towed_again = False
                                elif not self._slide_blocked(c2, sp2, R, O2[~pm2] if len(O2) else O2):
                                    self.log(f"  sliding {name}: {100 * rem:.0f} cm still to go after the tow: a straight push")
                                    self._push_flat(name, c2, sp2, R)
                                    self.relocate(name)
                                    return True
                                if os.environ.get("K9D_TOW_FINISH_NARROW", "1") != "0" and not far2_:
                                    self._slide_hand_half = 0.045
                                    try:
                                        ok_n = not self._slide_blocked(c2, sp2, R, O2[~pm2] if len(O2) else O2)
                                        if ok_n:
                                            self.log(f"  sliding {name}: {100 * rem:.0f} cm still to go after the tow: a straight "
                                                     f"push with the fingers closed in line (a narrow hand)")
                                            self._push_flat(name, c2, sp2, R)
                                            self.relocate(name)
                                            return True
                                    finally:
                                        self._slide_hand_half = 0.11
                                self.log(f"  sliding {name}: {100 * rem:.0f} cm still to go after the tow, but no clear way "
                                         f"to push it there")
                        self.log(f"  sliding {name}: lifting it instead")
                        return False
                    if it == 0 and os.environ.get("K9D_SLIDE_THEN_DRAG", "1") != "0" and "plate" in e.kind.lower():
                        # v2 (general): dragged instead, along a way planned around what stands there
                        return self.drag_to(name, ref, rel)
                    self.log(f"  sliding {name}: lifting it instead")
                    return it > 0
                detoured = True
                self.log(f"  sliding {name}: the straight way is blocked; around it, first to ({w[0]:.3f},{w[1]:.3f})")
                self._push_flat(name, c, w, R)
            else:
                self.log(f"  sliding {name} {dist * 100:.0f} cm toward the {rel} of {ref} (push {it + 1})")
                self._push_flat(name, c, spot, R)
            self.relocate(name)
            c = centre(e.P)
        self._slide_hand_half = 0.11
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
        if getattr(self, "table_z", None) is not None and os.environ.get("K9D_WEDGE_LOW", "1") != "0":
            # v2 (general): a few points within 1 cm of the table at the object's own edge are that edge or the table
            # itself (seen: 8 points 4-7 mm up at a flat box's side read as a neighbour it was pressed against; the
            # push to free it cost 100 steps and stretched the arm). A neighbour a finger could hit stands higher.
            sel &= S[:, 2] > self.table_z + 0.010
        return S[sel] if sel.sum() >= 6 else None

    def shift_pinch(self, name, g):
        """v2 (general): a pinch whose finger would land on a neighbour: the same pinch moved along the thing (across
        the closing line) to where both fingers are clear, if the thing is that long and as wide there. Cheaper and
        surer than pushing it free (seen: a box beside a bowl - the push went over its top and moved nothing, 76 steps;
        2 cm along the box the bowl's rim was clear)."""
        if g.get("kind") != "pinch":
            return None
        e = self.ent[name]
        P = e.P
        u = np.array([np.cos(g["yaw"]), np.sin(g["yaw"])])
        v = np.array([-u[1], u[0]])
        a_ = (P[:, :2] - g["p"][:2]) @ u
        b_ = (P[:, :2] - g["p"][:2]) @ v
        lo_v, hi_v = np.percentile(b_, [3, 97])
        w0 = float(np.ptp(a_[np.abs(b_) < 0.01])) if (np.abs(b_) < 0.01).sum() > 10 else None
        if w0 is None:
            return None
        for sft in sorted(np.r_[np.arange(0.005, 0.0451, 0.005), -np.arange(0.005, 0.0451, 0.005)], key=abs):
            if not (lo_v + 0.012 <= sft <= hi_v - 0.012):
                continue                                   # the pads stay on it
            sel = np.abs(b_ - sft) < 0.01
            if sel.sum() < 10 or abs(float(np.ptp(a_[sel])) - w0) > 0.01:
                continue                                   # as wide there
            g2 = dict(g)
            g2["p"] = g["p"] + np.array([v[0], v[1], 0.0]) * sft
            if self.wedged(name, g2) is None and self.hand_hits_g(name, g2) is None:
                self.log(f"  {name}: a finger would land on a neighbour; the pinch {100 * abs(sft):.1f} cm along it is clear")
                return g2
        return None

    def hand_hits_g(self, name, g):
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

    def room_needed(self, g, H, lo=0.03, hi=0.08):
        """How far the thing must move away from H (points the open hand would hit at grasp g) for the hand's housing
        and fingers to be clear of all of them (1 cm margin): the least of 3..8 cm that does it, else 8 cm."""
        p = np.asarray(g["p"], float)
        d = p[:2] - H[:, :2].mean(0)
        d /= np.linalg.norm(d) + 1e-9
        o = min(0.08, (g.get("sweep") or g.get("width") or 0.056) + 0.024)
        u = np.array([np.cos(g["yaw"]), np.sin(g["yaw"])])
        v = np.array([-u[1], u[0]])
        for s in np.arange(lo, hi + 1e-6, 0.01):
            rel = H[:, :2] - (p[:2] + d * s)
            a = np.abs(rel @ u)
            b = np.abs(rel @ v)
            z = H[:, 2] - p[2]
            hand = (a < 0.118) & (b < 0.048) & (z > 0.03)
            fing = (a > o / 2 - 0.004) & (a < o / 2 + 0.03) & (b < 0.026) & (z > -0.012)
            if not (hand | fing).any():
                return float(s)
        return float(hi)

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
        P_before = e.P.copy()
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(name,))
        if os.environ.get("K9D_FOLLOW_PUSH", "1") != "0":
            self.follow_push(name, P_before, d, max(0.0, moved))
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
        P_before = e.P.copy()
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(name,))
        if os.environ.get("K9D_FOLLOW_PUSH", "1") != "0":
            self.follow_push(name, P_before, d, max(0.0, moved))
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
        if len(New) < 30 or np.ptp(New[:, 2]) >= 0.25:
            return None
        sd = getattr(self, "_stand_dims", {}).get((self.held or {}).get("name"))
        if sd is not None and os.environ.get("K9D_HANG_SIZE", "1") != "0":
            # v2: a rigid thing cannot hang taller than its own diagonal (as it stood on the table): more than that
            # below the hand is the place it is held over (a drawer's walls, a cabinet), not the thing
            if np.ptp(New[:, 2]) > float(np.hypot(sd[0], sd[1])) + 0.02:
                return None
            us_ = np.array([[np.cos(a_), np.sin(a_)] for a_ in np.linspace(0.0, np.pi, 8, endpoint=False)])
            if (os.environ.get("K9D_HANG_WIDE", "1") != "0"
                    and float(np.max(np.ptp(New[:, :2] @ us_.T, axis=0))) > float(np.hypot(sd[0], sd[1])) + 0.03):
                # v2 (general): nor can it hang wider across than its own diagonal: more than that is something beside
                # it joined on (seen: a small box held right next to a mug just set on a plate; the mug's points, a
                # little off where the map had them, were taken for the box "hanging 4 cm lower", and the box was let
                # go 8 cm from its spot, outside the area it had to go to)
                return None
        return New

    def _set_model(self, Pw):
        gp = self.arm.pos()
        bottom = Pw[:, 2].min()
        Both = np.concatenate([Pw, np.c_[Pw[:, :2], np.full(len(Pw), bottom)]])
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        self.held["local"] = (Both - gp) @ Rz

    def _plate_hang_default(self, name, g):
        """(option) A plate held by the plain rim pinch hangs from the fingers whatever the view after lifting shows:
        when that view did not measure its hang (seen from far, half hidden), model it hanging, turned down about the
        grip line by K9D_PLATE_HANG_DEG, so carries and the set-down clear things by its real depth."""
        if self.held is None or "plate" not in self.ent[name].kind.lower() or g.get("kind") != "rim" or g.get("tilt"):
            return
        if not getattr(self, "_plate_high", {}).get(name, False) and os.environ.get("K9D_PLATE_HANG_LOW", "0") == "0":
            return          # (onto the table or a low stove the level model served: 2 of 12 such lifts lost with it)
        Hm = self.held_points()
        own = Hm[: len(Hm) // 2]
        gp = self.arm.pos()
        if float(gp[2] - own[:, 2].min()) > float(os.environ.get("K9D_PLATE_HANG_MIN", "0.03")):
            return                                   # already modelled hanging (measured)
        v = own[:, :2].mean(0) - gp[:2]
        if np.linalg.norm(v) < 0.02:
            return
        v = np.array([v[0], v[1], 0.0]) / np.linalg.norm(v)
        t = np.cross(np.array([0.0, 0.0, 1.0]), v)     # turning about t by +th takes v (toward its middle) down
        th = np.radians(float(os.environ.get("K9D_PLATE_HANG_DEG", "40")))
        K = np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]])
        Rt = np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * K @ K
        Pw = gp + (own - gp) @ Rt.T
        self._set_model(Pw)
        self.log(f"  held {name}: its hang was not seen; modelled hanging {np.degrees(th):.0f} deg from the fingers "
                 f"(lowest point {100 * float(gp[2] - Pw[:, 2].min()):.1f} cm below them)")

    def remodel_held(self, P0):
        """Right after lifting: what hangs under the hand, as the cameras see it now, becomes the held object's model
        when it shows more of the object than the first view did (a far or half-hidden object was seen only in part),
        or when it hangs lower than the model (a plate held by its rim tips down)."""
        sc = getattr(self, "_lift_look", None)
        if self.rgbd is not None or sc is None or len(sc.P) < 30:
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

    def rehang(self, surf, static=None):
        """Over the target, before letting go: does the held thing hang lower than its model? Then what the cameras
        see hanging from the fingers becomes the model."""
        if self.rgbd is not None:
            return False                # colour version: the hand camera cannot measure what moves with it
        sc = self.look()
        if len(sc.P) < 30:
            return False
        Hm = self.held_points()
        own = Hm[: len(Hm) // 2]
        New = self._hanging(sc, surf + 0.008, static)       # (v2: not what was there before: a drawer's walls)
        if os.environ.get("K9D_DUMP_HANG"):                # development: what a re-measure of the held thing saw
            np.savez(os.environ["K9D_DUMP_HANG"] + f"_{self.arm.t}.npz", P=sc.P, static=static if static is not None else np.zeros((0, 3)),
                     Hm=Hm, New=New if New is not None else np.zeros((0, 3)), gp=self.arm.pos(), surf=surf)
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
        self._last_reloc = (name, bt.copy())
        self.log(f"  {name} has moved by ({bt[0]*100:.1f},{bt[1]*100:.1f}) cm since it was seen: following it")

    def follow_push(self, name, P0, d, travel):
        """v2 (general): after pushing a thing along d (the hand went `travel` m), look where it really is. It can have
        moved anywhere from not at all to a little past the hand (it slides on, or the hand slips past it), and a little
        sideways. Its shape before the push (P0) is slid along the push in the fresh view to where it fits best.
        Returns the shift found (or None: then whatever the caller assumed stands)."""
        e = self.ent[name]
        S = self.S
        if len(S) < 30 or len(P0) < 20:
            return None
        d2 = np.array([d[0], d[1]], float)
        d2 /= np.linalg.norm(d2) + 1e-9
        pv = np.array([-d2[1], d2[0]])
        tree = cKDTree(S)
        R = P0[:: max(1, len(P0) // 400)]

        def score(t):
            return int(np.isfinite(tree.query(R + t, k=1, distance_upper_bound=0.008)[0]).sum())
        best, bt = -1, np.zeros(3)
        for a in np.arange(-0.01, max(0.02, travel) + 0.035, 0.01):
            for b in (-0.03, -0.02, -0.01, 0.0, 0.01, 0.02, 0.03):
                t = np.array([*(d2 * a + pv * b), 0.0])
                sc_ = score(t)
                if sc_ > best:
                    best, bt = sc_, t
        for step in (0.005, 0.0025):
            for _ in range(2):
                cands = [bt + np.array([i * step, j * step, 0.0]) for i in (-1, 0, 1) for j in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        if best < 0.4 * len(R):
            self.log(f"  {name} after the push: not found along the way ({best}/{len(R)} points fit)"
                     + ("; looking again before it is picked" if not getattr(self, "_unsure_retry", False) else ""))
            if not getattr(self, "_unsure_retry", False):
                # the hand may still hide it: look again once the arm is elsewhere (at the next pick of it)
                self._unsure = getattr(self, "_unsure", {})
                self._unsure[name] = (P0.copy(), np.array(d, float), float(travel))
            return None
        if getattr(self, "_unsure", None):
            self._unsure.pop(name, None)
        moved = P0 + bt
        dd, j = tree.query(moved, k=1, distance_upper_bound=0.008)
        core = S[np.unique(j[np.isfinite(dd)])]
        d3, _ = cKDTree(core).query(S, k=1, distance_upper_bound=0.008)
        lo, hi = moved.min(0) - 0.02, moved.max(0) + 0.02
        newP = S[np.isfinite(d3) & np.all(S > lo, axis=1) & np.all(S < hi, axis=1)]
        e.P = newP if len(newP) >= 0.5 * len(P0) else moved
        e.moved = True
        self.log(f"  {name} after the push: moved {100 * float(bt[:2] @ d2):.1f} cm along it (the hand went {100 * travel:.1f} cm), "
                 f"{100 * float(bt[:2] @ pv):.1f} cm sideways ({best}/{len(R)} points fit)")
        return bt

    @staticmethod
    def hand_hits(O, p, R, opening=0.045, back=0.16):
        """v2 (general): how many of the points O the hand would touch with its grip site at p, turned R (any way, not
        only pointing down): the hand ~0.22 m across its fingers' closing line (R's first axis), ~0.075 m thick (its
        second axis), from the fingers' roots back `back` m along its own axis (the third axis points out of the
        fingers); the two fingers in front, open to `opening`."""
        if not len(O):
            return 0
        rel = O - np.asarray(p, float)
        a = np.abs(rel @ R[:, 0])
        b = np.abs(rel @ R[:, 1])
        c = -(rel @ R[:, 2])                         # how far back from the grip site, along the hand
        hand = (a < 0.108) & (b < 0.038) & (c > 0.025) & (c < back)
        fing = (a > opening / 2 - 0.004) & (a < opening / 2 + 0.02) & (b < 0.016) & (c > -0.017) & (c <= 0.025)
        return int(hand.sum() + fing.sum())

    def approach_clear(self, name, poses, opening=0.045, quiet=False, O=None):
        """v2 (general): would the hand, moving through these (position, orientation) poses to take `name`, run into
        anything else the cameras see? The hand as it is (hand_hits), the way between poses sampled. True if (almost)
        nothing is in the way."""
        if os.environ.get("K9D_APPROACH_CHECK", "1") == "0" or len(poses) < 1:
            return True
        if O is None:
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.01] if len(O) else O
        if not len(O):
            return True
        hits = 0
        prev = None
        for p, R in poses:
            p = np.asarray(p, float)
            segs = [p] if prev is None else [prev + (p - prev) * f for f in np.linspace(0.0, 1.0, 6)]
            for q in segs:
                near = O[np.linalg.norm(O - q, axis=1) < 0.25]
                hits += self.hand_hits(near, q, R, opening)
            prev = p
        if hits > 10 and self.log and not quiet:
            self.log(f"  the hand's way to {name} would run into something ({hits} points)")
        return hits <= 10

    @staticmethod
    def _axis_rot(a, th):
        """Rotation by th (rad) about the unit axis a (world frame)."""
        a = np.asarray(a, float)
        a = a / (np.linalg.norm(a) + 1e-12)
        K = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
        return np.eye(3) + np.sin(th) * K + (1.0 - np.cos(th)) * (K @ K)

    def _near_tip(self, p, yaw, name="", quiet=False):
        """v2 (general, the arm's own kinematics): close in front of its base, the arm reaches a low grasp point with the
        hand pointing straight down only with its elbow folded past its stop (seen: a bowl on a stove right in front of
        the base on a low table: elbow at -3.04 of its -3.07 rad, the hand stopped 1.5 cm short, then 10.5 cm short on
        the next side, 5 of 7 layouts). Tipped a little - about the fingers' closing line (the pads stay across a rim's
        wall) or across it - the wrist moves away from the shoulder and the elbow unfolds. The least tip with which the
        arm reaches the grasp and the way down to it with every joint off its stops; None if pointing down is fine."""
        p = np.asarray(p, float)
        r_ = self.reach(p[:2], p[2])
        # v2 (general): far out the same holds the other way round - pointing straight down there puts the wrist
        # farthest from the shoulder and straightens the elbow against its stop (seen: a bowl on a box 0.72 m out, the
        # hand stopped 4.7 and 3.6 cm short on two sides, out of steps). Tipped, the wrist comes in (K9D_FAR_TIP)
        far_ = (os.environ.get("K9D_FAR_TIP", "0") != "0" and r_ > float(os.environ.get("K9D_FAR_TIP_R", "0.64")))
        if os.environ.get("K9D_DEBUG_TIP"):
            print(f"    (tip?) {name} p {np.round(p, 3).tolist()} reach {r_:.3f} far {far_}", flush=True)
        if r_ > float(os.environ.get("K9D_NEAR_TIP_R", "0.45")) and not far_:
            return None
        Rd = rdown(yaw)
        # (v2: also when pointing down is reachable but only just - joints within 0.25 rad of a stop: there the hand
        # closed 7-9 mm off its plan, the rim was missed and the bowl pushed away, seen twice)
        # (Fix 43, 3 Dec: 0.05, was 0.25. Tipped for a joint merely near its stop, the pads met a bowl's rim at a slant
        # and the bowl slid or rolled out (spatial_env-7: 6 of 9 tipped grasps failed, 3 of 3 untipped worked); paired
        # on 66 dev episodes: gained 6, lost 0. The hand is still tipped where pointing down leaves under 0.05 rad)
        mg_min = float(os.environ.get("K9D_NEAR_TIP_MG", "0.05"))
        try:
            e0_, r0_, mg0, _ = self.arm.ik(p, Rd, prefer="margin")
            mg0 = mg0 if (e0_ < 0.01 and r0_ < 0.08) else -1.0
        except Exception:
            mg0 = -1.0
        if os.environ.get("K9D_DEBUG_TIP"):
            try:
                e1_, r1_, mg1, q1_ = self.arm.ik(p, Rd, prefer="near")
            except Exception:
                e1_ = r1_ = mg1 = -1.0
            rooms_ = {q_: self.arm.wrist_room(p, Rd, q4=q_) for q_ in (-0.3, -0.6, -1.0)}
            print(f"    (tip) {name} p {np.round(p, 3).tolist()} reach {r_:.3f} far {far_} margin(best) {mg0:.2f} near-solution err "
                  f"{e1_:.3f} rerr {r1_:.3f} margin {mg1:.2f} q {np.round(q1_, 2).tolist() if not isinstance(q1_, float) else q1_} "
                  f"room {', '.join(f'{k_}:{100 * v_:.1f}cm' for k_, v_ in rooms_.items())} now q {np.round(self.arm.qnow(), 2).tolist()}", flush=True)
        if mg0 >= mg_min:
            return None
        ax = np.array([np.cos(yaw), np.sin(yaw), 0.0])      # the fingers' closing line
        ay = np.array([np.sin(yaw), -np.cos(yaw), 0.0])     # across it
        best = None
        # (about the closing line first: the pads then stay square to a rim's wall or a box's sides; across it tips the
        # pads against them, so only if no tip about the closing line will do)
        for deg, kind_, a_ in [(d_, k_, a2_) for k_, a2_ in (("along", ax), ("across", ay)) for d_ in (12.0, 20.0, 28.0, 36.0)]:
            if best is not None and best[3] != kind_:
                break
            if best is not None and deg > best[2]:
                break
            if True:
                for sgn in (1.0, -1.0):
                    T = self._axis_rot(a_, sgn * np.radians(deg))
                    R = T @ Rd
                    try:
                        err, rerr, mg, q = self.arm.ik(p, R, prefer="margin")
                    except Exception:
                        continue
                    if not (err < 0.01 and rerr < 0.08 and mg > max(0.05, mg0 + 0.1)):
                        continue
                    if not self.reach_ok(p + np.array([0.0, 0.0, 0.05]), R, margin=0.03):
                        continue
                    if best is None or mg > best[0]:
                        best = (mg, T, deg, kind_, sgn)
        if best is None:
            if not quiet:
                self.log(f"  {name}: pointing down here {'stretches the elbow straight' if far_ else 'folds the elbow past its stop'}, "
                         f"and no tip of up to 36 deg helps")
            return None
        mg, T, deg, kind_, sgn = best
        if not quiet:
            self.log(f"  {name}: pointing down here leaves a joint near its stop ({'far out: elbow nearly straight' if far_ else 'elbow folded tight'}): "
                     f"hand tipped {sgn * deg:+.0f} deg ({kind_} the fingers' closing line), joints {mg:.2f} rad off their stops")
        return T

    def _reach_z(self, p, yaw, z_hi, name=""):
        """v2 (general): the highest height <= z_hi straight above p where the arm reaches with the hand pointing down
        (turned yaw) and its elbow still bent. Far out, the usual 5-8 cm above a grasp is past the arm's reach: the arm
        stood stretched there against its elbow stop for 70 of a task's 220 steps (seen: a bowl in an open drawer at
        0.72 m), while the grasp itself, lower, was within reach."""
        if os.environ.get("K9D_APPROACH_REACH", "1") == "0" or self.arm.tilt or self.arm.tilt_R is not None:
            return z_hi
        z_lo = p[2] + float(os.environ.get("K9D_APPROACH_MIN", "0.02"))
        if os.environ.get("K9D_DEBUG_REACH"):
            self.log(f"    (reach) {name} z_hi {z_hi:.3f} z_lo {z_lo:.3f} reach {self.reach(p[:2], z_hi):.3f}")
        if z_hi <= z_lo or self.reach(p[:2], z_hi) < float(os.environ.get("K9D_APPROACH_REACH_FROM", "0.66")):
            return z_hi
        R = rdown(yaw)
        for z in np.arange(z_hi, z_lo - 1e-6, -0.01):
            if self.reach_ok(np.array([p[0], p[1], z]), R, margin=0.02):
                if z < z_hi - 0.005:
                    self.log(f"  {name}: coming down to it from {100 * (z - p[2]):.0f} cm above, not {100 * (z_hi - p[2]):.0f} "
                             f"(higher is past the arm's reach)")
                return float(z)
        if os.environ.get("K9D_DEBUG_REACH"):
            try:
                err, rerr, mg, q = self.arm.ik(np.array([p[0], p[1], z_lo]), R, prefer="margin")
                self.log(f"    (reach) none ok down to {z_lo:.3f}: err {err:.3f} rerr {rerr:.3f} margin {mg:.2f} q4 {q[3]:.2f}")
            except Exception as ex:
                self.log(f"    (reach) ik failed: {ex}")
        return z_hi

    def reach_ok(self, p, R, margin=0.05, q4_max=None, prefer="margin"):
        """v2 (general): can the arm put its grip site at p with hand orientation R, by its own kinematics, with the elbow
        bent (not straight against its stop, where it cannot steer) and every joint `margin` rad from its stops?"""
        if os.environ.get("K9D_IK", "1") == "0":
            return True
        try:
            err, rerr, mg, q = self.arm.ik(p, R, prefer=prefer)
        except Exception:
            return True
        q4m = float(os.environ.get("K9D_Q4_STRAIGHT", "-0.35")) if q4_max is None else q4_max
        return err < 0.01 and rerr < 0.08 and mg > margin and q[3] < q4m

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
            # v2: a container's floor does not rise. Once something stands in it, most of what is seen inside is that
            # thing's top: keep the lowest floor seen so far
            self._floor_seen = getattr(self, "_floor_seen", {})
            floor = min(floor, self._floor_seen.get(name, floor))
            self._floor_seen[name] = floor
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
            if os.environ.get("K9D_PLATE_RING_NEAR", "1") != "0" and len(G):
                # v2 (general): only what lies within a plate's reach of the plate's own rim circle helps complete it;
                # points of something standing next to it (a box beside it, seen at the plate's height) pulled the
                # middle 2.7 cm off (seen), and the bowl put there missed LIBERO's 3 cm
                cT = ring_center(T, rmin=0.04, rmax=0.15)[0]
                G = G[np.linalg.norm(G[:, :2] - cT, axis=1) < 0.072]
            ctr2 = ring_center(np.vstack([T, G]) if len(G) else T, rmin=0.04, rmax=0.15)[0]
            if os.environ.get("K9D_PLATE_EDGE_FIT", "1") != "0":
                ce = plate_edge_fit(np.vstack([T, G]) if len(G) else T, ctr2)
                if ce is not None and np.linalg.norm(ce - ctr2) < 0.05:
                    ctr2 = ce
            if os.environ.get("K9D_PLATE_BOX_CHECK", "1") != "0" and len(T) > 200:
                # v2 (general; fix 37, 3 Dec): the plate seen whole (its points span a plate's size both ways, about as
                # wide as long) has its middle in the middle of its outline; a rim-circle fit that lands far from there
                # locked onto a wrong arc (seen: 5.2 cm off, toward a bowl standing at the plate's edge; the bowl put
                # there rested on the plate's rim and missed). KEPT: 54 bowl-onto-plate tasks + that task x 20 seeds:
                # it acted in 2, gained 1, lost 0 (the other still took the wrong bowl, fixed by fix 38))
                ext_ = np.ptp(T[:, :2], axis=0)
                cb_ = (T[:, :2].min(0) + T[:, :2].max(0)) / 2
                if (0.11 < float(ext_.min()) and float(ext_.max()) < 0.17 and abs(float(ext_[0] - ext_[1])) < 0.025
                        and float(np.linalg.norm(ctr2 - cb_)) > 0.025):
                    self.log(f"  {name}: its rim circle gives ({ctr2[0]:.3f},{ctr2[1]:.3f}), {100 * float(np.linalg.norm(ctr2 - cb_)):.1f} cm "
                             f"from the middle of its whole outline ({cb_[0]:.3f},{cb_[1]:.3f}): the outline's middle")
                    ctr2 = cb_
            av = getattr(self, "_above_view", {}).get(name) if self.rgbd is not None else None
            if av is not None and os.environ.get("K9D_RGB_OUTLINE", "1") != "0":
                # colour version: the plate's outline in the picture taken straight above it (rgbflat.py)
                import rgbflat
                r_ = rgbflat.silhouette_centre(av, T, topz, rob=av.get("rob"))
                if r_ is not None:
                    cxy, rad_, npx, res_ = r_
                    if 0.03 < rad_ < 0.16 and res_ < 0.006 and np.linalg.norm(cxy - ctr2) < 0.06:
                        self.log(f"  {name}: middle from its outline seen from above ({cxy[0]:.3f},{cxy[1]:.3f}), r {100 * rad_:.1f} cm "
                                 f"(from its points: ({ctr2[0]:.3f},{ctr2[1]:.3f}))")
                        ctr2 = cxy
                    else:
                        self.log(f"  {name}: outline from above not used (r {100 * rad_:.1f} cm, fit {1000 * res_:.1f} mm)")
            if os.environ.get("K9D_DUMP_PLATE"):
                k_ = getattr(self, "_dump_k", 0)
                self._dump_k = k_ + 1
                np.savez(os.environ["K9D_DUMP_PLATE"] + f"_{k_}.npz", T=T, G=G, ctr=ctr2, S=self.S)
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

    def _too_far_in(self, cur, z):
        """How far (m, horizontally) the hand at cur is beyond where the arm can still rise to height z comfortably."""
        r = cur[:2] - self.base_xy
        v = z + self.WRIST_UP - (self.base_z + self.SHOULDER_Z)
        return float(np.linalg.norm(r)) - float(np.sqrt(max(0.0, 0.65 ** 2 - v ** 2)))

    def clear_view(self):
        """v2: before looking again for something lost, move the hand up and back toward the robot's base, so the arm
        does not hide the table from the fixed camera (a lost object is usually right under the hand)."""
        if os.environ.get("K9D_CLEAR_VIEW", "1") != "1":
            return
        arm = self.arm
        cur = arm.pos()
        r = cur[:2] - self.base_xy
        dist = float(np.linalg.norm(r))
        back = cur[:2] - r / (dist + 1e-9) * min(0.15, max(0.0, dist - 0.35))
        z = max(cur[2] + 0.04, self.table_z + 0.30)
        arm.goto([cur[0], cur[1], z], yaw=arm.yaw(), tol=0.03, max_n=20, rtol=0.4)
        arm.goto([back[0], back[1], z], yaw=arm.yaw(), tol=0.03, max_n=25, rtol=0.4)

    def _find_by_colour(self, name, near=None, radius=0.30):
        """v2: a fresh, segmented look; the segments near where `name` was last seen whose colours are its own colours
        (as seen when it was found at the start), joined where they touch: the object, however it now rests."""
        e = self.ent[name]
        if e.C is None or len(e.C) < 10 or len(e.P) < 20:
            return None
        sc = self.look()
        sc.segment()
        if not getattr(sc, "segs", None):
            return None
        ref = np.asarray(e.C, float)[:: max(1, len(e.C) // 400)]
        tol = 0.07 if ref.max() <= 1.0 + 1e-6 else 18.0
        rt = cKDTree(ref)
        c0 = e.P[:, :2].mean(0) if near is None else np.asarray(near, float)[:2]
        keep = []
        for k, sg in sc.segs.items():
            if np.linalg.norm(sg["center"][:2] - c0) > radius or sg["hi"][2] < self.table_z + 0.006:
                continue
            m = sc.lab == k
            Ck = np.asarray(sc.C[m], float)[:: max(1, int(m.sum()) // 200)]
            d, _ = rt.query(Ck, k=1)
            if float(np.mean(d < tol)) > 0.6:
                keep.append((sg["n"], k))
        if not keep:
            self.log(f"  {name}: no segment near where it was has its colours")
            return None
        keep.sort(reverse=True)
        chosen = [keep[0][1]]
        G = sc.P[sc.lab == keep[0][1]]
        for _, k in keep[1:]:                                # pieces of it that touch the biggest one
            Pk = sc.P[sc.lab == k]
            if len(Pk) and np.isfinite(cKDTree(G).query(Pk, k=1, distance_upper_bound=0.015)[0]).any():
                chosen.append(k)
                G = np.vstack([G, Pk])
        n0 = len(e.P)
        if not (0.25 * n0 <= len(G) <= 3.0 * n0):
            self.log(f"  {name}: matching colours near it: {len(G)} points (it had {n0}): not taken")
            return None
        return G

    def find_again(self, name, near=None, radius=None):
        """Where did it go? Its shape, set down on the table, slid over the whole current view to where it fits best."""
        e = self.ent[name]
        S = self.S
        if len(S) < 30 or len(e.P) < 20:
            return False
        if os.environ.get("K9D_REFIND_UNCLAIMED", "1") != "0":
            # v2 (general): it is not where another known thing is. Only points no other entity claims are searched
            # (seen: a fallen bowl's shape fitted 52% onto the plate's rim, the plate was grasped as the bowl and the
            # task ran out of steps; the bowl lay on a box nearby)
            others_ = [x.P for k, x in self.ent.items() if k != name and len(x.P)]
            if others_:
                d_, _ = cKDTree(np.concatenate(others_)).query(S, k=1, distance_upper_bound=0.008)
                S = S[~np.isfinite(d_)]
                if len(S) < 30:
                    return False
        R = e.P[:: max(1, len(e.P) // 300)].copy()
        R[:, 2] += (self.table_z + 0.002) - R[:, 2].min()
        R[:, :2] -= R[:, :2].mean(0)
        if os.environ.get("K9D_REFIND_RAISED", "1") != "0":
            # v2 (general): a flat thing's shape (a plate: 1.5 cm high) laid on the table fits the bare table anywhere.
            # Only its raised parts are matched, against what stands above the table (seen: a plate "found" 10 cm off,
            # on bare table beside a box; the empty grasp there cost the episode)
            Rr = R[R[:, 2] > self.table_z + 0.006]
            Sr = S[S[:, 2] > self.table_z + 0.005]
            if len(Rr) >= 20 and len(Sr) >= 30:
                R, S = Rr, Sr
        tree = cKDTree(S)

        def score(t):
            return int(np.isfinite(tree.query(R + t, k=1, distance_upper_bound=0.01)[0]).sum())
        lo, hi = self.scene.bounds
        best, bt = 0, None
        c_last = e.P[:, :2].mean(0) if near is None else np.asarray(near, float)[:2]
        allc = []
        for x in np.arange(lo[0], hi[0], 0.02):
            for y in np.arange(lo[1], hi[1], 0.02):
                if radius is not None and np.hypot(x - c_last[0], y - c_last[1]) > radius:
                    continue                    # v2: only near where it should be (a look-alike elsewhere is not it)
                t = np.array([x, y, 0.0])
                sc_ = score(t)
                allc.append((sc_, t))
                if sc_ > best:
                    best, bt = sc_, t
        if near is not None and allc and best > 0 and os.environ.get("K9D_REFIND_NEAR", "1") != "0":
            # v2 (general): of the good fits, the one nearest where it was lost. Two look-alike bowls: the one still
            # standing fits its shape best, the fallen one (tipped, half hidden) less well - the standing one was
            # picked up instead (seen)
            good = [(float(np.hypot(*(t_[:2] - c_last))), sc_, t_) for sc_, t_ in allc if sc_ >= 0.7 * best and sc_ >= 0.45 * len(R)]
            if good:
                _, best, bt = min(good, key=lambda g_: g_[0])
        if bt is None or best < 0.45 * len(R):
            G = self._find_by_colour(name, near=near, radius=radius or 0.30) if os.environ.get("K9D_REFIND_COLOUR", "1") == "1" else None
            if G is not None:
                # v2: it does not lie flat on the table (it rests tilted on something): the unclaimed blob near where it
                # was is it
                e.P = G
                e.moved = True
                self.log(f"  {name} found again by its colours: {len(G)} points near where it was "
                         f"(flat fit only {best}/{len(R)})")
                return True
            self.log(f"  {name} not found again: best fit {best}/{len(R)} points (needs 45%)")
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
        aim = getattr(self, "_place_aim", None)
        if (os.environ.get("K9D_CHECK_AIM", "1") != "0" and aim is not None and aim["name"] == name
                and aim["target"] == target and aim["mode"] == mode and aim["fixed"]):
            # v2 (general): a fixed target (a caddy's compartment, a drawer, a cabinet) has not moved: check against
            # the place it was aimed at. Worked out again from a view with the thing now in it, the compartments
            # came out different (the one meant was split by what now stands in it) and a cup put correctly in the
            # back compartment was "missed", picked out again and the time ran out (seen)
            ctr, half, surf = aim["ctr"], aim["half"], aim["surf"]
        else:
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

    def free_spot(self, center, half, surf, exclude, walls=None, rot=0.0, prefer="near", soft=None, soft_m=0.0):
        """Where to put the held object's centre near center (within half) so that its footprint (turned by rot, as
        it will be put down) keeps clear of everything else. prefer: "near" the centre; "corner" (v2 packing: as far
        from the middle as it stands clear, leaving the most room for what comes next); "clear" (v2 packing: where
        it has the most room all round)."""
        H = self.held_points()
        foot = H[:, :2] - footprint_centre(H, self.ent[self.held["name"]].kind)
        if rot:
            cr, sr = np.cos(rot), np.sin(rot)
            foot = foot @ np.array([[cr, -sr], [sr, cr]]).T
        hh = float(np.ptp(H[:, 2]))
        O = self.others(exclude=exclude)
        O = O[(O[:, 2] > surf + 0.006) & (O[:, 2] < surf + 0.25)]
        isw = np.zeros(len(O), bool)
        if walls is not None and len(walls):
            Wl = walls[(walls[:, 2] > surf + 0.004) & (walls[:, 2] < surf + hh + 0.02)]
            O = np.concatenate([O, Wl])
            isw = np.concatenate([isw, np.ones(len(Wl), bool)])
        if len(O):
            keep = np.all(np.abs(O[:, :2] - center) < half + 0.15, axis=1)
            O, isw = O[keep], isw[keep]
        if os.environ.get("K9D_DUMP_SPOT"):               # development: what a spot was chosen from
            k_ = len([f for f in os.listdir(os.path.dirname(os.environ["K9D_DUMP_SPOT"]))
                      if f.startswith(os.path.basename(os.environ["K9D_DUMP_SPOT"]))])
            np.savez(os.environ["K9D_DUMP_SPOT"] + f"_{k_}.npz", center=center, half=half, O=O, isw=isw, foot=foot, surf=surf,
                     prefer=prefer, rot=rot, walls=walls if walls is not None else np.zeros((0, 3)),
                     allO=self.others(exclude=exclude), held=H)
        Oz = O[:, 2] if len(O) else np.zeros(0)
        O = O[:, :2] if len(O) else O
        self._spot_clear = 1.0
        self._spot_low = surf
        if not len(O):
            return center
        tree = cKDTree(O)
        tree_s = None
        if soft is not None and len(soft) and soft_m > 0 and prefer == "clear":
            # v2 packing: the container's own points (its walls, as seen while it was empty) count soft_m less: things
            # may lean on them (see place: its visual walls stand inside its real ones)
            dsf, _ = cKDTree(np.asarray(soft)[:, :2]).query(O, k=1)
            is_s = (dsf < 0.006) | isw
            if is_s.any() and (~is_s).any():
                tree, tree_s = cKDTree(O[~is_s]), cKDTree(O[is_s])
            elif is_s.all():
                tree, tree_s = None, cKDTree(O)
        fs = foot[:: max(1, len(foot) // 300)]
        best, bkey, bclear = center, None, 1.0
        ng = 9 if prefer == "near" else 15
        for dx in np.linspace(-half[0], half[0], ng):
            for dy in np.linspace(-half[1], half[1], ng):
                c = center + np.array([dx, dy])
                clear = float(np.min(tree.query(fs + c, k=1)[0])) if tree is not None else 1.0
                if tree_s is not None:
                    clear = min(clear, float(np.min(tree_s.query(fs + c, k=1)[0])) + soft_m)
                if prefer == "corner":
                    # (v2: 8 mm clear of the walls, was 3: a can put in a basket's corner touched the wall's lower part,
                    # which leans in further than the cameras see it, tipped over and lay across half the floor - the
                    # next can then sat on it, its middle 1 cm above what counts as inside, seen twice)
                    cc_ = float(os.environ.get("K9D_CORNER_CLEAR", "0.008"))
                    key = (clear > cc_, min(abs(dx) / max(half[0], 1e-6), abs(dy) / max(half[1], 1e-6)) if clear > cc_ else clear,
                           float(np.linalg.norm(c - self.base_xy)))
                elif prefer == "clear":
                    key = (round(min(clear, 0.03), 3), -np.hypot(dx, dy))
                elif prefer == "low":
                    # v2 (packing with no room left): the spot where it comes to rest lowest. Under each point of its
                    # outline: the top of whatever is there (within 6 mm), else the floor; the mean of those is about
                    # how high its middle ends up (half on a tall thing, half on the floor: it leans, middle halfway)
                    nb = tree.query_ball_point(fs + c, 0.006)
                    sup = np.array([float(Oz[i].max()) if i else surf for i in nb])
                    low = float(sup.mean())
                    if os.environ.get("K9D_PACK_LOW_MID", "1") != "0":
                        # v2 (general): with its middle over the other thing it does not lean, it sits on it (seen: a big
                        # can whose middle was 3.3 cm from a small can's middle, on that can's edge, ended up on top of
                        # it, its middle 0.7 cm above what counts as inside; the mean said 1 cm above the floor)
                        nc = tree.query_ball_point(c, 0.015)
                        if nc:
                            low = max(low, float(Oz[nc].max()))
                    # its middle over the container's own wall: it tips out over the edge (seen). The middle must stay
                    # 1.2 cm inside the wall (then at worst it leans on the wall, inward)
                    on_wall = bool(isw.any()) and float(np.min(np.linalg.norm(O[isw] - c, axis=1))) < 0.012
                    key = (not on_wall, -round(low, 3), clear)
                else:
                    key = (clear > 0.012, -np.hypot(dx, dy) if clear > 0.012 else clear)
                if bkey is None or key > bkey:
                    best, bkey, bclear = c, key, clear
                    if prefer == "low":
                        self._spot_low = low
        if (prefer == "near" and bclear < float(os.environ.get("K9D_SPOT_CENTER", "0.004"))
                and os.environ.get("K9D_SPOT_CENTER", "0.004") != "0"):
            # v2 (general): it does not fit anywhere (no spot keeps it clear of the walls or what stands there): then
            # where it touches least is no better than any other, and it had moved the thing off the middle. What
            # counts is its middle being in the place: the middle. (Seen: a mug too wide for a caddy's 5.6 cm
            # compartment set 3.6 cm off its middle for 2 mm more clearance; it rested on the walls just outside the
            # compartment's extent; centred, it rests on them inside it)
            best = center
        self._spot_clear = bclear
        return best

    def place(self, target, mode="on", drop=0.012, slot=None, rel=None):
        lay_u = None                           # v2: lay the held thing down this way after its base reaches the floor
        soft_spot = None                       # v2 packing: the container's own points, when the spot leans on its walls
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        hname = self.held["name"]
        kind_t = self.ent[target].kind.lower()
        movable_t = "drawer" not in kind_t and "cabinet" not in kind_t and "compartment" not in kind_t
        ctr, half, surf, walls = self.target_surface(target, mode)
        seen_empty = self.rgbd is not None and target in getattr(self, "_seen_above", set())
        if rel is None and any(k in kind_t for k in ("basket", "tray", "plate", "bowl")) and not seen_empty:
            # look at the whole container from above it first (the first view may have seen only part of it, and an
            # arm passing by may have pushed it since)
            hi0 = self.held_info()
            Tt0 = self.ent[target].P                 # the held thing must hang clear above the container's rim
            z_look = max(surf + 0.18, float(Tt0[:, 2].max()) - hi0["bottom"] + 0.04)
            look_at = ctr - hi0["off"]
            if self.rgbd is not None and os.environ.get("K9D_RGB_SIDE_LOOK", "1") != "0":
                # colour version: the held thing hangs right under the hand camera and hides what is below it; look
                # from beside the container (short of it, on the way there), so all of it is in view
                cur_ = arm.pos()[:2]
                u_ = ctr - cur_
                dist_ = float(np.linalg.norm(u_))
                Hh_ = self.held_points()
                r_h = float(np.max(np.linalg.norm(Hh_[:, :2] - Hh_[:, :2].mean(0), axis=1)))
                r_t = float(np.max(np.linalg.norm(Tt0[:, :2] - ctr, axis=1))) if len(Tt0) else 0.05
                d_off = float(np.clip(r_h + r_t + 0.02, 0.08, 0.16))
                if dist_ > 1e-3:
                    look_at = ctr - u_ / dist_ * min(d_off, dist_) if dist_ > d_off else cur_
                z_look = max(z_look, surf + 0.22)
            self.transit(look_at, max(z_look, arm.pos()[2]), arm.yaw())
            sc_ = self.refresh()
            self.relocate(target)
            if self.rgbd is not None:
                n0 = len(self.ent[target].P)
                self.grow_entity(target, sc_)
                Tp = self.ent[target].P
                if os.environ.get("K9D_DEBUG_RGB2"):      # DEVELOPMENT ONLY
                    np.savez(os.environ["K9D_DEBUG_RGB2"], T=Tp, S=sc_.P, C=sc_.C, lab=sc_.lab)
                self.log(f"  {target} seen from above (colour): {n0} -> {len(Tp)} points, x {Tp[:, 0].min():.3f}..{Tp[:, 0].max():.3f}"
                         f" y {Tp[:, 1].min():.3f}..{Tp[:, 1].max():.3f}")
            ctr, half, surf, walls = self.target_surface(target, mode)
        elif movable_t:
            self.relocate(target)
            ctr, half, surf, walls = self.target_surface(target, mode)
        # v2 (general): what this was aimed at, for the check after letting go (see placed_ok)
        self._place_aim = dict(name=hname, target=target, mode=mode, ctr=np.array(ctr, float).copy(),
                               half=np.array(half, float).copy(), surf=float(surf), fixed=not movable_t)
        if mode == "in" and rel is None and "drawer" in kind_t and os.environ.get("K9D_TALL_SIDE", "1") != "0":
            # version 2: a thing too tall to stand in the drawer when it shuts goes near one side wall, so that it can be
            # pushed over across the drawer and lie in it (see tip_over)
            c_d, n_d, face_d, vert_d, bar_d = self.drawer_geom(target)
            Hh = self.held_points()
            room = float(np.percentile(bar_d[:, 2], 95)) + float(os.environ.get("K9D_DRAWER_HEADROOM", "0.025")) - surf
            # v2: laid down only if it is too tall standing and taller than it is wide (a bottle); the held cloud's
            # height misleads for a thing hanging tilted in the fingers (a bowl: it is set level instead)
            h_st, w_st = getattr(self, "_stand_dims", {}).get(hname, (float(np.ptp(Hh[:, 2])), 0.0))
            if h_st > room and h_st > 1.2 * w_st:
                t_d = np.array([-n_d[1], n_d[0]])
                Q = self.drawer_inside(target)[3]
                if len(Q) > 20:
                    lat = (Q[:, :2] - ctr) @ t_d
                    lo_l, hi_l = np.percentile(lat, [4, 96])
                    r_h = float(np.percentile(np.linalg.norm(Hh[:, :2] - footprint_centre(Hh, self.ent[hname].kind), axis=1), 95))
                    side = lo_l if abs(lo_l) > abs(hi_l) else hi_l        # the farther wall: the more room to fall across
                    r_out = np.asarray(ctr, float) - self.base_xy
                    r_out = r_out / (np.linalg.norm(r_out) + 1e-9)
                    if os.environ.get("K9D_LAY_AWAY", "1") != "0" and abs(float(t_d @ r_out)) > 0.3:
                        # v2 (general, the arm's own geometry): laid down toward the arm's base, the fingers turn to
                        # point at the base and the wrist swings out away from it; far out that is past the arm's reach
                        # and the hand rose instead of pivoting: the bottle was lifted 25 cm and dropped (seen). Laid
                        # away from the base, the wrist comes in. So its base goes by the wall nearer the arm
                        side = lo_l if float(t_d @ r_out) > 0 else hi_l
                    sh = side - np.sign(side) * (r_h + 0.012)
                    ctr = ctr + t_d * sh
                    self.log(f"  {hname} is {np.ptp(Hh[:, 2]) * 100:.0f} cm tall, {target} has {room * 100:.0f} cm: put near its side wall "
                             f"({sh * 100:.1f} cm), to lay it down after")
                    # (v2: let go standing by the wall, then pushed over (place's caller, tip_over), by default: laid
                    # down in the hand, the 70 deg turn about its base edge jammed the arm near its stops and the bottle
                    # slipped; 6/8 and 373-499 of 520 steps vs 8/8 and 305-347 steps, same 8 layouts)
                    if os.environ.get("K9D_LAYDOWN", "0") == "1":
                        lay_u = -np.sign(side) * t_d          # DEV option: laid down in the hand, across the drawer
        if rel is not None:                     # next to the target, on the same support
            T = self.ent[target].P
            d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
            ext = float(np.max((T[:, :2] - ctr) @ d))
            H = self.held_points()
            reach_back = float(np.max((footprint_centre(H, self.ent[hname].kind) - H[:, :2]) @ d))   # held part toward the target
            sd = getattr(self, "_stand_dims", {}).get(hname)
            if sd is not None and float(np.ptp(H[:, 2])) > sd[0] + 0.03 and os.environ.get("K9D_NEXT_STAND", "1") != "0":
                # v2 (general): it hangs tipped in the fingers (a plate held by its rim) and will lie as it stood once set
                # down: its reach toward the target is then half its standing width, not that of the tipped outline
                # (seen: a plate's spot 3 cm too near the stove, at the very edge of the area 'in front' of it)
                reach_back = max(reach_back, 0.5 * float(sd[1]))
            # (K9D_NEXT_MIN, off: a minimum distance of the middle from the target's edge. Checked against every
            # next-to area in LIBERO-PRO and LIBERO-90: 'in front of the stove' wants the middle 7-15 cm out, 'right of
            # the plate' at most ~6 cm; no one distance serves both, and the plate's five cells weigh more)
            ctr = ctr + d * (ext + max(max(reach_back, 0.01) + 0.018, self.next_min(target)))
            surf = self.support_z(T)
            half = np.array([0.02, 0.02])
            walls = None
        kt = self.ent[target].kind.lower()
        if os.environ.get("K9D_DUMP_TARGET") and rel is None:          # DEVELOPMENT ONLY (never in a real run)
            try:
                E_ = getattr(self.arm, "E", None)
                tp_ = {n_: np.array(E_.sim.data.body_xpos[i_]) for n_, i_ in E_.obj_body_id.items()} if E_ is not None else {}
                np.savez(f"{os.environ['K9D_DUMP_TARGET']}_{os.getpid()}_{self.arm.t}.npz", T=self.ent[target].P, ctr=np.asarray(ctr, float),
                         kind=kt, mode=mode, names=np.array(list(tp_.keys())), pos=np.array(list(tp_.values())) if tp_ else np.zeros((0, 3)))
            except Exception as ex_:
                self.log(f"    (dump-target failed: {ex_})")
        half_orig = np.array(half, float)
        single = rel is None and mode == "on" and any(k in kt for k in ("burner", "stove", "plate"))
        far_out = False
        if rel is None and any(k in kt for k in ("burner", "stove")) and self.reach(ctr, surf + 0.15) > 0.72:
            # the target is at the edge of what the arm can reach: use its near side
            r = ctr - self.base_xy
            r = r / (np.linalg.norm(r) + 1e-9)
            room = float(np.abs(r) @ half_orig) * (0.6 if single else 0.8)
            sh = min(room, self.reach(ctr, surf + 0.15) - 0.72)
            if os.environ.get("K9D_FAR_SHIFT_FULL", "0") != "0":
                # v2 (option, general): the 0.72 m is the burner's middle; the hand, holding a pot by its top or handle,
                # stands up to 5 cm farther out, and there the arm stuck (seen: the hand 8-13 cm past a bent-elbow
                # reach, 2 of 3 such layouts out of steps). The cooking area takes the pot anywhere in its middle part:
                # use all the room allowed on the near side, not only enough to bring the middle to 0.72 m
                sh = room
            fmin_ = float(os.environ.get("K9D_FAR_SHIFT_MIN", "0"))
            if fmin_ > 0:
                # (option: at least this much toward the arm when far out - the room read off the burner's own points
                # came out 1.3 cm, though the cooking area reaches 7.5 cm round its middle)
                sh = max(sh, fmin_)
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
            pack = None
            inner = None
            if (not single and mode == "in" and rel is None and os.environ.get("K9D_PACK", "1") != "0"
                    and any(k in kt for k in ("basket", "tray", "box", "bin", "crate"))):
                # v2 (general packing): several things into one container. Slots a fixed few cm apart put a wide thing
                # where the next one had to go. Each thing's slot now leaves room for the widths of those still to
                # come (unchanged when all are small); when they cannot stand side by side along the container, the
                # first ones go into a corner and the last one where the cameras see the most room.
                Hh = self.held_points()[:, :2]
                e0 = np.ptp(Hh, axis=0) / 2
                inner = np.maximum(half_orig + 0.045 - 0.012, 0.01)       # the floor inside the walls (rim rectangle less walls)
                self._cont_pts = getattr(self, "_cont_pts", {})
                if slot[0] == 0 or target not in self._cont_pts:
                    # (the container as seen while still empty: all that stands inside and around its rim is its own)
                    Oc_ = self.others(exclude=(target, hname))
                    self._cont_pts[target] = Oc_[np.all(np.abs(Oc_[:, :2] - ctr) < inner + 0.04, axis=1)
                                                 & (Oc_[:, 2] > surf + 0.004) & (Oc_[:, 2] < surf + 0.25)] if len(Oc_) else Oc_
                widths = list(slot[2]) if len(slot) > 2 and slot[2] else None
                want = (slot[0] - (slot[1] - 1) / 2) * sp
                if slot[0] < slot[1] - 1:
                    rest = sum(widths[slot[0] + 1:]) if widths else 0.0
                    lo_a = -(inner[ax] - e0[ax] - 0.006)
                    hi_a = inner[ax] - rest - e0[ax] - 0.012
                    if hi_a >= lo_a:
                        off[ax] = float(np.clip(want, lo_a, hi_a))
                        if abs(off[ax] - want) > 0.004:
                            self.log(f"  {hname} goes {100 * off[ax]:.1f} cm off the middle of {target} (not {100 * want:.1f}): room for what comes next")
                    else:
                        pack = "corner"
                        self.log(f"  {hname} and what comes next do not fit side by side in {target}: into a corner, leaving the most room")
                else:
                    off[ax] = want
            else:
                off[ax] = (slot[0] - (slot[1] - 1) / 2) * sp
            if pack == "corner":
                half = np.maximum(inner - e0 - 0.002, 0.003)
            else:
                ctr_nom = ctr + off
                prev = getattr(self, "_slot_prev", {}).get(target)
                if (single and slot[0] > 0 and prev in self.ent and len(self.ent[prev].P) > 20
                        and os.environ.get("K9D_SLOT_FOLLOW", "1") != "0"):
                    # v2 (general): side by side on one burner or plate: the next thing goes one slot along from where
                    # the earlier one really came to rest (as the cameras see it now), not from where it was meant to
                    # stand (seen: a pot let go 2 cm toward the next one's place; the next pot came down on it and
                    # both went over)
                    pc = footprint_centre(self.ent[prev].P, self.ent[prev].kind)
                    sgn = 1.0 if off[ax] >= 0 else -1.0
                    want_ax = float(pc[ax]) + sgn * sp
                    if abs(want_ax - ctr_nom[ax]) > 0.004:
                        lim = float(ctr[ax]) + sgn * max(float(half_orig[ax]) + 0.02, abs(float(off[ax])))
                        want_ax = min(want_ax, lim) if sgn > 0 else max(want_ax, lim)
                        self.log(f"  {prev} stands {100 * (float(pc[ax]) - (float(ctr[ax]) - float(off[ax]))):+.1f} cm from its place: "
                                 f"{hname} goes {100 * (want_ax - ctr_nom[ax]):+.1f} cm along from its own")
                        ctr_nom[ax] = want_ax
                ctr = ctr_nom
                half = np.minimum(half, half_orig / slot[1])
        else:
            slot_turn = None
            pack = None
            inner = None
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
        xy = self.free_spot(ctr, half, surf, exclude=(target,), walls=walls, rot=align or 0.0, prefer=pack or "near")
        if inner is not None and pack is None and getattr(self, "_spot_clear", 1.0) <= 0.012:
            # v2 packing: no clear spot in its own slot (something wide is in the way): anywhere on the container's
            # floor where the cameras see the most room
            Hh = self.held_points()[:, :2]
            ctr_c = ctr - off
            xy = self.free_spot(ctr_c, np.maximum(inner - np.ptp(Hh, axis=0) / 2 - 0.002, 0.003), surf, exclude=(target,),
                                walls=walls, rot=align or 0.0, prefer="clear")
            self.log(f"  no room for {hname} in its slot in {target}: put where there is most room, "
                     f"({xy[0]:.3f},{xy[1]:.3f}), {100 * self._spot_clear:.1f} cm clear")
            cp_ = getattr(self, "_cont_pts", {}).get(target)
            if self._spot_clear < 0.004 and cp_ is not None and len(cp_) and os.environ.get("K9D_PACK_SOFT", "0") == "0":
                import sys as _sys
                print("    (pack-soft) skipped", file=_sys.stderr, flush=True)      # (development marker only)
            if (self._spot_clear < 0.004 and cp_ is not None and len(cp_) and os.environ.get("K9D_PACK_SOFT", "0") != "0"):
                # (v2: OFF since 3 Dec: every episode where this step acted on seeds 9826-9828 went better without it,
                # straight to 'where it rests lowest' below: 26/26 vs 24/26, 0 lost; over all past rounds this step
                # worked in 100 of 110 episodes, the 'lowest' one in 418 of 432)
                # v2 (general packing): a container's walls as the cameras see them can stand inside its real ones (a
                # basket's woven walls: 8.3 x 11.2 cm inside as seen at mid height, 12.4 x 13.5 cm as it really is, by
                # its own model), so a second can "had no room" and was set on the first can's edge, from where it
                # bounced out over the wall (seen). Its own walls (as seen while it was empty) count 1.5 cm softer:
                # the thing may lean on them; other things in it stay hard
                sm_ = float(os.environ.get("K9D_PACK_SOFT_M", "0.015"))
                xs_ = self.free_spot(ctr_c, np.maximum(inner - np.ptp(Hh, axis=0) / 2 - 0.002 + sm_, 0.003), surf,
                                     exclude=(target,), walls=walls, rot=align or 0.0, prefer="clear", soft=cp_, soft_m=sm_)
                if self._spot_clear >= 0.004:
                    self.log(f"  ... with its own walls taken {100 * sm_:.1f} cm softer (things lean on them): "
                             f"({xs_[0]:.3f},{xs_[1]:.3f}), {100 * self._spot_clear:.1f} cm clear by that count")
                    xy = xs_
                    soft_spot = cp_
            if self._spot_clear < 0.004 and os.environ.get("K9D_PACK_LOW", "1") != "0":
                # v2 (general packing): no room anywhere on the floor. "Most room" then is any spot, often on top of
                # what is already in (seen: a box set on a big can, its middle 0.3 cm above what counts as inside).
                # Instead: the spot, and which way round, where it comes to rest LOWEST - it may lean on the other
                # thing with most of it on the floor
                best_l = None
                for r_ in ([align] if align is not None else [0.0, np.pi / 2]):
                    cr_, sr_ = np.cos(r_), np.sin(r_)
                    Hr = (Hh - Hh.mean(0)) @ np.array([[cr_, -sr_], [sr_, cr_]]).T
                    hr = np.maximum(inner - np.ptp(Hr, axis=0) / 2 - 0.002, 0.003)
                    xy_ = self.free_spot(ctr_c, hr, surf, exclude=(target,), walls=walls, rot=r_, prefer="low")
                    k_ = (self._spot_low, -self._spot_clear)
                    if best_l is None or k_ < best_l[0]:
                        best_l = (k_, xy_, r_)
                (lw, _), xy, r_b = best_l
                self._packed_low = True
                self._packed_low_z = float(lw)
                align = r_b
                rots = [r_b, r_b + np.pi, r_b - np.pi]
                self.log(f"  ... no room anywhere: where it rests lowest instead, ({xy[0]:.3f},{xy[1]:.3f}) turned "
                         f"{np.degrees(r_b):.0f} deg, {100 * (lw - surf):.1f} cm above the floor on average")
        best = None
        Sh_, hb_all = None, []
        near_first = False
        if align is None and os.environ.get("K9D_PLACE_NEAR_FIRST", "0") != "0":
            # v2 (general; fix 31, 3 Dec): a thing held off its middle (a bowl by its rim, ~6 cm) and set down far out
            # with the hand on its far side: the hand must reach 6 cm past the spot, to the edge of the arm's reach,
            # where the hand is tipped for the set-down and the thing lands 2-5 cm off (seen: 25 of 40 such set-downs
            # missed, a bowl onto a far plate 13 of 16). Turned on the way (a quarter or half turn), the hand comes
            # down on the side toward the arm's base instead. When the hand would be far out as it holds the thing,
            # the turn that brings the hand nearest the base wins over not turning (the other checks stay first).
            # NOT KEPT (off): 12 far set-downs, gained 5, lost 1, but 3 ran out of steps (the arm stalled far out with
            # its elbow at its stop on the way); fix 32 alone gained 6, lost 0 on the same 12, and with both on 2 of
            # the first 4 still ran out of steps
            off0_ = np.asarray(hi["off"], float)
            hp0_ = np.array([xy[0] - off0_[0], xy[1] - off0_[1]])
            if (float(np.linalg.norm(off0_)) > 0.02
                    and self.reach(hp0_, surf + drop - hi["bottom"]) > float(os.environ.get("K9D_PLACE_NEAR_R", "0.72"))):
                near_first = True
                rots = list(rots) + [np.pi]
        long_turn = {}
        for rot in rots:
            cr, sr = np.cos(rot), np.sin(rot)
            off = np.array([[cr, -sr], [sr, cr]]) @ hi["off"]
            q7s_ = arm.q7_pred(yaw + rot, xy - off)
            q = abs(q7s_)
            if q > arm.Q7_LIM and os.environ.get("K9D_LONG_TURN", "1") != "0":
                # v2 (general; fix 41, 3 Dec): turned the short way the wrist would pass its stop; turned the long way
                # round (the same heading in the end, the wrist a full turn lower) it may stay inside its range. The
                # controller always turns the short way, so the long turn is made in steps before the carry (see
                # below). Seen: the second moka pot, the hand on its near side needed the wrist at 3.6 rad (stop
                # 2.9); the other way round put the hand on its far side, 11 cm past the bent-elbow reach: the arm
                # stalled and the pot slipped out (5 of 8 layouts). KEPT: 10_swap-8 x 8 seeds 2 -> 4 (gained 2, lost 0); 58
                # other libero_10 episodes (6 tasks x 5 variants x 2 seeds): it never acted. (A wider wrist limit, 2.75:
                # it then acted on the 4 still failing, which still failed, stalled far out)
                ql_ = abs(q7s_ - 2 * np.pi * np.sign(q7s_))
                if ql_ < float(os.environ.get("K9D_LONG_TURN_LIM", str(arm.Q7_LIM - 0.1))):
                    long_turn[round(float(rot), 4)] = True
                    q = min(ql_, arm.Q7_LIM)
            far = False
            if os.environ.get("K9D_PLACE_REACH", "1") != "0" and float(np.linalg.norm(off)) > 0.02:
                # v2 (general): a thing gripped off its middle (a pot by its handle) can be put down either way round:
                # not the way that needs the hand farther out than the arm reaches with its elbow bent (seen: the
                # handle turned away from the arm, the hand had to be 0.86 m out; it could not, and the pot was
                # dragged over on to its side together with the one already there)
                hp = np.array([xy[0] - off[0], xy[1] - off[1], surf + drop - hi["bottom"]])
                far = not self.reach_ok(hp, rdown(yaw + rot), margin=0.03, q4_max=float(os.environ.get("K9D_PLACE_Q4", "-0.2")))
                if not far and os.environ.get("K9D_PLACE_ROOM_FAR", "0") != "0":
                    # v2 (general; fix 40, 3 Dec): the solver above reaches the hand with the elbow almost straight,
                    # where the arm can no longer be steered; the set-down there needs the wrist within the bent-elbow
                    # reach, or within what tipping the hand up to 26 deg gives (~6 cm; see _far_tilt). A way round
                    # needing more counts as out of reach (seen: the second moka pot turned so the hand was on its far
                    # side, the wrist ~11 cm past the bent-elbow reach: the arm stalled 11 cm short and the pot slipped
                    # out; the other way round, hand toward the base, was within a tipped reach). NOT KEPT (off): no
                    # change on 8 seeds (every way round was already out of reach; the wrist's stop decided: fix 41)
                    try:
                        room_ = arm.wrist_room(hp, rdown(yaw + rot), q4=float(os.environ.get("K9D_FAR_TILT_Q4", "-1.0")))
                        far = room_ < -float(os.environ.get("K9D_PLACE_ROOM_MAX", "0.06"))
                    except Exception:
                        pass
                if os.environ.get("K9D_DEBUG_FAR"):
                    ik_ = arm.ik(hp, rdown(yaw + rot), prefer="margin")
                    print(f"   ROT {np.degrees(rot):.0f}: hand {np.round(hp, 3).tolist()} reach {self.reach(hp[:2], hp[2]):.3f} far {far} ik err {ik_[0]:.3f} rerr {ik_[1]:.3f} "
                          f"margin {ik_[2]:.2f} q {np.round(ik_[3], 2).tolist()} q7pred {q:.2f}", flush=True)
            # v2 (general): when every way round is far out, the one with the hand nearest the arm's base (seen: a
            # moka pot held 4 cm off its middle, turned so the hand was on its far side, 0.90 m out: the set-down took
            # 220 steps of stretching; the other way round the hand would have been 8 cm nearer)
            hd = 0.0
            if os.environ.get("K9D_PLACE_NEAR_HAND", "1") != "0":
                hp_ = np.array([xy[0] - off[0], xy[1] - off[1]])
                if self.reach(hp_, surf + drop - hi["bottom"]) > float(os.environ.get("K9D_PLACE_NEAR_R", "0.72")):
                    hd = float(np.linalg.norm(hp_ - self.base_xy))   # far out: the hand nearer the base
            hb = 0
            if mode == "on" and os.environ.get("K9D_PLACE_HAND_CLEAR", "1") != "0":
                # v2 (general): the hand's own body (21 x 7 cm across the fingers' closing line, from 3 cm above the grip)
                # comes down with the thing: of the ways round, not one where it lands on a neighbour (seen: a box set
                # down beside a plate with the hand across the plate's side; its end knocked the mug on the plate over)
                if Sh_ is None:
                    Sh_ = self.others(exclude=(hname,))
                ph_ = np.array([xy[0] - off[0], xy[1] - off[1], surf + drop - hi["bottom"]])
                if len(Sh_):
                    u_h = np.array([np.cos(yaw + rot), np.sin(yaw + rot)])
                    rel_h = Sh_ - ph_
                    hb = int(np.sum((np.abs(rel_h[:, :2] @ u_h) < 0.108) & (np.abs(rel_h[:, :2] @ np.array([-u_h[1], u_h[0]])) < 0.038)
                                    & (rel_h[:, 2] > 0.03) & (rel_h[:, 2] < 0.25)))
                hb_all.append((round(float(np.degrees(rot))), hb))
            key = (far, q > arm.Q7_LIM, hb > int(os.environ.get("K9D_PLACE_HAND_HITS", "40")),
                   round(hd, 2) if near_first else 0.0, abs(rot) > 0 if align is None else 0, round(hd, 2), q)
            if best is None or key < best[0]:
                best = (key, rot, off)
        _, rot, off = best
        if near_first and abs(rot) > 1e-6:
            hp1_ = np.array([xy[0] - off[0], xy[1] - off[1]])
            self.log(f"  {hname}: far out, set down turned {np.degrees(rot):.0f} deg so the hand comes down on its side "
                     f"toward the arm's base (reach {self.reach(hp1_, surf + drop - hi['bottom']):.2f} m instead of "
                     f"{self.reach(hp0_, surf + drop - hi['bottom']):.2f} m)")
        if hb_all and any(h_ > int(os.environ.get("K9D_PLACE_HAND_HITS", "40")) for _, h_ in hb_all) and abs(rot) > 1e-6 and align is None:
            self.log(f"  {hname}: set down turned {np.degrees(rot):.0f} deg, so the hand's body clears what stands nearby "
                     f"(points under it each way round: {hb_all})")
        if align is not None:
            self.log(f"  turning {hname} by {np.degrees(rot):.0f} deg to line it up with {target}")
        yaw = yaw + rot
        packed_low, self._packed_low = getattr(self, "_packed_low", False), False
        # v2 (general): onto a fixed cooking area or a cabinet's top as well, when one thing goes there (its area is wide:
        # a stove's counts 15 x 15 cm). Seen: a wine rack's top bar stood over the burner's middle, 23 cm up; the bowl
        # was stopped on it 20 cm above the burner and let go there; it hung on the open fingers. Only to a spot that is
        # wholly clear
        on_clear = (mode == "on" and rel is None and not (slot is not None and slot[1] > 1)
                    and os.environ.get("K9D_DROP_CLEAR_ON", "1") != "0"
                    and any(k in kind_t for k in ("burner", "stove", "cabinet")))
        if ((mode == "in" or on_clear) and os.environ.get("K9D_DROP_CLEAR", "1") != "0" and not packed_low and soft_spot is None
                and not any(k in kind_t for k in ("microwave", "compartment", "caddy", "slot", "rack"))):
            # (not for a spot chosen to lean on a packed container's own walls: shifting it from them "to where the way down
            # is clear" moved a can onto the basket's rim, seen twice)
            # v2 (general): the way straight down into the container must be clear for the held thing's whole outline:
            # e.g. the cabinet above the back of a drawer (the handles of the drawers above stand 2.6 cm out over it),
            # a basket's handle, the container's own walls. Seen: a bowl's back edge caught on the handle above, 15 cm up; let go there it fell
            # onto the front wall and the drawer could not be shut. Shift the spot (up to 4 cm) to where it is clear.
            Hh_ = self.held_points()
            cr_, sr_ = np.cos(rot), np.sin(rot)
            fp_ = (Hh_[:, :2] - footprint_centre(Hh_, self.ent[hname].kind)) @ np.array([[cr_, -sr_], [sr_, cr_]]).T
            fp_ = fp_[:: max(1, len(fp_) // 200)]
            zb_ = surf + drop + 0.006
            O_ = self.others(exclude=(hname,))
            # (all the way up past where it hangs when it comes over the spot: a basket's handle arching over its middle
            # is in the way too - seen: butter let go onto a basket's handle, 13 cm above its floor)
            O_ = O_[(O_[:, 2] > zb_) & (O_[:, 2] < zb_ + float(np.ptp(Hh_[:, 2])) + 0.16)]
            O_ = O_[np.linalg.norm(O_[:, :2] - xy, axis=1) < 0.25]
            if len(O_):
                tr_ = cKDTree(O_[:, :2])
                n_d = getattr(self.ent[target], "normal", None)
                n_d = np.asarray(n_d, float)[:2] if n_d is not None else np.array([1.0, 0.0])
                t_d = np.array([-n_d[1], n_d[0]])

                def hits(q):
                    dd_, _ = tr_.query(fp_ + q, k=1, distance_upper_bound=0.004)
                    return int(np.isfinite(dd_).sum())
                h0 = hits(xy)
                if h0 > 0:
                    best_ = (h0, 0.0, xy)
                    for sa in np.arange(-0.04, 0.0401, 0.005):
                        for sl in np.arange(-0.03, 0.0301, 0.005):
                            q = xy + n_d * sa + t_d * sl
                            k_ = (hits(q), float(np.hypot(sa, sl)))
                            if k_ < best_[:2]:
                                best_ = (k_[0], k_[1], q)
                    own_only = False
                    if os.environ.get("K9D_DEBUG_DROP_OWN"):
                        import sys as _sys
                        Pt_d = self.ent[target].P if target in self.ent else np.zeros((0, 3))
                        if walls is not None and len(walls):
                            Pt_d = np.vstack([Pt_d, walls])
                        dd_d, _ = cKDTree(Pt_d).query(O_, k=1, distance_upper_bound=0.006) if len(Pt_d) else (np.full(len(O_), np.inf), None)
                        rz_d = float(np.percentile(self.ent[target].P[:, 2], 97)) if target in self.ent else 0.0
                        Ow_d = O_[~(np.isfinite(dd_d) & (O_[:, 2] < rz_d + 0.01))]
                        dq_, _ = cKDTree(Ow_d[:, :2]).query(fp_ + xy, k=1, distance_upper_bound=0.004) if len(Ow_d) else (np.full(len(fp_), np.inf), None)
                        hit_i_ = sorted({j_ for l_ in tr_.query_ball_point(fp_ + xy, 0.004) for j_ in l_})
                        Hh_d = O_[hit_i_]
                        if len(Hh_d):
                            print(f"    (drop-own) the {len(Hh_d)} points in the way at the spot: x {Hh_d[:, 0].min():.3f}..{Hh_d[:, 0].max():.3f} "
                                  f"y {Hh_d[:, 1].min():.3f}..{Hh_d[:, 1].max():.3f} z {Hh_d[:, 2].min():.3f}..{Hh_d[:, 2].max():.3f} "
                                  f"(release bottom z {zb_:.3f}, held height {float(np.ptp(Hh_[:, 2])):.3f})", file=_sys.stderr, flush=True)
                        print(f"    (drop-own) kind {kind_t} xy {np.round(xy, 3).tolist()} ctr {np.round(ctr, 3).tolist()} best {best_[:2]} "
                              f"O {len(O_)} own-match {int(np.isfinite(dd_d).sum())} rimz {rz_d:.3f} non-wall {len(Ow_d)} "
                              f"non-wall hits at xy {int(np.isfinite(dq_).sum())} sample {np.round(Ow_d[:5], 3).tolist()}", file=_sys.stderr, flush=True)
                    if (best_[1] > 0 and best_[0] > 0 and mode == "in" and os.environ.get("K9D_DROP_OWN", "1") != "0"
                            and any(k in kind_t for k in ("basket", "tray")) and target in self.ent
                            and len(self.ent[target].P) > 30 and float(np.linalg.norm(np.asarray(xy) - ctr)) < 0.015):
                        # v2 (general): set in the very middle of a rim-shaped container (it holds nothing yet), no spot
                        # near is clear, and all that is in the way there is the container's own walls (none of it
                        # above the rim, as a handle arching over the middle would be): the held thing is wider than its
                        # inside as the cameras see it. A wall's inner face is seen fully on the far side and hardly at
                        # all on the near side, so "fewest wall points in the way" leans the spot toward the near wall
                        # (seen: a big can moved 2.6 cm off a basket's middle came down on its near wall and stayed on
                        # it). The middle of the rim is the middle of its inside: kept there
                        Pt_ = self.ent[target].P
                        rimz_ = float(np.percentile(Pt_[:, 2], 97))
                        if walls is not None and len(walls):      # (its whole group's walls, not only the named part)
                            Pt_ = np.vstack([Pt_, walls])
                        try:                                       # and the rest of its connected group (its inner wall
                            from vfixtures import group_of         # faces sloping in below the rim)
                            G_ = group_of(self.others(exclude=[n_ for n_ in self.ent if n_ != target]), self.ent[target].P, box=0.2)
                            if len(G_):
                                Pt_ = np.vstack([Pt_, G_])
                        except Exception:
                            pass
                        dO_, _ = cKDTree(Pt_).query(O_, k=1, distance_upper_bound=0.006)
                        Ow_ = O_[~(np.isfinite(dO_) & (O_[:, 2] < rimz_ + 0.01))]     # all but its walls
                        if not len(Ow_):
                            own_only = True
                        else:
                            to_ = cKDTree(Ow_[:, :2])

                            def hits_o(q):
                                dd_, _ = to_.query(fp_ + q, k=1, distance_upper_bound=0.004)
                                return int(np.isfinite(dd_).sum())
                            own_only = hits_o(xy) == 0
                        if own_only:
                            self.log(f"  the way down into {target} at ({xy[0]:.3f},{xy[1]:.3f}) meets only {target}'s own walls "
                                     f"({h0} points; no clear spot near, best {best_[0]}): {hname} is wider than its inside "
                                     f"as seen; kept at that spot")
                    if best_[1] > 0 and not (on_clear and best_[0] > 0) and not own_only:
                        self.log(f"  the way down {'onto' if on_clear else 'into'} {target} at ({xy[0]:.3f},{xy[1]:.3f}) is not clear "
                                 f"for {hname} ({h0} points in its way): ({best_[2][0]:.3f},{best_[2][1]:.3f}) instead, {best_[0]} points")
                        xy = best_[2]
        goal_xy = xy - off
        if (os.environ.get("K9D_RIM_LAND_COMP", "1") != "0" and mode == "on" and rel is None and self.held
                and (self.held.get("grasp") or {}).get("kind") in ("rim", "rim-deep")
                and "bowl" in self.ent[hname].kind.lower()):
            # v2 (general; fix 32, 3 Dec): a bowl held by its rim hangs tipped in the fingers and, let go, rights itself
            # about its low side: it comes to rest nearer the hand than its model says, the more the farther from its
            # middle it is held (measured on 869 bowl set-downs, dev seeds: held 4.5-5 cm off its middle it landed 0.9 cm
            # toward the hand, 5-5.5 cm 1.2, 5.5-6 cm 1.7, 6.5+ cm 2.0; with the hand tipped far out 2.8-5.2 cm, and every
            # set-down 3+ cm off missed). Bring the hand that much nearer the spot. KEPT: 12 far set-downs 11 vs 5 (gained
            # 6, lost 0); all 62 bowl-onto-something tasks on seed 9850: gained 2, lost 0 (it acted in 58)
            no_ = float(np.linalg.norm(off))
            sh_ = float(os.environ.get("K9D_RIM_LAND_K", "0.7")) * max(0.0, no_ - float(os.environ.get("K9D_RIM_LAND_R0", "0.041")))
            sh_ = min(sh_, float(os.environ.get("K9D_RIM_LAND_MAX", "0.02")))
            if sh_ > 0.002 and no_ > 1e-6:
                goal_xy = xy - off * (1.0 - sh_ / no_)
                self.log(f"  {hname}: held by its rim {100 * no_:.1f} cm off its middle, it settles ~{100 * sh_:.1f} cm toward "
                         f"the hand: the hand comes that much nearer the spot")
        z_release = surf + drop - hi["bottom"]
        press_low = packed_low and os.environ.get("K9D_PACK_LOW_PRESS", "0") != "0"
        if press_low:
            # v2 (general packing, no room left): it is meant to lean on what is already in, most of it on the floor.
            # Let go just above whatever is under its outline (the rule below), it drops onto that thing's top edge and
            # topples the rest of the way down (seen: a can let go with its bottom 9 cm above the basket's floor, one
            # edge over another can's top, bounced out over the wall). Instead it goes on down until it rests on that
            # edge, leaning (the hand stops there), and is let go low
            z_release = max(surf + drop, getattr(self, "_packed_low_z", surf) + 0.005) - hi["bottom"]
        # nothing under the held object's outline may be higher than planned
        H = self.held_points()
        gp = arm.pos()
        cr, sr = np.cos(rot), np.sin(rot)
        F = (H[:, :2] - gp[:2]) @ np.array([[cr, -sr], [sr, cr]]).T + goal_xy
        if mode == "in":                   # into a container: its walls may come close to the outline, its floor may not
            F = goal_xy + 0.7 * (F - goal_xy)
        T = self.others(exclude=() if mode == "on" else ())
        T_static = T                                       # v2: the place as seen before the held thing gets there
        T = T[T[:, 2] < gp[2] + hi["bottom"] - 0.04]       # only what is well below the held object (it may hang tilted)
        if soft_spot is not None:
            # (leaning on its walls, see above: what lies under its outline's edge there is the wall it may lean on, and
            # the other things in it are at least 0.4 cm clear of the outline by that spot's own count. Let go as low as
            # the floor allows - the way down stops on the wall if it must - not above the wall's top: let go there, a
            # can fell out over the wall, seen; with the wall's points left out only where they matched the empty
            # container's to 1.5 cm, others seen from here still raised it 9 cm)
            T = T[:0]
        if len(T) and not press_low:
            dd, _ = cKDTree(F).query(T[:, :2], k=1)
            under = T[dd < 0.007]
            if len(under):
                zu = float(np.percentile(under[:, 2], 98))
                if zu + 0.006 - hi["bottom"] > z_release + 0.01:
                    top_u = under[np.argmax(under[:, 2])]
                    self.log(f"  under the held outline: {len(under)} pts up to z {zu:.3f}, highest at ({top_u[0]:.3f},{top_u[1]:.3f},{top_u[2]:.3f})")
                z_release = max(z_release, zu + 0.006 - hi["bottom"])
        self.log(f"  place {hname} {mode} {target}: spot ({xy[0]:.3f},{xy[1]:.3f}) surf {surf:.3f} hand ({goal_xy[0]:.3f},{goal_xy[1]:.3f},{z_release:.3f}) off ({off[0]:.3f},{off[1]:.3f}) bottom {hi['bottom']:.3f}")
        if os.environ.get("K9D_LAST_DROP", "8") != "0":
            arm.last_chance = (np.asarray(goal_xy, float).copy(), float(os.environ.get("K9D_LAST_DROP_TOL", "0.03")))
        Tt = self.ent[target].P if target in self.ent else None
        z_hover = z_release + 0.05
        if Tt is not None and rel is None:
            near_t = Tt[np.linalg.norm(Tt[:, :2] - xy, axis=1) < 0.15]
            if len(near_t):                       # the held object must hang clear above the target's rim when looked at
                z_hover = max(z_hover, float(near_t[:, 2].max()) - hi["bottom"] + 0.025)
        arm.tilt_R = None
        if long_turn.get(round(float(rot), 4)):
            # (fix 41: the long way round, in steps of a third each, here near where it was picked, before the carry)
            y0_ = arm.yaw()
            r_ = (yaw - y0_ + np.pi) % (2 * np.pi) - np.pi
            lg_ = r_ - 2 * np.pi * np.sign(r_) if abs(r_) > 1e-6 else 0.0
            cur_ = arm.pos()
            up_ = [cur_[0], cur_[1], max(cur_[2], cur_[2] + 0.0)]
            for k_ in (1, 2, 3):
                arm.goto(up_, yaw=y0_ + lg_ * k_ / 3.0, tol=0.02, max_n=20, rtol=0.12, vmax=0.45)
            self.log(f"  {hname}: set down turned {np.degrees(rot):.0f} deg, the wrist turned the long way round "
                     f"({np.degrees(lg_):.0f} deg; the short way would pass its stop)")
        if near_first and abs(rot) > 1e-6 and os.environ.get("K9D_PLACE_NEAR_TURN_FIRST", "1") != "0":
            # (fix 31: turn the wrist here, near where it was picked, not on the way out: turning while stretching far
            # out stalled the arm with its elbow at its stop, 5-14 cm short, and ran the episode out of steps, seen)
            cur_ = arm.pos()
            arm.goto([cur_[0], cur_[1], cur_[2]], yaw=yaw, tol=0.02, max_n=20, rtol=0.08, vmax=0.45)
        self.transit(goal_xy, z_hover, yaw, exclude=(target,), clearance=0.025 if mode == "in" else 0.035)
        tipR = self.held.get("tip_R") if self.held else None
        if tipR is not None and any(k_ in self.ent[hname].kind.lower() for k_ in ("bowl", "plate")):
            # (not a bowl: let go tipped, a low wide bowl settles on what it goes on - seen: 28 deg tipped, on the plate
            # - and the 15 steps of tipping back ran a 220-step task out of time, seen. A mug is not like that even
            # when it is as low and wide, its handle counted: one let go 20 deg tipped came to rest 5 cm off a plate)
            tipR = None
        if tipR is not None and arm.max_steps - arm.t < int(os.environ.get("K9D_TIP_BACK_STEPS", "60")):
            self.log(f"  {hname}: hangs tipped, but no time to tip the hand back ({arm.max_steps - arm.t} steps left)")
            tipR = None
        if tipR is not None and lay_u is None and os.environ.get("K9D_TIP_BACK", "1") != "0":
            # v2 (general): picked near the robot's base with the hand tipped, then levelled for the carry, the thing
            # hangs tipped as much in the fingers (the pinch turns it with the hand). Let go like that, it lands on an
            # edge and slides (seen: a mug 27 deg tipped came to rest 3 cm off the plate's middle, half on its rim, and
            # stayed off it after two nudges). Tip the hand back as it stood when the thing stood upright in it (turned
            # about the vertical with the hand's new heading), where the arm reaches that easily
            yg = float(np.arctan2(tipR[1, 0], tipR[0, 0]))
            dl = yaw - yg
            Rz_ = np.array([[np.cos(dl), -np.sin(dl), 0.0], [np.sin(dl), np.cos(dl), 0.0], [0.0, 0.0, 1.0]])
            Tb = Rz_ @ tipR @ rdown(yaw).T
            ang_ = float(np.degrees(np.arccos(np.clip((np.trace(Tb) - 1.0) / 2.0, -1.0, 1.0))))
            pr_ = np.array([goal_xy[0], goal_xy[1], z_release])
            ph_ = np.array([goal_xy[0], goal_xy[1], z_hover])
            if ang_ > 5.0 and self.reach_ok(pr_, Tb @ rdown(yaw), margin=0.03) and self.reach_ok(ph_, Tb @ rdown(yaw), margin=0.03):
                arm.tilt_R = Tb
                arm.goto(ph_, yaw=yaw, tol=0.008, max_n=15, rtol=0.04, vmax=0.3)
                self.log(f"  {hname}: hand tipped back {ang_:.0f} deg, as it stood when {hname} stood upright in it")
            elif ang_ > 5.0:
                self.log(f"  {hname}: hangs {ang_:.0f} deg tipped; tipping the hand back is past an easy reach here")
        if self.rgbd is not None and os.environ.get("K9D_GONE_CHECK", "1") != "0":
            # colour version: the hand camera cannot see what moves with it; the fingers' joint sensor tells instead:
            # closed further than when the thing was taken (a bowl's wall 3-5 mm) to an empty grip's 1-2 mm = it fell
            from skills import Slipped
            o0 = float(self.held.get("open0", 0.0))
            if arm.opening() < 0.0025 and (o0 == 0.0 or arm.opening() < 0.6 * o0):
                raise Slipped("it slipped out of the hand")
        elif os.environ.get("K9D_GONE_CHECK", "1") != "0" and arm.opening() < 0.0035:
            # v2 (general): a thin wall (a bowl's) held reads 3-5 mm, too close to an empty grip's 1-2 mm to watch on every
            # step. Before letting go: fingers near shut AND nothing of the held thing seen at the hand = it fell on the
            # way (seen: a bowl dropped while rising to carry height; the place went on with an empty hand)
            from skills import Slipped
            sc_ = self.look()
            Hm_ = self.held_points()
            if len(sc_.P) > 30 and len(Hm_):
                d_, _ = cKDTree(sc_.P).query(Hm_[:: max(1, len(Hm_) // 300)], k=1, distance_upper_bound=0.02)
                if float(np.isfinite(d_).mean()) < 0.1:
                    raise Slipped("it slipped out of the hand")
        lvl = None                             # v2: where the hand is when a hanging thing stands level on the floor
        off0, bottom0 = np.array(hi["off"], float), float(hi["bottom"])
        rim_bowl = ((self.held.get("grasp") or {}).get("kind") in ("rim", "rim-deep")
                    and not any(k in self.ent[hname].kind.lower() for k in ("plate",)))
        if (os.environ.get("K9D_LEVEL_ALWAYS", "1") != "0" and self.held.get("local0") is not None
                and os.environ.get("K9D_LEVEL_HANG", "1") == "1"
                and ((mode == "in" and getattr(self, "close_after", False)) or os.environ.get("K9D_LEVEL_ALWAYS", "1") == "2"
                     or (rim_bowl and rel is None and os.environ.get("K9D_LEVEL_RIM", "0") != "0"))):
            # (v2: also anything held by its rim: let go tipped, a 6 g bowl stays hooked on a finger and comes up with
            # the open hand (seen 4 times on one layout, contacts measured); pressed level on what it goes on, it rests
            # there and the fingers come out free)
            # v2 (general): the model taken after lifting already shows it hanging tipped in the fingers (a bowl held by
            # its rim settles ~15 deg), so it never looks lower than modelled and was let go tipped: it landed on a
            # drawer's back wall at 28 deg and the drawer could not shut (seen). Its shape as it stood says where the
            # hand is when it stands level: if it hangs > 1.2 cm lower now, it is pressed level on the floor first
            # (when the container is to be shut after: a tipped thing in an open one does no harm, and steps count).
            c_, s_ = np.cos(arm.yaw()), np.sin(arm.yaw())
            H0 = self.held["local0"] @ np.array([[c_, -s_, 0], [s_, c_, 0], [0, 0, 1.0]]).T + arm.pos()
            off_l = footprint_centre(H0, self.ent[hname].kind) - arm.pos()[:2]
            bot_l = float(H0[:, 2].min() - arm.pos()[2])
            if float(hi["bottom"]) < bot_l - 0.012:
                lvl = (xy - off_l, surf + drop - bot_l)
        if self.rehang(surf, static=T_static if os.environ.get("K9D_HANG_STATIC", "1") != "0" else None):  # aim again
            if (os.environ.get("K9D_LEVEL_HANG", "1") != "0" and mode == "in" and lvl is None
                    and (getattr(self, "close_after", False) or os.environ.get("K9D_LEVEL_HANG", "1") == "2")):
                # (only when it is to be shut after: let go tipped into an open drawer it still lands in it, and the
                # press costs ~35 steps a short task does not have - seen: out of steps while pressing a bowl level)
                lvl = (xy - off0, surf + drop - bottom0)
            hi = self.held_info()
            goal_xy = xy - hi["off"]
            z_release = max(z_release, surf + drop - hi["bottom"])
            z_hover = max(z_hover, z_release + 0.03)
            arm.goto([goal_xy[0], goal_xy[1], z_hover], yaw=yaw, tol=0.008, max_n=30, vmax=0.5)
        if lay_u is not None:
            yl = arm.best_yaw(float(np.arctan2(-lay_u[0], lay_u[1])))      # fingers close square to lay_u
            dyaw = (yl - yaw + np.pi) % (2 * np.pi) - np.pi
            if abs(dyaw) > np.radians(5):
                c_, s_ = np.cos(dyaw), np.sin(dyaw)
                offw = np.array([[c_, -s_], [s_, c_]]) @ (xy - goal_xy)        # the thing turns with the hand
                yaw = yaw + dyaw
                goal_xy = xy - offw
                self.log(f"  turning the hand {np.degrees(dyaw):.0f} deg: the fingers will hinge as {hname} is laid down")
                arm.goto([goal_xy[0], goal_xy[1], max(arm.pos()[2], z_hover)], yaw=yaw, tol=0.008, max_n=30, vmax=0.5)
        cur = arm.pos()
        if np.linalg.norm(cur[:2] - goal_xy) > 0.006:     # line up over the spot first: then the way down is quick
            arm.goto([goal_xy[0], goal_xy[1], max(cur[2], z_hover)], yaw=yaw, tol=0.005, max_n=12, vmax=0.5)
        # look at the held object itself before letting go: it may hang off where the grasp predicted
        d = self.held_offset(surf, target=target)
        if d is not None:
            goal_xy = goal_xy - d[:2]
            z_release = z_release - d[2]
            self.log(f"  held {hname} sits ({d[0]*100:.1f},{d[1]*100:.1f},{d[2]*100:.1f}) cm off its model: correcting")
            arm.goto([goal_xy[0], goal_xy[1], z_release + 0.03], yaw=yaw, tol=0.006, max_n=30, vmax=0.5)
        if rim_bowl and os.environ.get("K9D_RIM_SETDOWN", "1") != "0":
            # v2 (general): a light thing held by its rim (a 6 g bowl) let go 1-2 cm up falls tipped and catches on a
            # finger. Set it down onto what it goes on (down until it rests there), then let go
            z_release -= float(os.environ.get("K9D_RIM_SETDOWN_DZ", "0.016"))
        if os.environ.get("K9D_FAR_TILT", "1") != "0" and arm.tilt_R is None and not arm.tilt and lay_u is None:
            # (asked again right above the spot, where the arm's joints are as they will be for the way down)
            self._far_tilt(np.array([goal_xy[0], goal_xy[1], z_release]), yaw, target)
            if arm.tilt_R is not None and os.environ.get("K9D_FAR_TILT_COMP", "0") != "0":
                # (option, general: the hand tipped for a far set-down turns the held thing with it, about the
                # fingertips: its lowest part, which goes onto the target, swings outward (seen: bowls and pots landing
                # 2.7-4.1 cm farther out than aimed at the edge of reach, against -1 to -2 cm elsewhere). Aim the hand
                # so that the tipped thing's lowest part comes down over the spot. Fix 30, 3 Dec: NOT KEPT, off: gained 1,
                # lost 1 in its paired test; the swing it counts (0.4-1.0 cm) is far smaller than the miss)
                try:
                    Hh_ = self.held_points()
                    gp_ = arm.pos()
                    low_ = Hh_[Hh_[:, 2] < Hh_[:, 2].min() + 0.012]
                    b_ = np.array([low_[:, 0].mean(), low_[:, 1].mean(), low_[:, 2].mean()])
                    v_ = b_ - gp_
                    dl_ = arm.tilt_R @ v_ - v_
                    if float(np.linalg.norm(dl_[:2])) < 0.06:
                        goal_xy = goal_xy - dl_[:2]
                        z_release = z_release - max(0.0, float(dl_[2]))
                        self.log(f"  {hname}: tipped with the hand it swings {100 * float(np.linalg.norm(dl_[:2])):.1f} cm; aiming that much back")
                except Exception as ex_:
                    self.log(f"    (tip compensation skipped: {ex_})")
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.004, max_n=45, vmax=0.5, settle=2, xy_first=True)
        if lvl is not None and lvl[1] < z_release - 0.015:
            # v2: it hangs tilted in the fingers, and its low edge now touches the floor. Let go here and it drops onto
            # that edge and stays tilted (in a drawer it then wedges). Keep going down, over to where the level thing's
            # middle should be: the floor turns it level in the fingers, then let go.
            lxy = lvl[0] - (d[:2] if d is not None else 0.0)
            self.log(f"  {hname} hangs tilted: pressing on down to z {lvl[1]:.3f} so the floor sets it level")
            for k in (1, 2, 3):
                f = k / 3.0
                q = goal_xy + (lxy - goal_xy) * f
                arm.goto([q[0], q[1], z_release + (lvl[1] - z_release) * f], yaw=yaw, tol=0.005, max_n=12, vmax=0.25)
        if lay_u is not None:
            hi_l = self.held_info()
            gp = arm.pos()
            base = gp[:2] + hi_l["off"]
            Hh2 = self.held_points()
            low = Hh2[Hh2[:, 2] < Hh2[:, 2].min() + 0.02]
            rb = float(np.percentile(np.linalg.norm(low[:, :2] - low[:, :2].mean(0), axis=1), 90)) if len(low) > 5 else 0.03
            piv = np.array([*(base + lay_u * rb), surf])
            v = gp - piv
            a, b = float(v[:2] @ lay_u), float(v[2])
            w = v[:2] - a * lay_u
            tot = np.radians(float(os.environ.get("K9D_LAYDOWN_DEG", "70")))
            # first set the base firmly on the floor
            arm.goto([gp[0], gp[1], gp[2] - drop - 0.004], yaw=yaw, tol=0.004, max_n=10, vmax=0.3)
            gp = arm.pos()
            v = gp - piv
            a, b = float(v[:2] @ lay_u), float(v[2])
            w = v[:2] - a * lay_u
            # turn the hand with it (about the fingers' closing axis): it turns as one piece about its base edge
            R0 = rdown(yaw)
            sg = 1.0 if R0[:2, 1] @ lay_u > 0 else -1.0
            self.log(f"  laying {hname} down: the hand turns with it, {np.degrees(tot):.0f} deg about its base edge")
            self._laying = hname           # (a slip from here on: it falls the rest of the way, see _place_watched)
            for k in range(1, 9):
                f = tot * k / 8
                a2, b2 = a * np.cos(f) + b * np.sin(f), -a * np.sin(f) + b * np.cos(f)
                q = np.array([*(piv[:2] + w + a2 * lay_u), piv[2] + b2])
                cf, sf = np.cos(sg * f), np.sin(sg * f)
                R = R0 @ np.array([[1.0, 0, 0], [0, cf, -sf], [0, sf, cf]])
                arm.goto(q, R=R, tol=0.008, max_n=14, vmax=0.4, rtol=0.08)
            self._laying = None
        Hrel = self.held_points()
        if mode == "in" and "drawer" in kind_t:
            self._in_drawer = getattr(self, "_in_drawer", {})
            self._in_drawer[target] = hname
        if not hasattr(self, "_slot_prev"):
            self._slot_prev = {}
        self._slot_prev[target] = hname
        self._placed_at = dict(name=hname, xy=np.array(xy, float) if d is None else np.array(xy, float), surf=float(surf),
                               height=float(np.ptp(Hrel[:, 2])), laid=lay_u is not None)
        rim_held = (self.held.get("grasp") or {}).get("kind") in ("rim", "rim-deep") and "plate" not in self.ent[hname].kind.lower()
        P_left = self.held_points() - np.array([0, 0, max(0.0, z_release + hi["bottom"] - surf)])   # where it is left
        off_rel = np.asarray(hi["off"], float)
        if arm.tilt and rim_held:
            # (a hand tipped along a bowl's wall: level again before it opens - opened while tipped, the outer finger
            # swings down onto what the bowl stands on)
            arm.tilt = 0.0
            cur = arm.pos()
            arm.goto(cur, yaw=yaw, tol=0.003, max_n=4, rtol=0.04, vmax=0.3)
        arm.set_grip(False, 7)
        if rim_held and os.environ.get("K9D_RIM_LEAVE", "1") != "0" and np.linalg.norm(off_rel) > 0.01:
            # v2 (general): a light bowl held by its rim stayed on the open hand: its outward-leaning lip lay on the outer
            # finger's pad (contacts measured: wall on the outer finger's pad and body) and came up with the hand, even
            # set down and with the fingers open. With the fingers open (the inner one 3.7 cm in from the wall), move
            # the hand 1.5 cm away from its middle so the outer pad leaves the lip, then up
            u_ = off_rel / np.linalg.norm(off_rel)
            cur = arm.pos()
            arm.goto([cur[0] - u_[0] * 0.015, cur[1] - u_[1] * 0.015, cur[2]], yaw=yaw, tol=0.005, max_n=8, vmax=0.4)
        e = self.ent[hname]
        e.P = P_left
        if self.rgbd is not None and len(P_left):
            col = getattr(e, "C", None)
            cm_ = np.asarray(col, float).reshape(-1, 3).mean(0) if col is not None and len(col) else np.array([0.5, 0.5, 0.5])
            self.rgbd.P = np.vstack([self.rgbd.P, P_left])
            self.rgbd.C = np.vstack([self.rgbd.C, np.tile(cm_, (len(P_left), 1))])
        self.held = None
        arm.tilt = 0.0
        cur = arm.pos()
        up = np.array([cur[0], cur[1], cur[2] + 0.07])
        if self.reach(up[:2], up[2]) > float(os.environ.get("K9D_STRETCH", "9")):
            # version 2: far out, straight up would stretch the arm to its elbow stop (it then strains there and cannot
            # come back): go up while coming in toward the base
            r = up[:2] - self.base_xy
            up[:2] -= r / (np.linalg.norm(r) + 1e-9) * min(0.10, self.reach(up[:2], up[2]) - 0.64)
        elif os.environ.get("K9D_RETREAT_IK", "1") != "0":
            # v2 (general): after letting go far out, straight up straightens the elbow against its stop (the wrist
            # rises above the shoulder at full reach), and from there the hand cannot be steered back in (seen: a pot
            # set on a far burner, elbow at -0.15 rad; the 7 cm rise took it to its stop and the next 300 steps were
            # lost). The arm's own kinematics say how far in toward the base the rise must end for the elbow to stay
            # bent; a low first step up frees the fingers, then up and in at once.
            Rd = rdown(yaw) if arm.tilt_R is None else arm.tilt_R @ rdown(yaw)
            q4m = float(os.environ.get("K9D_RETREAT_Q4", "-1.0"))

            def bent(p_):
                # (the arm's own geometry: is the wrist then near enough the shoulder for the elbow to be bent q4m?)
                try:
                    return arm.wrist_room(p_, Rd, q4=q4m) >= 0
                except Exception:
                    return True
            if not bent(up):
                r = up[:2] - self.base_xy
                rn = float(np.linalg.norm(r)) + 1e-9
                for d_in in np.arange(0.02, 0.181, 0.02):
                    q_ = np.array([up[0] - r[0] / rn * d_in, up[1] - r[1] / rn * d_in, up[2]])
                    if bent(q_):
                        break
                self.log(f"  letting go far out ({self.reach(cur[:2], cur[2]):.2f} m): rising while coming {100 * d_in:.0f} cm in toward "
                         f"the base (straight up would straighten the arm against its elbow stop)")
                arm.goto([cur[0], cur[1], cur[2] + 0.02], yaw=yaw, tol=0.01, max_n=5)
                up = q_
        arm.goto(up, yaw=yaw, tol=0.012, max_n=25)
        arm.tilt_R = None
        self.refresh(moved=(hname,))
        if (mode == "on" and rel is None and single and os.environ.get("K9D_CENTRE", "1") != "0"
                and arm.max_steps - arm.t > 60):
            self.centre_on(hname, target, ctr, surf)
        return hname

    def _far_tilt(self, tg, yaw, target):
        """v2 (general): at the edge of its reach the arm can only set a thing down with its elbow straight against the
        stop if the hand points exactly down (the wrist then stands farthest out), and from there it cannot be steered
        back (seen: a pot set on a far burner: elbow at -0.15 rad, the next 300 steps lost). With the hand tipped a
        little, fingers out and wrist in toward the base, the same spot is an easy reach: tip it by the least of 8, 14,
        20 or 26 deg that leaves the elbow bent 0.5 rad (the arm's own geometry: how far the wrist then is from the
        shoulder), for the set-down and until the hand is back in (Arm.tilt_R; place() clears it after the retreat).
        Asked right above the spot, the hand turned as it will be."""
        arm = self.arm
        try:
            Rd = rdown(yaw)
            room = arm.wrist_room(tg, Rd, q4=float(os.environ.get("K9D_FAR_TILT_Q4", "-1.0")))
            if os.environ.get("K9D_DEBUG_FAR"):
                q_ = arm.qnow()
                print(f"   FAR? tg {np.round(tg, 3).tolist()} hand {np.round(arm.pos(), 3).tolist()} q {np.round(q_, 2).tolist()} room(-0.4) {room:.3f} "
                      f"room now {arm.wrist_room(arm.pos(), arm.rot(), q4=float(q_[3])):.3f} reach {self.reach(tg[:2], tg[2]):.3f}", flush=True)
            if room < 0:
                rr_ = np.asarray(tg[:2], float) - self.base_xy
                rr_ = rr_ / (np.linalg.norm(rr_) + 1e-9)
                ax_ = np.array([-rr_[1], rr_[0], 0.0])
                from scipy.spatial.transform import Rotation as Rot_
                for th_ in (8.0, 14.0, 20.0, 26.0):
                    Rt_ = Rot_.from_rotvec(-np.radians(th_) * ax_).as_matrix()
                    if arm.wrist_room(tg, Rt_ @ Rd, q4=-1.1) >= 0:
                        break
                arm.tilt_R = Rt_
                self.log(f"  {target} is at the edge of the arm's reach (hand straight down there: the wrist {-100 * room:.1f} cm farther "
                         f"from the shoulder than a bent elbow allows): hand tipped {th_:.0f} deg, wrist toward the base, for the set-down")
        except Exception as ex:
            self.log(f"    (own kinematics check failed: {ex})")

    def centre_on(self, name, target, ctr, surf):
        """version 2: LIBERO counts a thing as on a plate (or other movable target) only when the two middles are
        within 3 cm. Look at where it came to rest; if it is more than K9D_CENTRE_TOL off the target's middle, nudge
        it there with the closed fingers (from the far side, low, along the needed shift), and look again."""
        arm = self.arm
        tol = float(os.environ.get("K9D_CENTRE_TOL", "0.016"))
        if any(w in self.ent[target].kind.lower() for w in ("burner", "stove")):
            # v2 (general): a fixed cooking area counts anything standing well inside it; the 3 cm middle-to-middle rule
            # is for one movable thing on another (a plate). Nudging a pot 2.3 cm nearer a far burner's middle stretched
            # the arm straight and cost 250 steps (seen)
            tol = float(os.environ.get("K9D_CENTRE_TOL_FIXED", "0.04"))
        for k in range(int(os.environ.get("K9D_CENTRE_ITERS", "3"))):
            if k >= 2 and arm.max_steps - arm.t < 90:
                break                           # (v2: a third nudge only with time to spare - seen 1.9 cm left after two)
            self.relocate(name)
            P = self.ent[name].P
            if len(P) < 20:
                return
            kind = self.ent[name].kind.lower()
            c = ring_center(P)[0] if any(w in kind for w in ROUND) else footprint_centre(P, kind)
            zl, zh = float(P[:, 2].min()), float(P[:, 2].max())
            if zh - zl > 0.08 and os.environ.get("K9D_CENTRE_MID", "1") != "0":
                # v2 (general): a tall thing (a big mug, 13.6 cm) that rests a little tipped has its rim 2-3 cm off its
                # base; what counts (its body's middle) is at half height: take the middle of what is seen there
                band = P[(P[:, 2] > zl + 0.35 * (zh - zl)) & (P[:, 2] < zl + 0.65 * (zh - zl))]
                if len(band) > 30:
                    cr_ = None
                    if any(w in kind for w in ROUND) and os.environ.get("K9D_CENTRE_MID_ROUND", "1") != "0":
                        # v2 (general; on since 3 Dec: 110 paired, 2 gained, 1 lost): a mug's middle at half height is its round wall's middle; the tightest
                        # rectangle round that band takes its handle in and lands 1-1.5 cm toward it (what counts as
                        # "on" is the body's middle: seen, a mug 3.1 cm off a plate's middle read as 1.3 cm, no nudge)
                        cr_ = circle_ransac(band[:, :2])
                    c = cr_ if cr_ is not None else footprint_centre(band, kind)
            d = np.asarray(ctr) - c
            off = float(np.linalg.norm(d))
            self.log(f"  centre {name} on {target}: rests at ({c[0]:.3f},{c[1]:.3f}), target middle ({ctr[0]:.3f},{ctr[1]:.3f}): "
                     f"{off * 100:.1f} cm off")
            if off < tol or off > 0.06:
                return
            if k > 0 and off > getattr(self, "_centre_prev", 9.0) + 0.003:
                self.log(f"  centre {name}: the last nudge made it worse: leaving it")
                return
            self._centre_prev = off
            u = d / off
            r = float(np.percentile(np.linalg.norm(P[:, :2] - c, axis=1), 95))
            zp = surf + float(os.environ.get("K9D_CENTRE_Z", "0.022"))
            yaw = arm.best_yaw(float(np.arctan2(u[1], u[0])))
            start = c - u * (r + 0.03)
            if os.environ.get("K9D_CENTRE_REACH", "1") != "0":
                # v2 (general, the arm's own kinematics): a nudge from where the arm cannot reach with its elbow bent
                # stalls there and can push the thing the wrong way (seen: a bowl 2.9 cm off a plate at the arm's reach,
                # nudged from 0.81 m: the arm stood straight, the bowl ended 4.4 cm off and the task ran out of steps)
                zp_ = surf + float(os.environ.get("K9D_CENTRE_Z", "0.022"))
                ends_ = (np.array([start[0], start[1], zp_]), np.array([*(start + u * (0.03 + off)), zp_]))
                if not all(self.reach_ok(q_, rdown(yaw), margin=0.03) for q_ in ends_):
                    self.log(f"  centre {name}: the nudge would be past the arm's easy reach: leaving it")
                    return
                # v2 (general): ... and so must the way down to it, from above the thing's top. A thing within 2.6 cm of
                # the middle is very likely counted already (the rule is 3 cm): not worth a nudge whose way in stands
                # the arm straight (seen: a mug 2.3 cm off, the nudge's way in jammed the arm twice, 280 steps, and the
                # task's second half ran out of time; the mug was counted on the plate all along)
                hi_ = np.array([start[0], start[1], float(P[:, 2].max()) + 0.05])
                if off < float(os.environ.get("K9D_CENTRE_OK_FAR", "0.026")) and (
                        not self.reach_ok(hi_, rdown(yaw), margin=0.03)
                        or self.reach(hi_[:2], hi_[2]) > float(os.environ.get("K9D_CENTRE_FAR_R", "0.66"))):
                    self.log(f"  centre {name}: {off * 100:.1f} cm off is close enough, and the way in to the nudge is past "
                             f"the arm's easy reach: leaving it")
                    return
            if os.environ.get("K9D_CENTRE_CLEAR", "1") != "0" and off < float(os.environ.get("K9D_CENTRE_CLEAR_OFF", "0.028")):
                # v2 (general): the hand comes down behind it and pushes along: not onto a neighbour (seen: two nudges of a
                # mug 1.6-1.8 cm off its plate knocked the next mug to be picked 11 cm along; it was then missed twice and
                # the task failed, while the first mug had been counted on its plate all along). Within 2.8 cm of the
                # middle (the rule is 3 cm) it is left as it is when a neighbour stands where the hand would go
                from skills import gripper_hits as _gh
                So_ = self.others(exclude=(name, target))
                end_ = start + u * (0.03 + off)
                nh_ = max(_gh(So_, np.array([start[0], start[1], zp]), yaw, opening=0.0),
                          _gh(So_, np.array([end_[0], end_[1], zp]), yaw, opening=0.0)) if len(So_) else 0
                if nh_ > int(os.environ.get("K9D_CENTRE_CLEAR_N", "25")):
                    self.log(f"  centre {name}: {off * 100:.1f} cm off, and the hand would come down on something next to it "
                             f"({nh_} points): leaving it")
                    return
            arm.set_grip(True, 3)
            top = float(P[:, 2].max())
            cur = arm.pos()
            arm.goto([cur[0], cur[1], max(cur[2], top + 0.05)], yaw=yaw, tol=0.02, max_n=12, rtol=0.3)
            arm.goto([start[0], start[1], top + 0.05], yaw=yaw, tol=0.01, max_n=25, rtol=0.1)
            arm.goto([start[0], start[1], zp], yaw=yaw, tol=0.006, max_n=20, vmax=0.5, rtol=0.1)
            end = start + u * (0.03 + off)
            arm.goto([end[0], end[1], zp], yaw=yaw, tol=0.004, max_n=20, vmax=0.3, rtol=0.1)
            cur = arm.pos()
            arm.goto([cur[0] - u[0] * 0.015, cur[1] - u[1] * 0.015, top + 0.06], yaw=yaw, tol=0.015, max_n=15)
            arm.set_grip(False, 3)
            self.refresh(moved=(name,))
