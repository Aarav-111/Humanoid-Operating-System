"""DEVELOPMENT test round: a handful of tasks on fresh random setups (NOT the official test setups), 2 at a time."""
import os, sys, json, time
os.environ.setdefault("MUJOCO_GL", "egl")
import multiprocessing as mp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official_eval as oe

def one(item):
    suite, task, seed, logdir = item
    os.environ["K9D_EPISODE_LOGS"] = logdir
    return oe.run_task((suite, task, [0], os.environ.get("K9D_PLANS", "plans_vote.json"), os.path.join(oe.HERE, "practice"), seed, False))[0]

if __name__ == "__main__":
    seed = int(sys.argv[1]); items = sys.argv[2].split(",")
    logdir = f"/tmp/devlogs_{seed}"; os.makedirs(logdir, exist_ok=True)
    jobs = [(it.rsplit("-", 1)[0], int(it.rsplit("-", 1)[1]), seed, logdir) for it in items]
    t0 = time.time(); ok = 0
    with mp.Pool(2, maxtasksperchild=1) as pool:
        for r in pool.imap(one, jobs):
            ok += r["success"]
            print(f"{'OK  ' if r['success'] else 'FAIL'} {r['suite']}-{r['task']}: {r['instruction'][:62]}" + ("" if r["success"] else f" | {r['error'][:60]}"), flush=True)
    print(f"{ok}/{len(jobs)} in {time.time() - t0:.0f}s (logs in {logdir})")
