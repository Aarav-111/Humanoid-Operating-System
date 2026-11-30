"""DEVELOPMENT ONLY: which simulator objects the planner's marks really are (rebuilds the practice setup)."""
import os, sys, json
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vpractice, vscene
from vdev import oracle_entities

def check(key, plan):
    suite, i = key.rsplit("-", 1); i = int(i)
    np.random.seed(vpractice.PRACTICE_SEED + i)
    env, s, t = vpractice.make_env(suite, i)
    env.seed(vpractice.PRACTICE_SEED + i); env.reset()
    for _ in range(10): obs, _, _, _ = env.step([0]*6 + [-1])
    sim = env.env.sim
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    Z = np.load(os.path.join(vpractice.OUT, key + ".npz"))
    same = len(Z["P"]) == len(sc.P) and np.allclose(Z["P"], sc.P)
    gt = oracle_entities(env, sc)
    seg2obj = {k: n for n, e in gt.items() for k in e.segs}
    goal = env.env.parsed_problem["goal_state"]
    env.close()
    return same, {E: (e["kind"], sorted({seg2obj.get(m, "?") for m in e["marks"]})) for E, e in plan["entities"].items()}, goal

if __name__ == "__main__":
    plans = json.load(open(sys.argv[1]))
    for key in (sys.argv[2].split(",") if len(sys.argv) > 2 else plans):
        same, ents, goal = check(key, plans[key])
        print(key, "replay-identical" if same else "REPLAY DIFFERS", ents, "| goal", goal, "| steps", plans[key]["steps"])
