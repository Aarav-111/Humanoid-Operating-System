"""K9D-v2-RGB: depth from colour pictures only (no depth camera).

The hand camera moves with the arm. Pictures it takes from different arm poses see the table from slightly different
places; how far a point shifts between them gives its distance (stereo, as with two eyes). The camera's pose for each
picture comes from the arm's own joint sensors (forward kinematics) and the camera's mount: its calibration. Nothing
comes from the simulator's knowledge of the scene, and no depth sensor is used.

Method: plane-sweep multi-view stereo. For a reference picture and a list of depths, each other picture is warped
onto the reference as if everything lay at that depth (a homography per depth); where the guess is right, the warped
picture matches the reference (zero-mean normalised cross-correlation over a small window). The best depth per pixel
wins, refined between samples; pixels without a clear winner (no texture, seen by too few pictures) stay unknown.
"""
import numpy as np
import cv2


def gray(rgb):
    return cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0


def _box(a, win):
    return cv2.blur(a, (win, win), borderType=cv2.BORDER_REFLECT)


def sweep(ref, srcs, dmin=0.05, dmax=1.6, n=192, win=7, kbest=2, min_tex=2e-4, max_cost=0.35, min_margin=0.04,
          return_cost=False):
    """Depth (H, W) in metres for the reference view (0 where unknown) and a confidence map.
    ref, srcs: dict(rgb (H,W,3) uint8 top-row-first, K 3x3, T 4x4 camera(OpenCV axes)-to-world)."""
    g0 = gray(ref["rgb"])
    H, W = g0.shape
    K0i = np.linalg.inv(ref["K"])
    T0 = ref["T"]
    invd = np.linspace(1.0 / dmax, 1.0 / dmin, n)
    mu0 = _box(g0, win)
    v0 = np.maximum(_box(g0 * g0, win) - mu0 * mu0, 0)
    G = [gray(s["rgb"]) for s in srcs]
    M = [np.linalg.inv(s["T"]) @ T0 for s in srcs]
    C = np.empty((n, H, W), np.float32)
    S = len(srcs)
    kb = max(1, min(kbest, S))
    for j, q in enumerate(invd):
        cs = np.full((S, H, W), 2.0, np.float32)
        for i, (g, s, Mi) in enumerate(zip(G, srcs, M)):
            Hm = s["K"] @ (Mi[:3, :3] + np.outer(Mi[:3, 3], [0.0, 0.0, q])) @ K0i
            w = cv2.warpPerspective(g, Hm, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                    borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
            ok = (w >= 0).astype(np.float32)
            okw = _box(ok, win) > 0.999
            w = np.where(w >= 0, w, 0)
            mu1 = _box(w, win)
            v1 = np.maximum(_box(w * w, win) - mu1 * mu1, 0)
            cov = _box(g0 * w, win) - mu0 * mu1
            z = cov / np.sqrt(np.maximum(v0, 1e-6) * np.maximum(v1, 1e-6))
            cs[i] = np.where(okw & (v1 > min_tex * 0.25), 1.0 - z, 2.0)
        if S > 1:
            cs.sort(axis=0)
        C[j] = cs[:kb].mean(0)
    j0 = C.argmin(0)
    ii, jj = np.mgrid[0:H, 0:W]
    cb = C[j0, ii, jj]
    cm = C[np.clip(j0 - 1, 0, n - 1), ii, jj]
    cp = C[np.clip(j0 + 1, 0, n - 1), ii, jj]
    den = cm - 2 * cb + cp
    off = np.where(den > 1e-6, 0.5 * (cm - cp) / np.maximum(den, 1e-6), 0.0)
    off = np.clip(off, -0.5, 0.5)
    q = invd[j0] + off * (invd[1] - invd[0])
    # uniqueness: the best cost away from the winner (more than 3 samples off) must be clearly worse
    Cm = C.copy()
    for d in range(-3, 4):
        Cm[np.clip(j0 + d, 0, n - 1), ii, jj] = 9.0
    second = Cm.min(0)
    margin = second - cb
    good = (cb < max_cost) & (margin > min_margin) & (v0 > min_tex) & (j0 > 0) & (j0 < n - 1)
    depth = np.where(good, 1.0 / q, 0.0)
    conf = np.where(good, margin, 0.0)
    if return_cost:
        return depth, conf, C, invd
    return depth, conf


from numba import njit, prange


@njit(cache=True, parallel=False)
def _sgm_path(C, out, dy, dx, P1, P2):
    """Add one path direction of semi-global matching to out (C, out: (n, H, W) float32)."""
    n, H, W = C.shape
    ys = range(H) if dy >= 0 else range(H - 1, -1, -1)
    Lp = np.empty((H, W, n), np.float32)
    for y in ys:
        xs = range(W) if dx >= 0 else range(W - 1, -1, -1)
        for x in xs:
            py, px = y - dy, x - dx
            inside = (py >= 0) and (py < H) and (px >= 0) and (px < W) and not (dy == 0 and dx == 0)
            if not inside:
                for d in range(n):
                    Lp[y, x, d] = C[d, y, x]
            else:
                m = 1e9
                for d in range(n):
                    if Lp[py, px, d] < m:
                        m = Lp[py, px, d]
                for d in range(n):
                    best = Lp[py, px, d]
                    if d > 0 and Lp[py, px, d - 1] + P1 < best:
                        best = Lp[py, px, d - 1] + P1
                    if d < n - 1 and Lp[py, px, d + 1] + P1 < best:
                        best = Lp[py, px, d + 1] + P1
                    if m + P2 < best:
                        best = m + P2
                    Lp[y, x, d] = C[d, y, x] + best - m
            for d in range(n):
                out[d, y, x] += Lp[y, x, d]


def sgm(C, P1=0.04, P2=0.35, dirs=8):
    out = np.zeros_like(C)
    D = [(0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)][:dirs]
    for dy, dx in D:
        _sgm_path(C, out, dy, dx, np.float32(P1), np.float32(P2))
    return out / len(D)


def pick_depth(C, invd, max_cost=0.5, min_margin=0.02, valid=None):
    """Winner per pixel with sub-sample refinement; unknown where the winner is not clear."""
    n, H, W = C.shape
    j0 = C.argmin(0)
    ii, jj = np.mgrid[0:H, 0:W]
    cb = C[j0, ii, jj]
    cm = C[np.clip(j0 - 1, 0, n - 1), ii, jj]
    cp = C[np.clip(j0 + 1, 0, n - 1), ii, jj]
    den = cm - 2 * cb + cp
    off = np.clip(np.where(den > 1e-6, 0.5 * (cm - cp) / np.maximum(den, 1e-6), 0.0), -0.5, 0.5)
    q = invd[j0] + off * (invd[1] - invd[0])
    Cm = C.copy()
    for d in range(-3, 4):
        Cm[np.clip(j0 + d, 0, n - 1), ii, jj] = 9.0
    margin = Cm.min(0) - cb
    good = (cb < max_cost) & (margin > min_margin) & (j0 > 0) & (j0 < n - 1)
    if valid is not None:
        good &= valid
    return np.where(good, 1.0 / q, 0.0), np.where(good, margin, 0.0)


def cost_volume(ref, srcs, dmin, dmax, n=128, win=5, kbest=3, min_tex=1e-4):
    """Matching cost per pixel and depth sample (1 - ZNCC, best kbest sources averaged); 2.0 where unseen."""
    g0 = gray(ref["rgb"])
    H, W = g0.shape
    K0i = np.linalg.inv(ref["K"])
    T0 = ref["T"]
    invd = np.linspace(1.0 / dmax, 1.0 / dmin, n)
    mu0 = _box(g0, win)
    v0 = np.maximum(_box(g0 * g0, win) - mu0 * mu0, 0)
    G = [gray(s["rgb"]) for s in srcs]
    M = [np.linalg.inv(s["T"]) @ T0 for s in srcs]
    S = len(srcs)
    kb = max(1, min(kbest, S))
    C = np.empty((n, H, W), np.float32)
    cs = np.empty((S, H, W), np.float32)
    for j, q in enumerate(invd):
        cs.fill(2.0)
        for i, (g, s, Mi) in enumerate(zip(G, srcs, M)):
            Hm = s["K"] @ (Mi[:3, :3] + np.outer(Mi[:3, 3], [0.0, 0.0, q])) @ K0i
            w = cv2.warpPerspective(g, Hm, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                    borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
            okw = _box((w >= 0).astype(np.float32), win) > 0.999
            w = np.where(w >= 0, w, 0)
            mu1 = _box(w, win)
            v1 = np.maximum(_box(w * w, win) - mu1 * mu1, 0)
            cov = _box(g0 * w, win) - mu0 * mu1
            z = cov / np.sqrt(np.maximum(v0, 1e-6) * np.maximum(v1, 1e-6))
            cs[i] = np.where(okw, 1.0 - z, 2.0)
        if S > 1:
            cs.sort(axis=0)
        C[j] = np.minimum(cs[:kb].mean(0), 1.5)
    # no texture: the window says nothing (cost flat), SGM fills it from the neighbours
    C[:, v0 < min_tex] = 1.0
    return C, invd, v0


def cost_volume2(ref, srcs, dmin, dmax, n=160, win=5, kbest=3, min_tex=1e-4, w_col=0.3, tau_col=0.12):
    """Matching cost per pixel and depth sample: (1 - ZNCC of grey) mixed with a truncated colour difference; robot
    pixels (the robot's own model projected, ref["rob"] / src["rob"]) never match. Best kbest sources averaged."""
    g0 = gray(ref["rgb"])
    c0 = ref["rgb"].astype(np.float32) / 255.0
    H, W = g0.shape
    K0i = np.linalg.inv(ref["K"])
    T0 = ref["T"]
    invd = np.linspace(1.0 / dmax, 1.0 / dmin, n)
    mu0 = _box(g0, win)
    v0 = np.maximum(_box(g0 * g0, win) - mu0 * mu0, 0)
    G = [gray(s["rgb"]) for s in srcs]
    Cs = [s["rgb"].astype(np.float32) / 255.0 for s in srcs]
    R = [(s["rob"].astype(np.float32) if "rob" in s else np.zeros((H, W), np.float32)) for s in srcs]
    M = [np.linalg.inv(s["T"]) @ T0 for s in srcs]
    S = len(srcs)
    kb = max(1, min(kbest, S))
    C = np.empty((n, H, W), np.float32)
    cs = np.empty((S, H, W), np.float32)
    for j, q in enumerate(invd):
        cs.fill(2.0)
        for i in range(S):
            s, Mi = srcs[i], M[i]
            Hm = s["K"] @ (Mi[:3, :3] + np.outer(Mi[:3, 3], [0.0, 0.0, q])) @ K0i
            fl = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
            w = cv2.warpPerspective(G[i], Hm, (W, H), flags=fl, borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
            rb = cv2.warpPerspective(R[i], Hm, (W, H), flags=fl, borderMode=cv2.BORDER_CONSTANT, borderValue=1.0)
            bad = (w < 0) | (rb > 0.01)
            okw = _box(bad.astype(np.float32), win) < 1e-3
            w = np.where(bad, 0, w)
            mu1 = _box(w, win)
            v1 = np.maximum(_box(w * w, win) - mu1 * mu1, 0)
            cov = _box(g0 * w, win) - mu0 * mu1
            z = cov / np.sqrt(np.maximum(v0, 1e-6) * np.maximum(v1, 1e-6))
            cost = 1.0 - z
            if w_col > 0:
                wc = cv2.warpPerspective(Cs[i], Hm, (W, H), flags=fl, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
                dc = _box(np.minimum(np.abs(wc - c0).sum(-1) / 3.0, tau_col), 3) / tau_col
                cost = (1 - w_col) * cost + w_col * 2.0 * dc
            cs[i] = np.where(okw, cost, 2.0)
        if S > 1:
            cs.sort(axis=0)
        C[j] = np.minimum(cs[:kb].mean(0), 1.5)
    C[:, v0 < min_tex] = np.minimum(C[:, v0 < min_tex], 1.0)
    return C, invd, v0


def depth_from(ref, srcs, dmin, dmax, n=160, win=5, kbest=3, max_cost=0.45, min_margin=0.03, w_col=0.3):
    C, invd, v0 = cost_volume2(ref, srcs, dmin, dmax, n=n, win=win, kbest=kbest, w_col=w_col)
    valid = ~ref["rob"] if "rob" in ref else None
    d, conf = pick_depth(C, invd, max_cost=max_cost, min_margin=min_margin, valid=valid)
    return d, conf


def backproject_view(v, d):
    H, W = d.shape
    vs, us = np.nonzero(d > 0)
    z = d[vs, us]
    K = v["K"]
    x = (us - K[0, 2]) * z / K[0, 0]
    y = (vs - K[1, 2]) * z / K[1, 1]
    Pw = (v["T"][:3, :3] @ np.stack([x, y, z])).T + v["T"][:3, 3]
    return Pw, vs, us


def consistent(va, da, others, rel=0.012, abs_=0.003, need=1):
    """Keep depths of view a that agree with the depth map of at least `need` other views (each (view, depth))."""
    P, vs, us = backproject_view(va, da)
    hits = np.zeros(len(P), np.int32)
    for vb, db in others:
        Ti = np.linalg.inv(vb["T"])
        Pc = (Ti[:3, :3] @ P.T).T + Ti[:3, 3]
        z = Pc[:, 2]
        ok = z > 0.02
        u = np.full(len(P), -1, int)
        v = np.full(len(P), -1, int)
        u[ok] = np.round(vb["K"][0, 0] * Pc[ok, 0] / z[ok] + vb["K"][0, 2]).astype(int)
        v[ok] = np.round(vb["K"][1, 1] * Pc[ok, 1] / z[ok] + vb["K"][1, 2]).astype(int)
        inb = ok & (u >= 0) & (u < db.shape[1]) & (v >= 0) & (v < db.shape[0])
        zb = np.zeros(len(P))
        zb[inb] = db[v[inb], u[inb]]
        agree = inb & (zb > 0) & (np.abs(zb - z) < np.maximum(abs_, rel * z))
        hits += agree
    out = np.zeros_like(da)
    keep = hits >= need
    out[vs[keep], us[keep]] = da[vs[keep], us[keep]]
    return out


def depth_sgm(ref, srcs, dmin, dmax, n=160, win=5, kbest=3, P1=0.06, P2=0.8, max_cost=0.35, min_margin=0.03,
              speckle=60):
    """Depth with semi-global matching over the cost volume (smoothness along 8 directions: much fewer wrong depths
    on plain and repeating texture), then small isolated patches removed."""
    C, invd, v0 = cost_volume2(ref, srcs, dmin, dmax, n=n, win=win, kbest=kbest)
    S = sgm(C, P1=P1, P2=P2, dirs=8)
    valid = ~ref["rob"] if "rob" in ref else None
    d, conf = pick_depth(S, invd, max_cost=max_cost, min_margin=min_margin, valid=valid)
    if speckle:
        # patches of a different depth smaller than `speckle` pixels (in inverse depth, 1/16 units) are noise
        q = np.zeros(d.shape, np.int16)
        ok = d > 0
        q[ok] = np.clip(np.round(16.0 * 100.0 / d[ok]), 1, 32000).astype(np.int16)    # 100/d: 1/16 px-like units
        bad = q.copy()
        cv2.filterSpeckles(bad, 0, speckle, 16 * 4)                                    # 4 units of 100/d apart
        d = np.where(ok & (bad != 0), d, 0.0)
    return d, conf


def free_space_filter(va, da, others, tol_rel=0.015, tol_abs=0.004):
    """Remove depths of view a that another view contradicts: the point lies clearly IN FRONT of the surface the
    other view measured along the same ray (that view looks straight through where the point would be). Points the
    other view cannot see (behind its surface, outside its picture, unmeasured there) are kept."""
    P, vs, us = backproject_view(va, da)
    bad = np.zeros(len(P), bool)
    for vb, db in others:
        Ti = np.linalg.inv(vb["T"])
        Pc = (Ti[:3, :3] @ P.T).T + Ti[:3, 3]
        z = Pc[:, 2]
        ok = z > 0.02
        u = np.full(len(P), -1, int)
        v = np.full(len(P), -1, int)
        u[ok] = np.round(vb["K"][0, 0] * Pc[ok, 0] / z[ok] + vb["K"][0, 2]).astype(int)
        v[ok] = np.round(vb["K"][1, 1] * Pc[ok, 1] / z[ok] + vb["K"][1, 2]).astype(int)
        inb = ok & (u >= 0) & (u < db.shape[1]) & (v >= 0) & (v < db.shape[0])
        zb = np.zeros(len(P))
        zb[inb] = db[v[inb], u[inb]]
        tol = np.maximum(tol_abs, tol_rel * z)
        bad |= inb & (zb > 0) & (zb > z + tol)
    out = da.copy()
    out[vs[bad], us[bad]] = 0.0
    return out
