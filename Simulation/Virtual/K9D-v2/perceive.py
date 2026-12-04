"""K9D vision. K9D-v2: what the robot knows comes only from the inputs other VLA models use on this benchmark (the two
colour cameras, the end-effector pose, the finger positions; see ksense.py) and fixed setup facts (camera calibration,
the robot model). No joint angles, no depth, no object poses, shapes, names or goals are read from the simulator."""
import os
import numpy as np
from scipy.spatial import cKDTree

CAMS = ("agentview", "robot0_eye_in_hand")


def _real_depth(sim, d):
    ext = sim.model.stat.extent
    far = sim.model.vis.map.zfar * ext
    near = sim.model.vis.map.znear * ext
    return near / (1.0 - d * (1.0 - near / far))


def capture(sim, cam, H=512, W=512):
    """RGB (H,W,3) uint8, depth in metres (H,W), intrinsics K, camera-to-world 4x4 (OpenCV axes)."""
    rgb, d = sim.render(camera_name=cam, width=W, height=H, depth=True)
    rgb = rgb[::-1].copy()
    d = _real_depth(sim, d[::-1].copy())
    m = sim.model._model
    cid = m.camera(cam).id
    fovy = float(m.cam_fovy[cid])
    f = 0.5 * H / np.tan(fovy * np.pi / 360)
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])
    Rc = sim.data.cam_xmat[cid].reshape(3, 3)
    T = np.eye(4)
    T[:3, :3] = Rc @ np.diag([1.0, -1.0, -1.0])
    T[:3, 3] = sim.data.cam_xpos[cid]
    return dict(cam=cam, rgb=rgb, depth=d, K=K, T=T, H=H, W=W)


SENSE = None          # K9D-v2: the ksense.Sensors of the running episode (camera poses from calibration + sensors)
CONFIG_FN = None      # K9D-v2: () -> model state at the robot's worked-out joint angles (skills.Arm.config_data)


STRICT = os.environ.get("K9D_STRICT_SENSE", "1") == "1"   # K9D-v2: never fall back to the simulator's state


def _intrinsics(sim, cam, H, W):
    if SENSE is None and STRICT:
        raise RuntimeError("K9D-v2: camera pose asked before the sensors were set up (would read the simulator)")
    if SENSE is not None:
        # K9D-v2: the fixed camera's pose is calibration; the wrist camera's is the sensed end-effector pose times its
        # fixed mount (never the simulator's camera)
        K = SENSE.cam_K(cam)
        if K[0, 2] * 2 != W:
            K = K * np.array([[W / (2 * K[0, 2])], [H / (2 * K[1, 2])], [1.0]])
        return K, SENSE.cam_T(cam)
    m = sim.model._model
    cid = m.camera(cam).id
    f = 0.5 * H / np.tan(float(m.cam_fovy[cid]) * np.pi / 360)
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])
    Rc = sim.data.cam_xmat[cid].reshape(3, 3)
    T = np.eye(4)
    T[:3, :3] = Rc @ np.diag([1.0, -1.0, -1.0])
    T[:3, 3] = sim.data.cam_xpos[cid]
    return K, T


def from_obs(sim, obs, cam):
    """A view from the benchmark's own observation (the env's camera image and depth at its resolution).
    Intrinsics and extrinsics are the camera calibration (the wrist camera's pose follows the arm's joints)."""
    rgb = obs[cam + "_image"][::-1].copy()
    if cam + "_vdepth" in obs:
        # K9D-v2-RGB: depth worked out from colour pictures (rgbdepth.py), already in metres, top row first
        d = np.asarray(obs[cam + "_vdepth"], np.float64)
    else:
        d = _real_depth(sim, obs[cam + "_depth"][..., 0][::-1].astype(np.float64))
    H, W = rgb.shape[:2]
    K, T = _intrinsics(sim, cam, H, W)
    return dict(cam=cam, rgb=rgb, depth=d, K=K, T=T, H=H, W=W)


def backproject(view, stride=1, max_depth=3.0):
    """World points (N,3), colours (N,3) and pixel coords (N,2) of a captured view."""
    H, W = view["H"], view["W"]
    vs, us = np.mgrid[0:H:stride, 0:W:stride]
    d = view["depth"][vs, us]
    ok = (d > 0.02) & (d < max_depth)
    us, vs, d = us[ok], vs[ok], d[ok]
    K = view["K"]
    x = (us - K[0, 2]) * d / K[0, 0]
    y = (vs - K[1, 2]) * d / K[1, 1]
    Pc = np.stack([x, y, d, np.ones_like(d)], axis=1)
    Pw = (view["T"] @ Pc.T).T[:, :3]
    return Pw, view["rgb"][vs, us].astype(np.float32) / 255.0, np.stack([us, vs], axis=1)


def project(view, P):
    """World points -> pixel coords (u, v) and depth in that camera."""
    Ti = np.linalg.inv(view["T"])
    Pc = (Ti @ np.c_[P, np.ones(len(P))].T).T[:, :3]
    z = Pc[:, 2]
    u = view["K"][0, 0] * Pc[:, 0] / z + view["K"][0, 2]
    v = view["K"][1, 1] * Pc[:, 1] / z + view["K"][1, 2]
    return np.stack([u, v], axis=1), z


_ROBOT_LOCAL = {}


def robot_cloud(sim, step=0.012, arm_only=False):
    """Surface points of the robot's own links at its current joint angles (from the robot's own model). Each link's
    points in its own frame are worked out once (4 mm apart at most), then only moved to where the link is now.
    arm_only: the arm and the hand, not the mount under its base (pedestal, feet, controller box)."""
    m, d = sim.model._model, sim.data._data
    if CONFIG_FN is not None:
        d = CONFIG_FN()                 # K9D-v2: the robot's shape at its worked-out joint angles, not the simulator's
    elif STRICT:
        raise RuntimeError("K9D-v2: the robot's shape asked before its joint angles were worked out (would read the simulator)")
    key = (id(m), m.ngeom)
    if key not in _ROBOT_LOCAL:
        _ROBOT_LOCAL.clear()
        _ROBOT_LOCAL[key] = _robot_local(m, step)
    out = []
    for g, v in _ROBOT_LOCAL[key]:
        if arm_only and m.body(m.geom_bodyid[g]).name.startswith("mount0"):
            continue
        out.append(v @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g])
    return np.concatenate(out) if out else np.zeros((0, 3))


def _robot_local(m, step):
    import mujoco
    res = []
    for g in range(m.ngeom):
        b = m.body(m.geom_bodyid[g]).name
        if not (b.startswith("robot0_") or b.startswith("gripper0_") or b.startswith("mount0")):
            continue
        R, c = np.eye(3), np.zeros(3)
        t = m.geom_type[g]
        if t == mujoco.mjtGeom.mjGEOM_MESH:
            k = m.geom_dataid[g]
            a, n = m.mesh_vertadr[k], m.mesh_vertnum[k]
            v = m.mesh_vert[a:a + n]
            f0, nf = m.mesh_faceadr[k], m.mesh_facenum[k]
            F = m.mesh_face[f0:f0 + nf]
            # vertices plus face centres and edge midpoints: flat faces of big links have few vertices
            tri = v[F]
            extra = [tri.mean(1), (tri[:, 0] + tri[:, 1]) / 2, (tri[:, 1] + tri[:, 2]) / 2, (tri[:, 0] + tri[:, 2]) / 2]
            # big triangles (flat faces of the hand and links): fill them with points about 8 mm apart
            el = np.max(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2), axis=1)
            kk_all = np.minimum(np.ceil(el / 0.008).astype(int), 20)
            for kk in np.unique(kk_all[kk_all >= 3]):
                big = tri[kk_all == kk]
                ab = np.array([(i_ / kk, j_ / kk) for i_ in range(kk + 1) for j_ in range(kk + 1 - i_)])
                w0 = (1 - ab[:, 0] - ab[:, 1])[None, :, None]
                extra.append((big[:, None, 0] * w0 + big[:, None, 1] * ab[None, :, 0, None] + big[:, None, 2] * ab[None, :, 1, None]).reshape(-1, 3))
            v = np.concatenate([v] + extra)
            v = np.unique(np.round(v / 0.004).astype(np.int64), axis=0) * 0.004
            res.append((g, v))
        else:
            s = m.geom_size[g]
            if t == mujoco.mjtGeom.mjGEOM_BOX:
                hs = s
            elif t in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
                hs = np.array([s[0], s[0], s[1] + (s[0] if t == mujoco.mjtGeom.mjGEOM_CAPSULE else 0)])
            elif t == mujoco.mjtGeom.mjGEOM_SPHERE:
                hs = np.array([s[0]] * 3)
            else:
                continue
            k = [max(2, int(np.ceil(2 * h / step)) + 1) for h in hs]
            gx, gy, gz = np.meshgrid(*[np.linspace(-1, 1, kk) for kk in k], indexing="ij")
            pts = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], 1) * hs
            res.append((g, pts))
    return res


def robot_mask(sim, P, margin=0.014):
    """True for points on the robot itself (self-filtering with the robot's own model and joint angles)."""
    Rb = robot_cloud(sim)
    if not len(Rb) or not len(P):
        return np.zeros(len(P), bool)
    d, _ = cKDTree(Rb).query(P, k=1, distance_upper_bound=margin)
    return np.isfinite(d)


def table_height(P):
    """Height of the main support plane: the most populated horizontal layer of points in front of the robot."""
    z = P[:, 2]
    hist, edges = np.histogram(z, bins=np.arange(-0.2, 1.6, 0.003))
    k = int(np.argmax(hist))
    sel = (z > edges[k] - 0.004) & (z < edges[k + 1] + 0.004)
    return float(np.median(z[sel]))


def voxel(P, C, size=0.004):
    key = np.floor(P / size).astype(np.int64)
    _, idx = np.unique(key, axis=0, return_index=True)
    return P[idx], C[idx]


def clusters(P, C, eps=0.011, min_pts=12):
    """Connected components of a point set (Euclidean distance below eps)."""
    if not len(P):
        return []
    tree = cKDTree(P)
    pairs = tree.query_pairs(eps, output_type="ndarray")
    parent = np.arange(len(P))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    roots = np.array([find(i) for i in range(len(P))])
    out = []
    for r in np.unique(roots):
        idx = np.where(roots == r)[0]
        if len(idx) >= min_pts:
            out.append(idx)
    return out


def quiet_cameras(env):
    """Stop the env from rendering camera observations at every step (pure compute saving: the policy renders the
    same cameras, at the same resolution, only at the moments it looks)."""
    E = env.env
    names = [n for n in E._observables if n.endswith("_image") or n.endswith("_depth")]
    for n in names:
        E.modify_observable(observable_name=n, attribute="enabled", modifier=False)
        E.modify_observable(observable_name=n, attribute="active", modifier=False)
    E._cam_res = (E.camera_heights[0], E.camera_widths[0])
    return names


RGB_ONLY = os.environ.get("K9D_RGB_ONLY", "1") == "1"      # K9D-v2: colour pictures only, no depth camera


def render_obs(env, cams=CAMS):
    """The camera part of an observation, rendered now exactly as the env's camera sensors do (raw orientation).
    K9D-v2 (colour only): no depth is rendered at all."""
    E = env.env
    H, W = getattr(E, "_cam_res", (E.camera_heights[0], E.camera_widths[0]))
    out = {}
    for c in cams:
        if RGB_ONLY:
            out[c + "_image"] = E.sim.render(camera_name=c, width=W, height=H, depth=False)
            continue
        rgb, d = E.sim.render(camera_name=c, width=W, height=H, depth=True)
        out[c + "_image"] = rgb
        out[c + "_depth"] = d[..., None]
    return out
