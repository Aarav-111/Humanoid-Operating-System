"""K9D-v2 (colour only): the outline of a flat target (a plate, a burner) from one picture taken straight above it.

Stereo measures a plate's rim well but its plain white middle hardly at all, so its points are a partial ring and the
middle found from them was 1-2 cm off (seen). From above, the plate's outline in the picture is exact; its height is
known from the stereo points; each outline pixel's ray meets the plane at that height at the outline's true place."""
import numpy as np
import cv2
import rgbmarks


def project(v, P):
    Ti = np.linalg.inv(v["T"])
    Pc = (Ti[:3, :3] @ P.T).T + Ti[:3, 3]
    ok = Pc[:, 2] > 0.02
    u = np.full(len(P), -1)
    w = np.full(len(P), -1)
    u[ok] = np.round(v["K"][0, 0] * Pc[ok, 0] / Pc[ok, 2] + v["K"][0, 2]).astype(int)
    w[ok] = np.round(v["K"][1, 1] * Pc[ok, 1] / Pc[ok, 2] + v["K"][1, 2]).astype(int)
    inb = ok & (u >= 0) & (u < v["W"]) & (w >= 0) & (w < v["H"])
    return u, w, inb


def rays_to_plane(v, us, vs, z):
    K, T = v["K"], v["T"]
    d = np.stack([(us - K[0, 2]) / K[0, 0], (vs - K[1, 2]) / K[1, 1], np.ones(len(us))], 1) @ T[:3, :3].T
    t = (z - T[2, 3]) / d[:, 2]
    return T[:3, 3] + t[:, None] * d


def silhouette_centre(v, P, z_top, rob=None, min_overlap=0.5):
    """(centre xy, radius, n outline px) of the region of the picture the target's points fall on, or None."""
    tab = rgbmarks.table_mask(v["rgb"], rob)
    lab = rgbmarks.segment_off_table(v["rgb"], tab | (rob if rob is not None else False))
    u, w, inb = project(v, P)
    if inb.sum() < 20:
        return None
    labs = lab[w[inb], u[inb]]
    labs = labs[~tab[w[inb], u[inb]]]
    if not len(labs):
        return None
    ids, cnt = np.unique(labs, return_counts=True)
    keep = ids[cnt >= max(10, 0.1 * cnt.sum())]
    m = np.isin(lab, keep) & ~tab
    if rob is not None:
        m &= ~rob
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, cc = cv2.connectedComponents(m)
    if n <= 1:
        return None
    # the component holding most of the projected points
    best = max(range(1, n), key=lambda k: int(np.sum(cc[w[inb], u[inb]] == k)))
    reg = (cc == best).astype(np.uint8)
    reg = cv2.morphologyEx(reg, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    # holes filled: the plate's white middle may be cut out as "table-like"
    cs, _ = cv2.findContours(reg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    pts = c[:, 0, :]
    # an outline touching the picture's border is not the whole thing
    if (pts[:, 0].min() <= 1 or pts[:, 1].min() <= 1 or pts[:, 0].max() >= v["W"] - 2 or pts[:, 1].max() >= v["H"] - 2):
        return None
    X = rays_to_plane(v, pts[:, 0].astype(float), pts[:, 1].astype(float), z_top)
    xy = X[:, :2]
    # circle through the outline (least squares); its middle is the thing's middle
    A = np.c_[2 * xy, np.ones(len(xy))]
    b = (xy ** 2).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cxy = sol[:2]
    r = float(np.sqrt(max(sol[2] + cxy @ cxy, 0)))
    resid = float(np.median(np.abs(np.linalg.norm(xy - cxy, axis=1) - r)))
    return cxy, r, len(pts), resid
