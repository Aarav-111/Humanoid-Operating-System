"""Scene reading for real LIBERO / LIBERO-Pro envs: objects, fixtures, regions, states, geometry (privileged simulator state)."""
import numpy as np
import mujoco


def body_subtree(model, root):
    out, stack = [], [root]
    while stack:
        b = stack.pop(); out.append(b)
        stack += [c for c in range(model.nbody) if model.body_parentid[c] == b and c != b]
    return out


def geom_points(model, data, g):
    """World-frame points describing geom g (mesh vertices or primitive corners)."""
    t = model.geom_type[g]; pos = data.geom_xpos[g]; R = data.geom_xmat[g].reshape(3, 3); s = model.geom_size[g]
    if t == mujoco.mjtGeom.mjGEOM_MESH:
        m = model.geom_dataid[g]; a, n = model.mesh_vertadr[m], model.mesh_vertnum[m]
        v = model.mesh_vert[a:a + n]
        if n > 400:
            v = v[:: max(1, n // 400)]
        return v @ R.T + pos
    if t == mujoco.mjtGeom.mjGEOM_BOX:
        c = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * s
        return c @ R.T + pos
    if t in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
        r, h = s[0], s[1] + (s[0] if t == mujoco.mjtGeom.mjGEOM_CAPSULE else 0)
        ang = np.linspace(0, 2 * np.pi, 12, endpoint=False)
        ring = np.stack([r * np.cos(ang), r * np.sin(ang), np.zeros_like(ang)], 1)
        pts = np.concatenate([ring + [0, 0, h], ring - [0, 0, h]])
        return pts @ R.T + pos
    if t == mujoco.mjtGeom.mjGEOM_SPHERE:
        r = s[0]; c = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * r
        return c + pos
    if t == mujoco.mjtGeom.mjGEOM_ELLIPSOID:
        c = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * s
        return c @ R.T + pos
    return np.array([pos])


def object_geoms(env, name, collision_only=True):
    E = env.env if hasattr(env, "env") else env
    model = E.sim.model._model
    root = E.obj_body_id[name]
    bodies = set(body_subtree(model, root))
    gs = [g for g in range(model.ngeom) if model.geom_bodyid[g] in bodies]
    if collision_only:
        col = [g for g in gs if model.geom_contype[g] or model.geom_conaffinity[g]]
        gs = col or gs
    return gs


def object_points(env, name, collision_only=True):
    E = env.env if hasattr(env, "env") else env
    model, data = E.sim.model._model, E.sim.data._data
    pts = [geom_points(model, data, g) for g in object_geoms(env, name, collision_only)]
    return np.concatenate(pts) if pts else np.zeros((1, 3))


def aabb(env, name):
    p = object_points(env, name)
    return p.min(0), p.max(0)
