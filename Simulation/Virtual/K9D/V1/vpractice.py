"""Practice look: before a task's trials, K9D looks once at a practice setup of that task (the simulator's own random
setup from the task file, NOT one of the 50 official test setups). Saves the segmented view and set-of-marks images."""
import os, sys, json, argparse
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from libero.libero import benchmark, get_libero_path
from libero.libero.envs import OffScreenRenderEnv
import vscene, vinspect
import perceive as pc

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "practice")
PRACTICE_SEED = 20261129


def make_env(suite, i, res=256, horizon=None):
    s = benchmark.get_benchmark_dict()[suite]()
    t = s.get_task(i)
    env = OffScreenRenderEnv(bddl_file_name=os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file),
                             camera_heights=res, camera_widths=res, camera_depths=True, **({"horizon": horizon} if horizon else {}))
    return env, s, t


def practice(suite, i):
    np.random.seed(PRACTICE_SEED + i)
    env, s, t = make_env(suite, i, horizon=20000)      # practice only: the arm may look around for long
    env.seed(PRACTICE_SEED + i)
    env.reset()
    pc.quiet_cameras(env)
    for _ in range(10):
        env.step([0, 0, 0, 0, 0, 0, -1])
    obs = pc.render_obs(env)
    sim = env.env.sim
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    key = f"{suite}-{i}"
    os.makedirs(OUT, exist_ok=True)
    np.savez_compressed(os.path.join(OUT, key + ".npz"), P=sc.P, C=sc.C, lab=sc.lab, table_z=sc.table_z,
                        blo=sc.bounds[0], bhi=sc.bounds[1])
    for vi in range(2):
        cv2.imwrite(os.path.join(OUT, f"{key}-v{vi}.png"), cv2.cvtColor(sc.som(vi, scale=3), cv2.COLOR_RGB2BGR))
    sheet = vinspect.inspect(env, sc, obs)
    if sheet is not None:
        cv2.imwrite(os.path.join(OUT, f"{key}-v2.png"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    meta = dict(key=key, instruction=env.language_instruction.strip(), table=sc.table_text(), nseg=len(sc.segs))
    json.dump(meta, open(os.path.join(OUT, key + ".json"), "w"))
    env.close()
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--suites", required=True)
    ap.add_argument("--tasks", default="0,1,2,3,4,5,6,7,8,9")
    a = ap.parse_args()
    for su in a.suites.split(","):
        for i in [int(x) for x in a.tasks.split(",")]:
            try:
                m = practice(su, i)
                print(m["key"], m["nseg"], m["instruction"], flush=True)
            except Exception as e:
                print(f"{su}-{i} FAILED {type(e).__name__}: {e}", flush=True)
