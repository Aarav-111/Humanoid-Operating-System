"""DEVELOPMENT ONLY: oracle grounding from simulator state to test the vision skills. Never used in evaluation."""
import os, sys, time, json, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scipy.spatial import cKDTree
from libero.libero import benchmark, get_libero_path
from libero.libero.envs.env_wrapper import ControlEnv
import vscene
from vskills import VSkills, Entity
from skills import Geo, Done, OutOfTime, SkillError
from runner import goal_plan, MAX_STEPS, base_suite, WAIT_STEPS
from lpplan import words

def make_env(suite, i):
    import vpractice
    env, s, t = vpractice.make_env(suite, i)
    env.seed(4242 + i)
    return env, s, t

def oracle_entities(env, sc):
    geo = Geo(env)
    E = env.env
    names = list(E.objects_dict) + list(E.fixtures_dict)
    pts, lab = [], []
    for j, n in enumerate(names):
        P = geo.dense(n, 0.008)
        pts.append(P); lab.append(np.full(len(P), j))
    tree = cKDTree(np.concatenate(pts)); lab = np.concatenate(lab)
    d, ix = tree.query(sc.P, k=1)
    vl = np.where(d < 0.02, lab[ix], -1)
    ents = {}
    for j, n in enumerate(names):
        segs = [k for k in sc.segs if np.mean(vl[sc.lab == k] == j) > 0.5]
        if not segs:
            continue
        o = E.objects_dict.get(n) or E.fixtures_dict.get(n)
        ents[n] = Entity(n, words(type(o).__name__), sc.points(segs), segs=segs)
    return ents

def to_entity_plan(env, plan):
    E = env.env
    out = []
    for st in plan:
        st = list(st)
        for a in range(1, len(st)):
            so = E.object_sites_dict.get(st[a])
            if so is not None and getattr(so, "parent_name", None):
                st[a] = so.parent_name
        out.append(st)
    return out

def run(suite, i, k, plan=None, log=print, env=None):
    import perceive as pc
    own = env is None
    if own:
        env, s, t = make_env(suite, i)
    else:
        s = benchmark.get_benchmark_dict()[suite]()
    env.reset()                                   # DEV: a random setup (env seeded by the caller), not an official init
    pc.quiet_cameras(env)
    for _ in range(WAIT_STEPS): env.step([0]*6 + [-1])
    sim = env.env.sim
    obs = pc.render_obs(env)
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    ents = oracle_entities(env, sc)
    plan = plan or to_entity_plan(env, goal_plan(env))
    sk = VSkills(env, MAX_STEPS[base_suite(suite)], sc, ents, obs, log=log)
    res = dict(suite=suite, task=i, init=k, plan=plan, success=False, error=None)
    t0 = time.time()
    try:
        for st in plan:
            op, args = st[0], st[1:]
            log(f"  [t={sk.arm.t}] {op}{tuple(args)}")
            if op == "pick": sk.pick(args[0])
            elif op in ("place_on", "place_in"): sk.place(args[0], mode=op[6:])
            else: getattr(sk, op)(*args)
        sk.arm.hold(5)
        res["error"] = "plan finished, goal not met"
    except Done: res["success"] = True
    except OutOfTime: res["error"] = "out of steps"
    except SkillError as e: res["error"] = f"skill: {e}"
    except Exception as e:
        res["error"] = f"crash: {type(e).__name__}: {e}"; res["trace"] = traceback.format_exc()[-1500:]
    res["steps"] = sk.arm.t; res["secs"] = round(time.time() - t0, 1)
    if own: env.close()
    return res

if __name__ == "__main__":
    suite = sys.argv[1]; tasks = [int(x) for x in sys.argv[2].split(",")]; inits = [int(x) for x in sys.argv[3].split(",")]
    quiet = len(sys.argv) > 4
    for i in tasks:
        env, s, t = make_env(suite, i)
        for k in inits:
            r = run(suite, i, k, env=env, log=(lambda *a: None) if quiet else print)
            print(f"{suite}[{i}] init {k}: {'OK ' if r['success'] else 'FAIL'} steps {r['steps']} {r['secs']}s {r['error'] or ''}", flush=True)
            if r.get("trace"): print(r["trace"])
        env.close()
