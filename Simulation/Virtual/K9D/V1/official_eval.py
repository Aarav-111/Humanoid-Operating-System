"""LIBERO-PRO evaluation exactly as in the official protocol (LIBERO-PRO README + openvla-oft run_libero_eval.py):
OffScreenRenderEnv per task with 256x256 cameras, env.seed(0), 50 trials per task on the task's own init states
(episode k uses init state k, in order, in the same env), 10 waiting steps with the dummy action [0,0,0,0,0,0,-1],
then at most TASK_MAX_STEPS policy steps; success = the env's done flag. The only change to the env: the cameras
also return depth (camera_depths=True). The policy is K9D-V (cameras + depth + own joints + instruction)."""
import os, sys, json, time, argparse, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np
import multiprocessing as mp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TASK_MAX_STEPS = {"libero_goal": 300, "libero_spatial": 220, "libero_10": 520, "libero_object": 280}
NUM_STEPS_WAIT = 10
NUM_TRIALS = 50
DUMMY = [0, 0, 0, 0, 0, 0, -1]
SETS = {"orig": "", "obj": "_object", "pos": "_swap", "sem": "_lan", "task": "_task", "env": "_env"}


def base_suite(name):
    for b in TASK_MAX_STEPS:
        if name.startswith(b):
            return b
    raise KeyError(name)


def _place_watched(sk, log, do):
    """Put the held thing down; if it slips out of the fingers on the way, find it, pick it up once more, go on."""
    from skills import Slipped
    hname = sk.held["name"] if sk.held else None
    try:
        return do()
    except Slipped:
        if not hname:
            raise
        log(f"  {hname} slipped out of the hand on the way: finding it and picking it up again")
        sk.held = None
        sk.arm.tilt = 0.0
        sk.arm.set_grip(False, 4)
        cur = sk.arm.pos()
        sk.arm.goto(cur + np.array([0, 0, 0.04]), tol=0.02, max_n=10, rtol=0.4)
        sk.refresh(moved=(hname,))
        if hasattr(sk, "find_again"):
            sk.find_again(hname)
        sk.pick(hname)
        return do()


def vexec(sk, steps, log):
    from skills import SkillError
    for st in steps:                     # holders with compartments: a look from above first, while the hand is empty
        if st[0] == "place_in" and len(st) > 1 and "compartment" in sk.ent[st[1]].kind.lower() and hasattr(sk, "survey"):
            sk.survey(st[1])
            break
    skip = set()
    for j, st in enumerate(steps):
        op, args = st[0], st[1:]
        if j in skip:
            continue
        log(f"  [t={sk.arm.t}] {op}({', '.join(args)})")
        nxt = steps[j + 1] if j + 1 < len(steps) else None
        if (op == "pick" and nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 and nxt[1] in sk.ent
                and sk.ent[nxt[1]].kind.lower() == "microwave" and hasattr(sk, "microwave_put")):
            doors = [a for st2 in steps for a in st2[1:] if a in sk.ent and "door" in sk.ent[a].kind.lower()]
            log(f"  [t={sk.arm.t}] {nxt[0]}({nxt[1]}) together with the pick: in through the microwave's opening")
            try:
                sk.microwave_put(args[0], nxt[1], doors[0] if doors else None)
                sk._micro_in = getattr(sk, "_micro_in", 0) + 1
            except SkillError as ex:
                if not getattr(sk, "_micro_in", 0):
                    raise
                log(f"  {args[0]}: {ex}; one thing is in already, going on with the plan")
            skip.add(j + 1)
            continue
        if (op in ("close", "open") and args and args[0] in sk.ent and "microwave" in sk.ent[args[0]].kind.lower()
                and op == "close" and hasattr(sk, "microwave_close")):
            mws = [a for st2 in steps for a in st2[1:] if a in sk.ent and sk.ent[a].kind.lower() == "microwave"]
            sk.microwave_close(args[0], mws[0] if mws else None)
            continue
        if (op == "pick" and nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 and nxt[1] in sk.ent
                and "rack" in sk.ent[nxt[1]].kind.lower() and hasattr(sk, "rack_place")):
            log(f"  [t={sk.arm.t}] {nxt[0]}({nxt[1]}) together with the pick: laid on the rack's shelf")
            sk.rack_place(args[0], nxt[1])
            skip.add(j + 1)
            continue
        if (op == "pick" and nxt and nxt[0] == "place_next_to" and len(nxt) > 2 and "plate" in sk.ent[args[0]].kind.lower()
                and hasattr(sk, "slide_to")):
            # a plate moved next to something on the same table: slide it there (lifting a plate by its rim is the
            # riskier way)
            log(f"  [t={sk.arm.t}] place_next_to({nxt[1]}, {nxt[2]}) together with the pick: the plate is slid there")
            if (sk.drag_to if os.environ.get("K9D_PLATE_MOVE", "slide") == "drag" else sk.slide_to)(args[0], nxt[1], nxt[2]):
                skip.add(j + 1)
                continue
        if op == "pick":
            sk.next_target = nxt[1] if nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 else None
            side = sk.enclosure(nxt[1]) if nxt and nxt[0] == "place_in" and hasattr(sk, "enclosure") else None
            sk.pick(args[0], insert_side=side)
        elif op in ("place_on", "place_in"):
            same = [q for q, x in enumerate(steps) if x[0] == op and len(x) > 1 and x[1] == args[0]]
            _place_watched(sk, log, lambda: sk.place(args[0], mode=op[6:], slot=(same.index(j), len(same)) if len(same) > 1 else None))
        elif op == "place_next_to":
            _place_watched(sk, log, lambda: sk.place(args[0], mode="on", rel=args[1]))
        elif op == "push":
            mover = (sk.drag_to if os.environ.get("K9D_PLATE_MOVE", "slide") == "drag" else sk.slide_to) if hasattr(sk, "drag_to") else None
            if not ("plate" in sk.ent[args[0]].kind.lower() and mover and mover(args[0], args[1], args[2])):
                sk.pick(args[0])
                sk.place(args[1], mode="on", rel=args[2])
        elif op in ("open", "close", "turn_on", "turn_off") and hasattr(sk, op):
            if op == "open":
                # anything to be picked later that lies under where this drawer slides out is moved aside first
                for x in dict.fromkeys(st2[1] for st2 in steps[j + 1:] if st2[0] in ("pick", "push") and len(st2) > 1):
                    if sk.sweep_blocked(args[0], x):
                        sk.set_aside(x, args[0])
            getattr(sk, op)(args[0])
        else:
            raise SkillError(f"unknown step {op}")
    # the plan is done but the episode goes on: look whether the last thing put down really is where it should be,
    # and if the cameras see it is not, do that pick and place once more (time permitting)
    last = next((j for j in range(len(steps) - 1, -1, -1) if steps[j][0] in ("place_on", "place_in")), None)
    if (last is not None and last > 0 and steps[last - 1][0] == "pick" and last == len(steps) - 1
            and hasattr(sk, "placed_ok") and sk.arm.max_steps - sk.arm.t > 110):
        obj, tgt, mode = steps[last - 1][1], steps[last][1], steps[last][0][6:]
        sk.arm.hold(12)                        # first let it settle (a goal that is just met can register)
        if obj in sk.ent and tgt in sk.ent and not sk.placed_ok(obj, tgt, mode):
            log(f"  [t={sk.arm.t}] {obj} is not {mode} {tgt}: once more")
            sk.pick(obj)
            sk.place(tgt, mode=mode)


def k9d_policy(env, obs, plan, refs, max_steps, log):
    """Everything the policy uses: obs (camera images + depth), the robot's own state, the instruction's plan."""
    import vscene, vground
    from vskills import VSkills
    sim = env.env.sim
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    ents = vground.transfer(refs, sc, log=log)
    ents = vground.fix_parts(ents, plan["steps"], sc, refs, log=log)
    from skills import SkillError
    for st in plan["steps"]:
        for a in st[1:]:
            if a not in ("left", "right", "front", "back") and a not in ents:
                raise SkillError(f"entity {a} not found")
    sk = VSkills(env, max_steps, sc, ents, obs, log=log)
    sk.instruction = env.language_instruction       # the task's own words (for "back", "left", ... within an object)
    try:
        vexec(sk, plan["steps"], log)
        sk.arm.hold(15)                 # keep still: a goal that is just met can register
    finally:
        log(f"  steps used {sk.arm.t}")


def run_task(job):
    suite, task, episodes, plans_file, practice_dir, dev_seed, verbose = job
    from libero.libero import benchmark, get_libero_path
    from libero.libero.envs import OffScreenRenderEnv
    from skills import Done, OutOfTime, SkillError
    import vground
    logdir = os.environ.get("K9D_EPISODE_LOGS")
    lf = open(os.path.join(logdir, f"{suite}-{task}.log"), "w") if logdir else None

    def log(*a):
        if verbose:
            print(*a)
        if lf:
            lf.write(" ".join(str(x) for x in a) + "\n")
    out = []
    s = benchmark.get_benchmark_dict()[suite]()
    t = s.get_task(task)
    bddl = os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file)
    env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=256, camera_widths=256, camera_depths=True)
    env.seed(0 if dev_seed is None else dev_seed)
    import perceive as pc
    pc.quiet_cameras(env)                  # compute only: the policy renders the same cameras when it looks
    inits = s.get_task_init_states(task)
    key = f"{suite}-{task}"
    plans = json.load(open(plans_file)) if plans_file else {}
    plan = plans.get(key)
    refs = vground.reference(os.path.join(practice_dir, key + ".npz"), plan) if plan else None
    max_steps = TASK_MAX_STEPS[base_suite(suite)]
    for ep in episodes:
        env.reset()
        obs = env.set_init_state(inits[ep]) if dev_seed is None else env.env._get_observations()
        for _ in range(NUM_STEPS_WAIT):
            obs, reward, done, info = env.step(DUMMY)
        obs = pc.render_obs(env)            # what the cameras see at the first policy step
        res = dict(suite=suite, task=task, episode=ep, success=False, error=None, instruction=env.language_instruction,
                   init_state_index=ep if dev_seed is None else None)
        log(f"=== {key} episode {ep} | {env.language_instruction}")
        t0 = time.time()
        if plan is None:
            res["error"] = "no plan"
        else:
            try:
                k9d_policy(env, obs, plan, refs, max_steps, log)
                res["error"] = "plan finished, goal not met"
            except Done:
                res["success"] = True
            except OutOfTime:
                res["error"] = "out of steps"
            except SkillError as e:
                res["error"] = f"skill: {e}"
            except Exception as e:
                res["error"] = f"crash: {type(e).__name__}: {e}"
                res["trace"] = traceback.format_exc()[-1200:]
        res["secs"] = round(time.time() - t0, 1)
        log(f"{key} ep {ep}: {'OK' if res['success'] else 'FAIL'} {res['error'] or ''} (policy steps used: see above, {res['secs']} s)")
        if lf:
            lf.flush()
        out.append(res)
    env.close()
    if lf:
        lf.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="obj,pos,sem,task,env")
    ap.add_argument("--suites", default="libero_goal,libero_spatial,libero_10,libero_object")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--episodes", default=f"0-{NUM_TRIALS - 1}")
    ap.add_argument("--plans", required=True)
    ap.add_argument("--practice", default=os.path.join(HERE, "practice"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--dev_seed", type=int, default=None, help="DEVELOPMENT: random setups from this seed instead of the official init states")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    lo, hi = [int(x) for x in a.episodes.split("-")]
    eps = list(range(lo, hi + 1))
    done_keys = set()
    if os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line)
            done_keys.add((r["suite"], r["task"], r["episode"]))
    jobs = []
    for i in ([int(x) for x in a.tasks.split(",")] if a.tasks else range(10)):      # round-robin over the cells
        for st in a.sets.split(","):
            for su in a.suites.split(","):
                name = su + SETS[st]
                done_here = [e for e in eps if (name, i, e) in done_keys]
                if len(done_here) == len(eps):
                    continue
                # a task's episodes always run in order in one env (the env's random state follows the sequence)
                jobs.append((name, i, eps, a.plans, a.practice, a.dev_seed, a.v))
                for e in done_here:
                    done_keys.discard((name, i, e))
    if os.path.exists(a.out):
        redo = {(j[0], j[1]) for j in jobs}
        keep = [l for l in open(a.out) if (json.loads(l)["suite"], json.loads(l)["task"]) not in redo]
        open(a.out, "w").writelines(keep)
    t0 = time.time()
    n = 0
    with open(a.out, "a") as f:
        it = map(run_task, jobs) if a.workers <= 1 else mp.Pool(a.workers, maxtasksperchild=1).imap_unordered(run_task, jobs)
        for res in it:
            for r in res:
                r.pop("trace", None) if not a.v else None
                f.write(json.dumps(r) + "\n")
            f.flush()
            n += 1
            ok = sum(r["success"] for r in res)
            print(f"[{time.time() - t0:6.0f}s] {n}/{len(jobs)} {res[0]['suite']}[{res[0]['task']}] {ok}/{len(res)}"
                  + ("" if ok == len(res) else f"  e.g. {next(r['error'] for r in res if not r['success'])}"), flush=True)


if __name__ == "__main__":
    main()
