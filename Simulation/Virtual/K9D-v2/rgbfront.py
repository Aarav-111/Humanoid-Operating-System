"""K9D-v2 (colour only): upright faces (a cabinet's drawer fronts and handles) are hardly seen by the hand camera from
above. Before a drawer is used, the hand goes to a point in front of the cabinet's face, from where the hand camera
sees the face slanted, and looks; the drawer's points are then taken again from its marks in the first frame.

Which side is the face: the cabinet's lid (its highest big flat layer, measured from above) is a rectangle; of its
four upright sides, the face is the one the fixed camera sees the drawer's marks on (the camera ray through the marks
meets that side's plane inside the side, between the table and the lid)."""
import numpy as np
import cv2
from scipy.spatial import cKDTree


def lid_rect(G, table_z):
    z = G[:, 2]
    if len(G) < 30:
        return None
    bins = np.arange(z.min(), z.max() + 0.012, 0.006)
    h, e = np.histogram(z, bins=bins)
    big = np.where(h > 0.3 * h.max())[0]
    topz = (e[big[-1]] + e[big[-1] + 1]) / 2 if len(big) else z.max()
    lid = G[np.abs(z - topz) < 0.008]
    if len(lid) < 20 or topz < table_z + 0.05:
        return None
    (cx, cy), (w, h_), ang = cv2.minAreaRect((lid[:, :2] * 1000).astype(np.float32))
    th = np.radians(ang)
    ax = np.array([[np.cos(th), np.sin(th)], [-np.sin(th), np.cos(th)]])      # rows: the rectangle's two axes
    return dict(c=np.array([cx, cy]) / 1000.0, half=np.array([w, h_]) / 2000.0, axes=ax, top=float(topz))


def mark_rays(mk, view, marks):
    m = np.isin(mk, marks)
    if m.sum() < 3:
        return None
    vs, us = np.nonzero(m)
    K, T = view["K"], view["T"]
    d = np.stack([(us - K[0, 2]) / K[0, 0], (vs - K[1, 2]) / K[1, 1], np.ones(len(us))], 1) @ T[:3, :3].T
    return T[:3, 3], d / np.linalg.norm(d, axis=1, keepdims=True)


def find_face(rect, rays, table_z, log=None):
    """The lid side the marks' rays meet: (outward normal n (xy), a point on the face (xyz), hit fraction)."""
    o, D = rays
    best = None
    fracs = []
    for k in (0, 1):
        for sg in (1.0, -1.0):
            n = rect["axes"][k] * sg
            t_ax = rect["axes"][1 - k]
            p0 = rect["c"] + n * rect["half"][k]                       # the side's plane: (x - p0) . n = 0
            den = D[:, :2] @ n
            ok = den < -1e-6                                         # the ray comes toward the side from outside
            t = np.where(ok, ((p0 - o[:2]) @ n) / np.where(ok, den, 1.0), -1)
            X = o + t[:, None] * D
            lat = np.abs((X[:, :2] - rect["c"]) @ t_ax)
            inside = ok & (t > 0) & (lat < rect["half"][1 - k] + 0.01) & (X[:, 2] > table_z - 0.01) & (X[:, 2] < rect["top"] + 0.01)
            frac = float(inside.mean())
            fracs.append(f"n=({n[0]:.2f},{n[1]:.2f}) {100 * frac:.0f}%")
            if frac > 0.3 and (best is None or frac > best[2] + 1e-6):
                best = (n, np.median(X[inside], axis=0), frac)
    if log:
        log(f"    cabinet lid: centre ({rect['c'][0]:.3f},{rect['c'][1]:.3f}) half {np.round(rect['half'], 3).tolist()} top "
            f"{rect['top']:.3f}; sides met by the marks' rays: {', '.join(fracs)}")
    return best
