"""DEVELOPMENT TEST: lifting a plate by its rim (LIBERO's plate / yellow_plate), in a plain scene.

The robot plans and grasps from its depth cameras as usual (vskills.pick); the harness only (a) tells which camera
segments are the plate (from the simulator, as the planner's marks would), and (b) judges from the simulator's state
whether the plate is still held after a carry. Settings come from the environment (K9D_PLATE_TILT, K9D_PLATE_ZG, ...).

  python plate_test.py --kinds plate,yellow_plate --spots 0 1 2 3 4 --out /tmp/plate_test.jsonl
"""
import os, sys, json, argparse, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
os.environ.setdefault("K9D_RGB_ONLY", "0")
import numpy as np
from scipy.spatial.transform import Rotation as Rot

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import k9d3d_test as kt

SPOTS = [(0.04, -0.04), (-0.21, -0.07), (0.0, 0.15), (-0.12, 0.20), (0.10, 0.08), (-0.05, -0.15), (0.05, -0.02), (0.046, -0.033)]


def contacts(env, plate):
    import mujoco
    sim = env.env.sim
    m, d = sim.model._model, sim.data._data
    bid = env.env.obj_body_id[plate]
    out = []
    for i in range(d.ncon):
        c = d.contact[i]
        b1, b2 = m.geom_bodyid[c.geom1], m.geom_bodyid[c.geom2]

        def root(b):
            while b != 0 and b != bid:
                b = m.body_parentid[b]
            return b
        n1 = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, c.geom1) or f"g{c.geom1}"
        n2 = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, c.geom2) or f"g{c.geom2}"
        if (root(b1) == bid) != (root(b2) == bid):
            other = n2 if root(b1) == bid else n1
            if "finger" in other or "gripper" in other or "hand" in other:
                out.append(dict(g=other, pos=np.round(c.pos, 3).tolist(), n=np.round(c.frame[:3], 2).tolist()))
    return out


def trial(kind, spot, seed=0, carry=0.25):
    import perceive as pc
    import vscene, ksense, kobserve
    from vskills import VSkills, Entity
    from skills import Arm, SkillError, Done, OutOfTime, Slipped
    name = f"{kind}_1"
    objs = {name: kind}
    regs = {name: (spot[0] - 0.01, spot[1] - 0.01, spot[0] + 0.01, spot[1] + 0.01)}
    if os.environ.get("PT_GOAL_LAYOUT"):
        # LIBERO-goal's neighbours of the plate: a bowl and a cream cheese box (as in 'push the plate to the front of the stove')
        objs.update({"akita_black_bowl_1": "akita_black_bowl", "cream_cheese_1": "cream_cheese"})
        regs.update({"akita_black_bowl_1": (-0.10, -0.01, -0.08, 0.01), "cream_cheese_1": (-0.06, 0.12, -0.04, 0.14)})
    spec = dict(language="lift the plate", objects=objs, regions=regs, lie=[], subject=name, goal=f"(On {name} {name})")
    kt.TESTS["plate_" + kind] = spec
    from libero.libero.envs import OffScreenRenderEnv
    lines = []

    def log(*a):
        lines.append(" ".join(str(x) for x in a))
    env = OffScreenRenderEnv(bddl_file_name=kt.write_bddl("plate_" + kind, spec), camera_heights=256, camera_widths=256,
                             camera_depths=True)
    env.seed(seed)
    env.reset()
    for _ in range(10):
        env.step([0, 0, 0, 0, 0, 0, -1])
    sim = env.env.sim
    bid = env.env.obj_body_id[name]
    z0 = float(sim.data.body_xpos[bid][2])
    q0_ = sim.data.body_xquat[bid].copy()
    yaw0_ = float(np.degrees(np.arctan2(2 * (q0_[0] * q0_[3] + q0_[1] * q0_[2]), 1 - 2 * (q0_[2] ** 2 + q0_[3] ** 2))))
    if os.environ.get("PT_YAW") is not None:
        # set the plate's turn about the vertical (DEV harness): its rim is made of 8 flat facets
        jn = f"{name}_joint0"
        qq = sim.data.get_joint_qpos(jn).copy()
        Rn = Rot.from_euler("z", float(os.environ["PT_YAW"]), degrees=True) * Rot.from_euler("z", -yaw0_, degrees=True) \
            * Rot.from_quat([qq[4], qq[5], qq[6], qq[3]])
        x_, y_, z_, w_ = Rn.as_quat()
        qq[3:7] = [w_, x_, y_, z_]
        sim.data.set_joint_qpos(jn, qq)
        sim.forward()
        for _ in range(20):
            env.step([0, 0, 0, 0, 0, 0, -1])
        q0_ = sim.data.body_xquat[bid].copy()
        yaw0_ = float(np.degrees(np.arctan2(2 * (q0_[0] * q0_[3] + q0_[1] * q0_[2]), 1 - 2 * (q0_[2] ** 2 + q0_[3] ** 2))))
    pc.quiet_cameras(env)
    pc.SENSE = ksense.of(env)
    kobserve.new_episode(env)
    Arm(env, 900, log)
    obs = pc.render_obs(env)
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    pb = sim.data.body_xpos[bid]
    keep = [k for k in np.unique(sc.lab[sc.lab > 0]) if np.linalg.norm(np.median(sc.P[sc.lab == k][:, :2], 0) - pb[:2]) < 0.06]
    ents = {name: Entity(name, kind.replace("_", " "), sc.P[np.isin(sc.lab, keep)])}
    if os.environ.get("PT_HIGH"):
        ents["__high__"] = Entity("__high__", "stove", np.array([[0.3, 0.3, z0 + 0.10]] * 20))
    sk = VSkills(env, 900, sc, ents, obs, log=log)
    res = dict(kind=kind, spot=spot, tilt=os.environ.get("K9D_PLATE_TILT", "25"), zg=os.environ.get("K9D_PLATE_ZG", "0.006"),
               plate_yaw=round(yaw0_, 1))
    try:
        if os.environ.get("PT_HIGH"):
            sk.next_target = "__high__"
        sk.pick(name)
        arm = sk.arm
        res["t_pick"] = int(arm.t)
        res["hand_yaw"] = round(float(np.degrees(arm.yaw())), 1)
        res["open_mm"] = round(1000 * float(arm.opening()), 1)
        q = sim.data.body_xquat[bid]
        R = Rot.from_quat([q[1], q[2], q[3], q[0]]).as_matrix()
        res["tilt_after_lift"] = round(float(np.degrees(np.arccos(abs(R[2, 2])))), 1)
        res["dz_after_lift"] = round(float(sim.data.body_xpos[bid][2] - z0), 3)
        res["contacts"] = contacts(env, name)
        p = arm.pos()
        if os.environ.get("PT_HOLD"):
            # DEV: hold still in the air and watch the fingers' opening and the plate's place in the hand (creep)
            hold = []
            p_h = arm.pos().copy()
            arm.goto(p_h + np.array([0, 0, 0.12]), tol=0.005, max_n=30)
            for k in range(int(os.environ["PT_HOLD"]) // 10):
                rel = sim.data.body_xpos[bid] - arm.pos()
                hold.append((arm.t, round(1000 * float(arm.opening()), 1), round(100 * float(rel[2]), 2)))
                arm.hold(10)
            res["hold"] = hold
            res["contacts_end"] = contacts(env, name)
        if os.environ.get("PT_CARRY", "transit") == "transit":
            # the system's own carry (as place() does it): across to a spot 25 cm away, down to 3 cm above the table
            sk.transit(np.array([p[0] - 0.1, p[1] + carry]), z0 + 0.10, arm.yaw(), exclude=(name,))
        else:
            for k, tgt in enumerate([p + np.array([0, carry, 0.0]), p + np.array([-0.1, carry, 0.06]),
                                     p + np.array([-0.1, carry, -0.03])]):
                arm.goto(tgt, tol=0.015, max_n=40)
        res["dz_after_carry"] = round(float(sim.data.body_xpos[bid][2] - z0), 3)
        q = sim.data.body_xquat[bid]
        R = Rot.from_quat([q[1], q[2], q[3], q[0]]).as_matrix()
        res["tilt_after_carry"] = round(float(np.degrees(np.arccos(abs(R[2, 2])))), 1)
        res["held"] = res["dz_after_carry"] > 0.03
    except Exception as ex:
        res["error"] = f"{type(ex).__name__}: {ex}"
        res["held"] = False
        res["dz_end"] = round(float(sim.data.body_xpos[bid][2] - z0), 3)
    res["log"] = [l for l in lines if "grasp plan" in l or "closing" in l or "slipped" in l or "rim" in l][:6]
    env.close()
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--kinds", default="plate,yellow_plate")
    ap.add_argument("--spots", nargs="*", type=int, default=list(range(len(SPOTS))))
    ap.add_argument("--out", default="/tmp/plate_test.jsonl")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    for kind in a.kinds.split(","):
        for i in a.spots:
            try:
                r = trial(kind, SPOTS[i])
            except Exception:
                r = dict(kind=kind, spot=SPOTS[i], error=traceback.format_exc()[-400:], held=False)
            r["tag"] = a.tag
            print(json.dumps({k: v for k, v in r.items() if k != "contacts"}), flush=True)
            with open(a.out, "a") as f:
                f.write(json.dumps(r) + "\n")
