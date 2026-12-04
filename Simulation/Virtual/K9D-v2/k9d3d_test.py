"""DEVELOPMENT TESTS for K9D 3D manipulation (k9d3d.py), in new LIBERO scenes built from LIBERO's own objects.

The robot's inputs are the usual ones (depth cameras, its own model and encoders, finger positions). Two harness
shortcuts, for testing the manipulation skills on their own: which camera segments belong to which object is taken from
the simulator (in the real system the planner's marks give this), and success is judged from the simulator's state.

  python k9d3d_test.py [--tests standup,laydown,pour,sidepick] [--seeds 1,2,3] [--record DIR]
"""
import os, sys, json, time, argparse, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
os.environ.setdefault("K9D_RGB_ONLY", "0")          # the depth version of K9D
import numpy as np
from scipy.spatial.transform import Rotation as Rot

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCENES = os.path.join(HERE, "k9d3d_scenes")

BDDL = """(define (problem LIBERO_Tabletop_Manipulation)
  (:domain robosuite)
  (:language {language})
    (:regions
{regions}
    )
  (:fixtures
    main_table - table
  )
  (:objects
{objects}
  )
  (:obj_of_interest
    {interest}
  )
  (:init
{init}
  )
  (:goal
    (And {goal})
  )
)
"""


def region(name, x0, y0, x1, y1):
    return f"""      ({name}
          (:target main_table)
          (:ranges (
              ({x0} {y0} {x1} {y1})
            )
          )
      )"""


TESTS = {
    # a bottle lying on its side: stand it up on its base
    "standup": dict(language="stand the ketchup bottle up", objects={"ketchup_1": "ketchup", "plate_1": "plate",
                    "akita_black_bowl_1": "akita_black_bowl"},
                    regions={"ketchup_1": (-0.06, -0.08, -0.02, -0.04), "plate_1": (0.06, 0.12, 0.08, 0.14),
                             "akita_black_bowl_1": (-0.16, 0.14, -0.14, 0.16)},
                    lie=["ketchup_1"], subject="ketchup_1", goal="(On plate_1 ketchup_1)"),
    # a standing bottle: lay it down
    "laydown": dict(language="lay the milk carton down", objects={"milk_1": "milk", "plate_1": "plate"},
                    regions={"milk_1": (-0.04, -0.06, -0.02, -0.04), "plate_1": (0.06, 0.12, 0.08, 0.14)},
                    lie=[], subject="milk_1", goal="(On plate_1 milk_1)"),
    # pour from a mug into a bowl, then stand the mug back
    "pour": dict(language="pour the mug into the bowl", objects={"porcelain_mug_1": "porcelain_mug",
                 "akita_black_bowl_1": "akita_black_bowl"},
                 regions={"porcelain_mug_1": (-0.08, -0.12, -0.06, -0.10), "akita_black_bowl_1": (0.02, 0.08, 0.04, 0.10)},
                 lie=[], subject="porcelain_mug_1", target="akita_black_bowl_1", goal="(On akita_black_bowl_1 porcelain_mug_1)"),
    # grasp a tall bottle from the side and stand it on the plate
    "sidepick": dict(language="pick the salad dressing from the side and stand it on the plate",
                     objects={"salad_dressing_1": "salad_dressing", "plate_1": "plate"},
                     regions={"salad_dressing_1": (-0.06, -0.10, -0.04, -0.08), "plate_1": (0.04, 0.10, 0.06, 0.12)},
                     lie=[], subject="salad_dressing_1", target="plate_1", goal="(On plate_1 salad_dressing_1)"),
}


def write_bddl(name, spec):
    os.makedirs(SCENES, exist_ok=True)
    regs = "\n".join(region(f"{o}_region", *spec["regions"][o]) for o in spec["objects"])
    objs = "\n".join(f"    {o} - {c}" for o, c in spec["objects"].items())
    init = "\n".join(f"    (On {o} main_table_{o}_region)" for o in spec["objects"])
    txt = BDDL.format(language=spec["language"], regions=regs, objects=objs, interest=spec["subject"], init=init,
                      goal=spec["goal"])
    path = os.path.join(SCENES, f"{name}.bddl")
    open(path, "w").write(txt)
    return path


def body_axes(env, name):
    """DEV: an object's long axis in its body frame, and which end is the wide one (from its own collision mesh)."""
    import mujoco
    sim = env.env.sim
    m = sim.model._model
    bid = env.env.obj_body_id[name]
    V = []
    for g in range(m.ngeom):
        b = m.geom_bodyid[g]
        # the object's geoms hang under its root body
        root = b
        while root != 0 and root != bid:
            root = m.body_parentid[root]
        if root != bid or m.geom_type[g] != mujoco.mjtGeom.mjGEOM_MESH:
            continue
        mid = m.geom_dataid[g]
        Vm = np.array(m.mesh_vert[m.mesh_vertadr[mid]: m.mesh_vertadr[mid] + m.mesh_vertnum[mid]], float)
        d = sim.data._data
        Rg = d.geom_xmat[g].reshape(3, 3)
        W = Vm @ Rg.T + d.geom_xpos[g]
        Rb = d.xmat[bid].reshape(3, 3)
        V.append((W - d.xpos[bid]) @ Rb)
    V = np.concatenate(V)
    c = V.mean(0)
    w, E = np.linalg.eigh(np.cov((V - c).T))
    ax = E[:, -1]
    t = (V - c) @ ax
    lo, hi = np.percentile(t, [2, 98])
    rad = np.linalg.norm((V - c) - np.outer(t, ax), axis=1)
    w_lo = np.percentile(rad[t < lo + 0.2 * (hi - lo)], 80)
    w_hi = np.percentile(rad[t > hi - 0.2 * (hi - lo)], 80)
    base = -ax if w_lo >= w_hi else ax
    return ax, base, float(hi - lo)


def world_axis(env, name, v_body):
    bid = env.env.obj_body_id[name]
    return env.env.sim.data._data.xmat[bid].reshape(3, 3) @ v_body


def lay_flat(env, name, axis_body, settle=40):
    """DEV scene setup: turn the object so its long axis lies level, a little above the table, and let it settle."""
    sim = env.env.sim
    jn = f"{name}_joint0"
    q = sim.data.get_joint_qpos(jn).copy()
    R = Rot.from_quat([q[4], q[5], q[6], q[3]]).as_matrix()
    a_w = R @ axis_body
    k = np.cross(a_w, [0, 0, 1.0])
    k = k / (np.linalg.norm(k) + 1e-9) if np.linalg.norm(k) > 1e-6 else np.array([1.0, 0, 0])
    Rn = Rot.from_rotvec(np.pi / 2 * k).as_matrix() @ R
    qx, qy, qz, qw = Rot.from_matrix(Rn).as_quat()
    q[3:7] = [qw, qx, qy, qz]
    q[2] += 0.05
    sim.data.set_joint_qpos(jn, q)
    sim.forward()
    for _ in range(settle):
        env.step([0, 0, 0, 0, 0, 0, -1])


def run(test, seed, max_steps=700, record=None, verbose=True):
    import perceive as pc
    import vscene, ksense, kobserve
    from libero.libero.envs import OffScreenRenderEnv
    from vskills import VSkills, Entity
    from skills import Arm, SkillError, Done, OutOfTime
    import k9d3d
    spec = TESTS[test]
    lines = []

    def log(*a):
        s = " ".join(str(x) for x in a)
        lines.append(s)
        if verbose:
            print(s, flush=True)
    env = OffScreenRenderEnv(bddl_file_name=write_bddl(test, spec), camera_heights=256, camera_widths=256,
                             camera_depths=True)
    env.seed(seed)
    env.reset()
    for _ in range(10):
        env.step([0, 0, 0, 0, 0, 0, -1])
    subj = spec["subject"]
    ax_b, base_b, length = body_axes(env, subj)
    for o in spec["lie"]:
        lay_flat(env, o, body_axes(env, o)[0])
    pc.quiet_cameras(env)
    pc.SENSE = ksense.of(env)
    kobserve.new_episode(env)
    Arm(env, max_steps, log)
    obs = pc.render_obs(env)
    sc = vscene.Scene(env.env.sim, vscene.observe(env.env.sim, obs=obs)).segment()
    # HARNESS: which segments are which object (the simulator's body positions; the planner's marks in the system)
    ents = {}
    for o, cls in spec["objects"].items():
        pb = env.env.sim.data.body_xpos[env.env.obj_body_id[o]]
        lab = sc.lab
        keep = []
        for k in np.unique(lab[lab > 0]):
            Pk = sc.P[lab == k]
            if np.linalg.norm(np.median(Pk[:, :2], 0) - pb[:2]) < 0.06:
                keep.append(k)
        P = sc.P[np.isin(lab, keep)] if keep else np.zeros((0, 3))
        ents[o] = Entity(o, cls, P)
        log(f"  {o}: {len(P)} points from the depth cameras")
    sk = VSkills(env, max_steps, sc, ents, obs, log=log)
    m3 = k9d3d.Manip3D(sk, log=log)
    rec = None
    if record:
        import krecord
        from skills import Arm as _A
        rec = krecord.Recorder(env, f"k9d3d-{test}", seed, spec["language"], outdir=record)
        _A.frame_cb = rec.on_step
    track = dict(max_tilt=0.0, pour_over=False)
    if test == "pour":
        # DEV: watch the mug's opening during the episode (tilted past 90 deg with its opening over the bowl)
        from skills import Arm as _A2
        up_b = np.linalg.inv(env.env.sim.data._data.xmat[env.env.obj_body_id[subj]].reshape(3, 3)) @ np.array([0, 0, 1.0])
        bowl = spec["target"]
        prev = _A2.frame_cb

        def watch(arm_, o_):
            if prev:
                prev(arm_, o_)
            u = world_axis(env, subj, up_b)
            tilt = float(np.degrees(np.arccos(np.clip(u[2], -1, 1))))
            pm = env.env.sim.data.body_xpos[env.env.obj_body_id[subj]]
            pbw = env.env.sim.data.body_xpos[env.env.obj_body_id[bowl]]
            if tilt > track["max_tilt"]:
                track["max_tilt"] = tilt
            if tilt > 90 and np.linalg.norm(pm[:2] - pbw[:2]) < 0.10:
                track["pour_over"] = True
        _A2.frame_cb = watch
    t0 = time.time()
    err = None
    try:
        if test == "standup":
            m3.stand_up(subj)
        elif test == "laydown":
            m3.lay_down(subj)
        elif test == "pour":
            m3.pick(subj, mode="any")
            m3.pour_into(spec["target"])
            home = ents[subj].P[:, :2].mean(0)
            m3.place_oriented(home, "upright")
        elif test == "sidepick":
            m3.pick(subj, mode="side")
            T = ents[spec["target"]].P
            surf = float(np.percentile(T[:, 2], 60))
            m3.place_oriented(np.median(T[:, :2], 0), "upright", surf=surf)
        sk.arm.hold(20)
    except (SkillError, OutOfTime) as ex:
        err = f"{type(ex).__name__}: {ex}"
    except Done:
        pass
    except Exception as ex:
        err = f"crash: {type(ex).__name__}: {ex}"
        log(traceback.format_exc()[-1500:])
    # DEV: judge from the simulator
    a_w = world_axis(env, subj, ax_b)
    b_w = world_axis(env, subj, base_b)
    tilt_long = float(np.degrees(np.arccos(np.clip(abs(a_w[2]), -1, 1))))
    pz = float(env.env.sim.data.body_xpos[env.env.obj_body_id[subj]][2])
    hand = sk.arm.pos()
    dist_hand = float(np.linalg.norm(hand - env.env.sim.data.body_xpos[env.env.obj_body_id[subj]]))
    free = sk.arm.opening() > 0.03 or dist_hand > 0.12
    if test == "standup":
        ok = tilt_long < 15 and b_w[2] < 0 and free and err is None
        why = f"long axis {tilt_long:.0f} deg from vertical, base {'down' if b_w[2] < 0 else 'UP'}, let go {free}"
    elif test == "laydown":
        ok = tilt_long > 70 and free and err is None
        why = f"long axis {tilt_long:.0f} deg from vertical, let go {free}"
    elif test == "pour":
        up_now = world_axis(env, subj, np.linalg.inv(np.eye(3)) @ np.array([0, 0, 1.0]))
        ok = track["pour_over"] and free and err is None
        why = f"max tilt {track['max_tilt']:.0f} deg, tipped over the bowl {track['pour_over']}, let go {free}"
    else:
        try:
            on = bool(env.env._eval_predicate(["on", subj, spec["target"]]))
        except Exception as ex_:
            on = False
            log(f"  (check failed: {type(ex_).__name__} {ex_})")
        ok = on and tilt_long < 15 and free and err is None
        why = f"on the plate {on}, long axis {tilt_long:.0f} deg from vertical, let go {free}"
    res = dict(test=test, seed=seed, success=bool(ok), why=why, error=err, steps=sk.arm.t, secs=round(time.time() - t0, 1))
    log(f"RESULT {test} seed {seed}: {'OK' if ok else 'FAIL'} | {why}" + (f" | {err}" if err else "") + f" | {sk.arm.t} steps")
    if rec:
        rec.finish(ok, err or why)
        from skills import Arm as _A3
        _A3.frame_cb = None
    env.close()
    return res, lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", default="standup,laydown,pour,sidepick")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--record", default="")
    ap.add_argument("--out", default="/tmp/k9d3d_results.jsonl")
    a = ap.parse_args()
    for t in a.tests.split(","):
        for s in [int(x) for x in a.seeds.split(",")]:
            res, lines = run(t, s, record=a.record or None)
            with open(a.out, "a") as f:
                f.write(json.dumps(res) + "\n")


if __name__ == "__main__":
    main()
