"""K9D-v2-RGB: numbered segments (marks) of the first frame from COLOUR ALONE, for the planner.

Each picture (fixed camera, hand camera) is cut into regions of similar colour (graph segmentation over the pixel
grid). The robot's own arm and hand are left out using the robot's own model and joint angles (projected into the
picture). Very large regions (table, floor, walls) and tiny ones get no mark. Marks 1-199 are in the fixed camera's
picture, 201-399 in the hand camera's. No depth is used.
"""
import numpy as np
import cv2
import vscene
import perceive as pc

FIRST = {"agentview": 1, "robot0_eye_in_hand": 201}


def _grid_edges(L):
    H, W, _ = L.shape
    idx = np.arange(H * W).reshape(H, W)
    ea, eb, w = [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        ys = slice(0, H - dy)
        if dx >= 0:
            a = idx[ys, 0:W - dx]
            b = idx[dy:H, dx:W]
            da = L[ys, 0:W - dx] - L[dy:H, dx:W]
        else:
            a = idx[ys, -dx:W]
            b = idx[dy:H, 0:W + dx]
            da = L[ys, -dx:W] - L[dy:H, 0:W + dx]
        ea.append(a.ravel()); eb.append(b.ravel()); w.append(np.sqrt((da ** 2).sum(-1)).ravel())
    ea, eb, w = np.concatenate(ea), np.concatenate(eb), np.concatenate(w)
    o = np.argsort(w, kind="stable")
    return ea[o], eb[o], w[o].astype(np.float64)


def _merge_small(lab, ea, eb, min_size):
    """Felzenszwalb post-pass: regions smaller than min_size join the neighbour across their weakest edge."""
    par = np.arange(lab.max() + 1)

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    size = np.bincount(lab, minlength=len(par)).astype(np.int64)
    for a, b in zip(lab[ea], lab[eb]):
        ra, rb = find(a), find(b)
        if ra != rb and (size[ra] < min_size or size[rb] < min_size):
            par[rb] = ra
            size[ra] += size[rb]
    return np.array([find(x) for x in range(len(par))])[lab]


def robot_pixels(sim, view, radius=2):
    """Pixels where the robot's own body is, from its model and joint angles (no camera depth). Only the arm and the
    hand: its mount (pedestal, feet, controller box) stands below the table top behind the arm's base, hidden by the
    table; drawn without that occlusion it covered the whole middle of the table in the fixed camera's picture (seen:
    every thing in front of the robot lost its marks and its stereo depth)."""
    Rb = pc.robot_cloud(sim, arm_only=True)
    m = np.zeros((view["H"], view["W"]), np.uint8)
    if not len(Rb):
        return m.astype(bool)
    Ti = np.linalg.inv(view["T"])
    Pc = (Ti[:3, :3] @ Rb.T).T + Ti[:3, 3]
    ok = Pc[:, 2] > 0.01
    Pc = Pc[ok]
    u = view["K"][0, 0] * Pc[:, 0] / Pc[:, 2] + view["K"][0, 2]
    v = view["K"][1, 1] * Pc[:, 1] / Pc[:, 2] + view["K"][1, 2]
    inb = (u >= 0) & (u < view["W"]) & (v >= 0) & (v < view["H"])
    m[v[inb].astype(int), u[inb].astype(int)] = 1
    m = cv2.dilate(m, np.ones((2 * radius + 1, 2 * radius + 1), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    return m.astype(bool)


def segment(rgb, k=600.0, min_size=30, blur=0.8):
    img = cv2.GaussianBlur(rgb, (0, 0), blur) if blur else rgb
    L = cv2.cvtColor(img.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    H, W, _ = L.shape
    ea, eb, w = _grid_edges(L)
    lab = vscene._felz(H * W, ea, eb, w, float(k))
    _, lab = np.unique(lab, return_inverse=True)
    lab = _merge_small(lab, ea, eb, min_size)
    _, lab = np.unique(lab, return_inverse=True)
    return lab.reshape(H, W)


def segment_smooth(rgb, k=500.0, sp=8, sr=18, min_size=40):
    """Colour regions after edge-keeping smoothing (mean shift: flattens wood grain and printed texture, keeps the
    outlines of things)."""
    f = cv2.pyrMeanShiftFiltering(np.ascontiguousarray(rgb), sp, sr)
    return segment(f, k=k, min_size=min_size, blur=0)


def table_mask(rgb, rob=None, thr=3.0):
    """Pixels of the table's own colour: the commonest colour of the lower part of the picture (the cameras look down
    at the table), with its spread; a pixel more than thr spreads away from it is not table. Things whose colour is
    near the table's (a steel bowl on light wood) still stand out by this, where plain region growing merges them."""
    f = cv2.pyrMeanShiftFiltering(np.ascontiguousarray(rgb), 6, 10)
    L = cv2.cvtColor(f.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    H, W = L.shape[:2]
    sel = np.zeros((H, W), bool)
    sel[int(0.4 * H):, :] = True
    if rob is not None:
        sel &= ~rob
    X = L[sel]
    if len(X) < 100:
        return np.zeros((H, W), bool)
    scale = np.array([4.0, 3.0, 3.0])
    q = np.round(X / scale).astype(int)
    keys, cnt = np.unique(q, axis=0, return_counts=True)
    mode = keys[cnt.argmax()] * scale
    near = np.linalg.norm((X - mode) / scale, axis=1) < 3
    mu, cov = X[near].mean(0), np.cov(X[near].T) + np.diag([4.0, 0.5, 0.5])
    D = L.reshape(-1, 3) - mu
    m = np.sqrt(np.einsum("ij,jk,ik->i", D, np.linalg.inv(cov), D)).reshape(H, W)
    tab = (m < thr).astype(np.uint8)
    return cv2.morphologyEx(tab, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)).astype(bool)


def segment_off_table(rgb, tab, k=400.0, sp=8, sr=18, min_size=40):
    """Colour regions of what is NOT table: the table/not-table border is never crossed, so things standing apart
    on the table, or touching each other, are cut by colour among themselves only (a steel bowl next to a black bottle
    next to a wooden cabinet: three regions, where region growing over the whole picture made one or merged them
    with the table)."""
    f = cv2.pyrMeanShiftFiltering(np.ascontiguousarray(rgb), sp, sr)
    L = cv2.cvtColor(f.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    H, W, _ = L.shape
    ea, eb, w = _grid_edges(L)
    t = tab.ravel()
    w = np.where(t[ea] != t[eb], 1e9, np.where(t[ea] & t[eb], 0.0, w))
    o = np.argsort(w, kind="stable")
    ea, eb, w = ea[o], eb[o], w[o]
    lab = vscene._felz(H * W, ea, eb, w, float(k))
    _, lab = np.unique(lab, return_inverse=True)
    lab = _merge_small(lab, ea[w < 1e8], eb[w < 1e8], min_size)
    _, lab = np.unique(lab, return_inverse=True)
    return lab.reshape(H, W)


def marks(sim, view, max_frac=0.2, min_px=40):
    """Mark image (0 = no mark) and per-mark stats for one camera view (rgb top-row-first, K, T)."""
    rob = robot_pixels(sim, view)
    tab = table_mask(view["rgb"], rob)
    lab = segment_off_table(view["rgb"], tab | rob)
    H, W = lab.shape
    out = np.zeros((H, W), np.int32)
    stats = {}
    base = FIRST.get(view.get("cam"), 1)
    regions = []
    for r in np.unique(lab):
        mr = ((lab == r) & ~rob & ~tab).astype(np.uint8)
        mr = cv2.morphologyEx(mr, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, cc = cv2.connectedComponents(mr)
        for c in range(1, n):
            m = cc == c
            a = int(m.sum())
            if a < min_px or a > max_frac * H * W:
                continue
            ys, xs = np.nonzero(m)
            w, h = np.ptp(xs) + 1, np.ptp(ys) + 1
            if min(w, h) < 6 or a / float(w * h) < 0.2:          # thin streaks (grain lines, edges) are not things
                continue
            regions.append((a, r, m))
    regions.sort(key=lambda x: -x[0])
    for i, (a, r, m) in enumerate(regions[:199 if base == 1 else 199]):
        k = base + i
        out[m] = k
        ys, xs = np.nonzero(m)
        col = view["rgb"][m].mean(0) / 255.0
        stats[k] = dict(area=a, cx=float(xs.mean()) / W, cy=float(ys.mean()) / H, w=int(np.ptp(xs) + 1), h=int(np.ptp(ys) + 1),
                        cname=vscene.color_name(col), image=1 if base == 1 else 2)
    return out, stats


def som(view, mk, scale=3):
    """The picture with each mark outlined and numbered (same style as the RGB-D version)."""
    H, W = mk.shape
    img = cv2.resize(view["rgb"], (W * scale, H * scale), interpolation=cv2.INTER_CUBIC)
    up = cv2.resize(mk.astype(np.float32), (W * scale, H * scale), interpolation=cv2.INTER_NEAREST).astype(np.int32)
    out = img.copy()
    rng = np.random.RandomState(7)
    pal = (rng.rand(512, 3) * 200 + 55).astype(np.uint8)
    labels = []
    for k in sorted(set(np.unique(up)) - {0}):
        m = (up == k).astype(np.uint8)
        col = tuple(int(c) for c in pal[k % 512])
        out[m > 0] = (0.78 * out[m > 0] + 0.22 * np.array(col)).astype(np.uint8)
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cs, -1, col, 1)
        dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
        y, x = np.unravel_index(np.argmax(dt), dt.shape)
        labels.append((k, x, y))
    for k, x, y in labels:
        t = str(k)
        (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        x0 = int(np.clip(x - tw / 2, 0, W * scale - tw - 2))
        y0 = int(np.clip(y + th / 2, th + 2, H * scale - 2))
        cv2.rectangle(out, (x0 - 2, y0 - th - 2), (x0 + tw + 1, y0 + 2), (0, 0, 0), -1)
        cv2.putText(out, t, (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return out


def table_text(stats):
    lines = []
    for k in sorted(stats):
        s = stats[k]
        lines.append(f"{k}: image {s['image']}, {s['cname']}, centre {100 * s['cx']:.0f}%,{100 * s['cy']:.0f}%, "
                     f"{s['area']} px, box {s['w']}x{s['h']} px")
    return "\n".join(lines)
