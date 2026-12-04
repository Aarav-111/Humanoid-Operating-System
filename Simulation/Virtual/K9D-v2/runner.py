"""Run K9D plans in the real LIBERO / LIBERO-Pro simulator and judge with the benchmark's own success check."""
import os, sys, time, json, traceback
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skills import Skills, Done, OutOfTime, SkillError

from libero.libero import benchmark, get_libero_path
from libero.libero.envs.env_wrapper import ControlEnv

MAX_STEPS = {"libero_goal": 300, "libero_spatial": 220, "libero_10": 520, "libero_object": 280}
WAIT_STEPS = 10                     # same settle wait as the official OpenVLA / LIBERO-Pro eval script
_BD = None


def suite_obj(name):
    global _BD
    if _BD is None:
        _BD = benchmark.get_benchmark_dict()
    return _BD[name]()


def base_suite(name):
    for b in MAX_STEPS:
        if name.startswith(b):
            return b
    raise KeyError(name)


def make_env(suite, i):
    s = suite_obj(suite)
    t = s.get_task(i)
    path = os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file)
    env = ControlEnv(bddl_file_name=path, has_renderer=False, has_offscreen_renderer=False, use_camera_obs=False, ignore_done=True)
    return env, s, t


def goal_plan(env):
    """Reference plan from the BDDL goal (only to develop and test the skills; the evaluation uses gpt-6-luna's plans)."""
    goal = env.env.parsed_problem["goal_state"]
    steps, closes = [], []
    for g in goal:
        op = g[0].lower()
        if op == "open":
            steps.append(["open", g[1]])
        elif op == "close":
            closes.append(["close", g[1]])
        elif op == "turnon":
            steps.append(["turn_on", g[1]])
        elif op == "turnoff":
            steps.append(["turn_off", g[1]])
    E = env.env
    for g in goal:
        op = g[0].lower()
        if op in ("on", "in"):
            kind = type(E.objects_dict.get(g[1])).__name__.lower()
            so = E.object_sites_dict.get(g[2])
            if op == "in" and so is not None and getattr(so, "joints", None) and not E.object_states_dict[g[2]].is_open():
                steps.append(["open", g[2]])
            if op == "on" and "plate" in kind and so is not None and type(so).__name__ == "TargetZone":
                steps.append(["push", g[1], g[2]])
            else:
                steps += [["pick", g[1]], ["place_" + op, g[2]]]
    return steps + closes


def execute(sk, plan, log=print):
    for j, st in enumerate(plan):
        op, args = st[0], st[1:]
        log(f"    [t={sk.arm.t}] {op}({', '.join(args)})")
        if op == "open" and args:
            # anything that will be picked later and lies under where this drawer opens is moved aside first
            later = [x[1] for x in plan[j + 1:] if x[0] in ("pick", "push") and len(x) > 1]
            for o in dict.fromkeys(later):
                try:
                    blocked = sk.under_sweep(o, args[0])
                except Exception:
                    blocked = False
                if blocked:
                    log(f"    [t={sk.arm.t}] {o} lies under {args[0]} once open: moving it aside first")
                    sk.drag_aside(o, sk.drawer_sweep(args[0]))
        if op == "pick":
            nxt = plan[j + 1] if j + 1 < len(plan) else None
            side = sk.enclosure(nxt[1]) if nxt and nxt[0] == "place_in" and len(nxt) > 1 else None
            sk.pick(args[0], insert_side=side)
        elif op in ("place_on", "place_in"):
            same = [q for q, x in enumerate(plan) if x[0] == op and len(x) > 1 and x[1] == args[0]]
            sk.place(args[0], mode=op.split("_")[1], slot=(same.index(j), len(same)) if len(same) > 1 else None)
        elif hasattr(sk, op):
            getattr(sk, op)(*args)
        else:
            raise SkillError(f"unknown step {op}")
    # plan finished: keep still so a just-satisfied goal can register
    sk.arm.hold(5)


def run_episode(suite, i, k, plan=None, env=None, log=print):
    own = env is None
    if own:
        env, s, t = make_env(suite, i)
    else:
        s = suite_obj(suite)
    inits = s.get_task_init_states(i)
    env.reset()
    env.set_init_state(inits[k % len(inits)])
    for _ in range(WAIT_STEPS):
        env.step([0, 0, 0, 0, 0, 0, -1])
    plan = plan if plan is not None else goal_plan(env)
    sk = Skills(env, MAX_STEPS[base_suite(suite)], log=log)
    res = dict(suite=suite, task=i, init=k, plan=plan, success=False, steps=0, error=None)
    t0 = time.time()
    try:
        execute(sk, plan, log)
        res["error"] = "plan finished, goal not met"
    except Done:
        res["success"] = True
    except OutOfTime:
        res["error"] = "out of steps"
    except SkillError as e:
        res["error"] = f"skill: {e}"
    except Exception as e:
        res["error"] = f"crash: {type(e).__name__}: {e}"
        res["trace"] = traceback.format_exc()[-800:]
    res["steps"] = sk.arm.t
    res["secs"] = round(time.time() - t0, 1)
    try:   # MuJoCo blew up and reset itself during the episode (a defect of that init state / scene)
        import mujoco
        dd = env.env.sim.data._data
        res["sim_unstable"] = bool(dd.warning[mujoco.mjtWarning.mjWARN_BADQACC].number > 0)
    except Exception:
        pass
    if own:
        env.close()
    return res
