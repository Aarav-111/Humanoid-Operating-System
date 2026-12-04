"""Repaired copies of three LIBERO-PRO tasks that cannot be solved as published (each checked on development layouts,
see REPAIRS[...]["why"]). ENVIRONMENT side only: the policy, its sensors, its planner and its rules are exactly the
same as for every other task, and nothing in the policy knows which tasks were repaired.

These copies are used ONLY for the separately reported "repaired tasks" result. The official LIBERO-PRO result is
always the one on the unmodified task files (K9D_REPAIRED unset): a score on changed task files is not LIBERO-PRO.

  K9D_REPAIRED=1   run_task uses the repaired task file (if any) and applies the repair after each episode's start

Repairs (simulator objects and goals only):
  libero_object_env-2  the salad dressing starts 1.3 cm inside the table top (its true pose never moves when the
                       fingers close on it and lift: it cannot be picked up at all). Repair: after each episode's
                       start, every movable object that starts inside what it stands on is lifted out of it (MuJoCo's
                       own contact depths), then the usual 10 waiting steps let it settle.
  libero_10_task-8     the instruction says "put the LEFT moka pot on the stove"; the task file's own regions put
                       moka_pot_2 on the left and moka_pot_1 on the right, but the goal asks for moka_pot_1 (the right
                       one). Repair: the goal asks for moka_pot_2, the left one (as the instruction says).
  libero_10_object-9   the instruction names "the yellow and white mug"; the scene has a white mug (porcelain_mug)
                       and a red coffee mug (the object perturbation's replacement), the goal asks for the red one.
                       No object in the scene is the one named. Repair: the simulator's own yellow-and-white mug
                       (white_yellow_mug, from the original LIBERO-10 task) takes the red mug's place and the goal.
"""
import os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

REPAIRS = {
    "libero_object_env-2": dict(bddl=None, lift=True,
                                why="salad dressing starts embedded 1.3 cm in the table and cannot be lifted"),
    "libero_10_task-8": dict(bddl="repaired/libero_10_task-8.bddl", lift=False,
                             why="instruction says left moka pot, goal asked for the right one (moka_pot_1)"),
    "libero_10_object-9": dict(bddl="repaired/libero_10_object-9.bddl", lift=True,
                               why="instruction names a yellow-and-white mug that is not in the scene"),
}


def active():
    return os.environ.get("K9D_REPAIRED", "0") == "1"


def keys():
    return sorted(REPAIRS)


def bddl_for(key, default):
    """The task file to load for this key (the repaired copy when running the repaired set)."""
    r = REPAIRS.get(key)
    if not active() or r is None or not r["bddl"]:
        return default
    return os.path.join(HERE, r["bddl"])


def lift_embedded(env, log=None, tol=0.0015, iters=6):
    """Every movable object that starts inside something (a contact deeper than tol) is lifted straight up out of it
    (by MuJoCo's own contact depth plus 1 mm), a few times over. Returns {object: total lift in m}."""
    E = env.env
    sim = E.sim
    m, d = sim.model._model, sim.data._data
    import mujoco
    lifted = {}
    body_of = {}
    for name, obj in E.objects_dict.items():
        bid = E.obj_body_id.get(name)
        if bid is None or not getattr(obj, "joints", None):
            continue
        body_of[name] = bid
    if not body_of:
        return lifted

    def root_body(b):
        while m.body_parentid[b] != 0 and m.body_parentid[b] not in body_of.values():
            b = m.body_parentid[b]
        return b
    for _ in range(iters):
        mujoco.mj_forward(m, d)
        depth = {}
        for i in range(d.ncon):
            c = d.contact[i]
            if c.dist >= -tol:
                continue
            for g in (c.geom1, c.geom2):
                b = int(m.geom_bodyid[g])
                # the object whose body (or one of its sub-bodies) this geom belongs to
                for name, bid in body_of.items():
                    bb = b
                    while bb != 0 and bb != bid:
                        bb = int(m.body_parentid[bb])
                    if bb == bid:
                        other = c.geom2 if g == c.geom1 else c.geom1
                        ob = int(m.geom_bodyid[other])
                        # only what it stands in (a fixture, the table, another object below it), not the robot
                        if "robot" in mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, ob) or "gripper" in mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, ob):
                            continue
                        if d.xpos[ob][2] > d.xpos[bid][2] + 0.02:
                            continue                      # the other thing is above it: not what it stands in
                        depth[name] = max(depth.get(name, 0.0), -float(c.dist))
        if not depth:
            break
        for name, dz in depth.items():
            obj = E.objects_dict[name]
            jn = obj.joints[0]
            jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, jn)
            if jid < 0 or m.jnt_type[jid] != mujoco.mjtJoint.mjJNT_FREE:
                continue
            adr = m.jnt_qposadr[jid]
            d.qpos[adr + 2] += dz + 0.001
            vadr = m.jnt_dofadr[jid]
            d.qvel[vadr:vadr + 6] = 0.0
            lifted[name] = lifted.get(name, 0.0) + dz + 0.001
    mujoco.mj_forward(m, d)
    if log and lifted:
        log("  (repaired task) objects lifted out of what they started inside: "
            + ", ".join(f"{k} {1000 * v:.1f} mm" for k, v in sorted(lifted.items())))
    return lifted


def after_init(env, key, log=None):
    """Applied right after an episode's start (after set_init_state, or after reset on a development layout),
    before the 10 waiting steps, only when running the repaired set."""
    r = REPAIRS.get(key)
    if not active() or r is None:
        return None
    if r.get("lift"):
        return lift_embedded(env, log)
    return None
