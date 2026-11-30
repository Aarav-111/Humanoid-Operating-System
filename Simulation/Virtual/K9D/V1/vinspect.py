"""Active look for the practice setup: the arm moves its wrist camera close to each object (from the robot's side,
40 degrees down) and the views are cut into a contact sheet with the same segment numbers, so the planner can read
labels and shapes that are only a few pixels wide in the 256x256 overview."""
import numpy as np, cv2
from scipy.spatial import cKDTree
from skills import Arm, OutOfTime, Done
import perceive as pc
import vscene


def cam_rel(sim, arm):
    cid = sim.model._model.camera("robot0_eye_in_hand").id
    Rs, ps = arm.rot(), arm.pos()
    Rc, pcam = sim.data.cam_xmat[cid].reshape(3, 3), sim.data.cam_xpos[cid]
    return Rs.T @ Rc, Rs.T @ (pcam - ps)


def look_pose(target, R_rel, p_rel, d=0.24, el=40.0, az=0.0, drop=11.0):
    a, e = np.radians(az), np.radians(el)
    f = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), -np.sin(e)])      # viewing direction
    cpos = target - d * f
    e2 = np.radians(el + drop)            # aim a little below the object: it sits in the upper part of the image,
    f = np.array([np.cos(e2) * np.cos(a), np.cos(e2) * np.sin(a), -np.sin(e2)])   # clear of the fingers
    zc = -f
    xc = np.cross(f, [0, 0, 1.0]); xc /= np.linalg.norm(xc)
    yc = np.cross(zc, xc)
    Rc = np.stack([xc, yc, zc], 1)
    Rs = Rc @ R_rel.T
    return cpos - Rs @ p_rel, Rs


def objects(sc, eps=0.012):
    """Geometric groups of segments that look like movable things (not too big)."""
    tree = cKDTree(sc.P)
    pairs = tree.query_pairs(eps, output_type="ndarray")
    comp = vscene._components(len(sc.P), pairs)
    out = []
    for c in np.unique(comp):
        m = comp == c
        Q = sc.P[m]
        if m.sum() < 25:
            continue
        ext = np.ptp(Q, axis=0)
        segs = sorted(set(sc.lab[m][sc.lab[m] > 0].tolist()))
        if not segs:
            continue
        if ext[0] < 0.3 and ext[1] < 0.3 and ext[2] < 0.35:
            out.append((segs, Q))
        else:                     # a big group (fixture with things on it): look at its pieces that stick up
            for k in segs:
                Qk = sc.points(k)
                e = np.ptp(Qk, axis=0)
                if 0.02 < e[2] and e[0] < 0.2 and e[1] < 0.2 and len(Qk) > 25:
                    out.append(([k], Qk))
    return out


def tile_for(sc, view, segs_focus, Q, size=256):
    """Close-up view with segment outlines/numbers (by projecting the overview's points), cropped to the object."""
    H, W = view["H"], view["W"]
    lab_img = np.zeros((H, W), np.int32)
    uv, z = pc.project(view, sc.P)
    ok = (z > 0.02) & (uv[:, 0] >= 0) & (uv[:, 0] < W - 0.5) & (uv[:, 1] >= 0) & (uv[:, 1] < H - 0.5) & (sc.lab > 0)
    ui, vi = np.round(uv[ok]).astype(int).T
    vis = np.abs(view["depth"][vi, ui] - z[ok]) < 0.015
    for du in (-1, 0, 1):
        for dv in (-1, 0, 1):
            lab_img[np.clip(vi[vis] + dv, 0, H - 1), np.clip(ui[vis] + du, 0, W - 1)] = sc.lab[ok][vis]
    fake = dict(sc.__dict__)
    v2 = dict(view); v2["stride"] = 1
    img = view["rgb"].copy()
    out = img.copy()
    rng = np.random.RandomState(7)
    pal = (rng.rand(512, 3) * 200 + 55).astype(np.uint8)
    labels = []
    for k in np.unique(lab_img[lab_img > 0]):
        m = (lab_img == k).astype(np.uint8)
        if m.sum() < 6:
            continue
        col = tuple(int(c) for c in pal[k])
        dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
        y, x = np.unravel_index(np.argmax(dt), dt.shape)
        labels.append((k, x, y))
    # crop around the object
    uvq, zq = pc.project(view, Q)
    okq = zq > 0.02
    if okq.sum() < 3:
        return None
    lo, hi = uvq[okq].min(0), uvq[okq].max(0)
    c = (lo + hi) / 2
    half = max(hi - lo) / 2 + 18
    x0, y0 = int(max(0, c[0] - half)), int(max(0, c[1] - half))
    x1, y1 = int(min(W, c[0] + half)), int(min(H, c[1] + half))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    crop = cv2.resize(out[y0:y1, x0:x1], (size, size), interpolation=cv2.INTER_CUBIC)
    sx, sy = size / (x1 - x0), size / (y1 - y0)
    for k, x, y in labels:
        if x0 <= x < x1 and y0 <= y < y1:
            X, Y = int((x - x0) * sx), int((y - y0) * sy)
            t = str(k)
            (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(crop, (X - 2, Y - th - 2), (X + tw + 1, Y + 2), (0, 0, 0), -1)
            cv2.putText(crop, t, (X, Y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return crop


def inspect(env, sc, obs, log=print, max_objects=9):
    sim = env.env.sim
    arm = Arm(env, 10 ** 6)
    arm.obs = obs
    R_rel, p_rel = cam_rel(sim, arm)
    tiles = []
    objs = sorted(objects(sc), key=lambda o: o[1][:, 1].mean())[:max_objects]
    tz = sc.table_z
    for segs, Q in objs:
        lo, hi = Q.min(0), Q.max(0)
        target = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2])
        size = max(np.ptp(Q[:, 0]), np.ptp(Q[:, 1]), np.ptp(Q[:, 2]))
        d = 0.15 + 0.3 * size
        pair = []
        for az in (0.0, -90.0 if target[1] < 0 else 90.0):
            p, R = look_pose(target, R_rel, p_rel, d=d, el=30.0, az=az, drop=17.0)
            try:
                cur = arm.pos()
                up = max(cur[2], tz + 0.32, p[2])
                if np.linalg.norm(cur[:2] - p[:2]) > 0.05:
                    arm.goto([cur[0], cur[1], up], R=arm.rot(), tol=0.02, max_n=30, rtol=0.25)
                    arm.goto([p[0], p[1], up], R=R, tol=0.02, max_n=60, rtol=0.12)
                arm.goto(p, R=R, tol=0.008, max_n=60, rtol=0.04)
                arm.hold(1)
            except (OutOfTime, Done):
                return None if not tiles else _sheet(tiles)
            view = pc.from_obs(sim, pc.render_obs(env, ("robot0_eye_in_hand",)), "robot0_eye_in_hand")
            t = tile_for(sc, view, segs, Q, size=256)
            if t is not None:
                pair.append(t)
        if pair:
            tiles.append((segs, pair))
    return _sheet(tiles) if tiles else None


def _sheet(tiles):
    rows = int(np.ceil(len(tiles) / 2))
    T = 256
    sheet = np.full((rows * T, 4 * T, 3), 255, np.uint8)
    for j, (segs, pair) in enumerate(tiles):
        r, c = divmod(j, 2)
        for q, t in enumerate(pair[:2]):
            x = (2 * c + q) * T
            sheet[r * T:(r + 1) * T, x:x + T] = t
        cv2.rectangle(sheet, (2 * c * T, r * T), ((2 * c + 2) * T - 1, (r + 1) * T - 1), (255, 255, 255), 3)
    return sheet
