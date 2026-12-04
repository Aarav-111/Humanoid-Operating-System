"""DEVELOPMENT ONLY: run a set of tasks on several fresh random setups (development seeds, never the official init
states) with given settings and summarise. The simulator's record of the goal (devtruth) is logged.

  python exp.py NAME "K9D_BOWL_ZG=0.024 K9D_BOWL_TILT=20" 4101,4102,4103 libero_10_lan-3,libero_10_object-3

v2: every task runs in its own fresh process (at most K9D_DEV_WORKERS at once). A process that dies (the machine's
memory limit kills a simulator when too many run) or runs past K9D_DEV_TIMEOUT seconds is reported as LOST and run
once more, instead of the whole round waiting for it forever (multiprocessing.Pool loses such a task silently).
"""
import os, sys, re, time, json, collections, subprocess
os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def one(item):
    suite, task, seed, logdir, envs = item
    for kv in envs.split():
        k, v = kv.split("=", 1)
        os.environ[k] = v
    os.environ["K9D_EPISODE_LOGS"] = os.path.join(logdir, str(seed))
    os.makedirs(os.environ["K9D_EPISODE_LOGS"], exist_ok=True)
    import devtruth  # noqa: F401  (wraps the policy to log the simulator's record of the goal after each episode)
    import official_eval as oe
    r = oe.run_task((suite, task, [0], os.environ.get("K9D_PLANS", "plans_final.json"), os.environ.get("K9D_PRACTICE", os.path.join(oe.HERE, "practice")), seed, False))[0]
    r["seed"] = seed
    return r


def child(argv):
    suite, task, seed, logdir, envs, out = argv
    r = one((suite, int(task), int(seed), logdir, envs))
    r.pop("trace", None)
    tmp = out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(r, f)
    os.replace(tmp, out)


def main():
    name, envs, seeds, items = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    seeds = [int(s) for s in seeds.split(",")]
    items = items.split(",")
    logdir = f"/tmp/exp_{name}"
    os.makedirs(logdir, exist_ok=True)
    W = int(os.environ.get("K9D_DEV_WORKERS", "2"))
    TO = float(os.environ.get("K9D_DEV_TIMEOUT", "900"))
    queue = [(it.rsplit("-", 1)[0], int(it.rsplit("-", 1)[1]), s) for s in seeds for it in items]
    tries = collections.Counter()
    running = {}
    res = []
    t0 = time.time()
    while queue or running:
        while queue and len(running) < W:
            suite, task, seed = queue.pop(0)
            d = os.path.join(logdir, str(seed))
            os.makedirs(d, exist_ok=True)
            out = os.path.join(d, f"{suite}-{task}.result.json")
            if os.path.exists(out) and os.environ.get("K9D_DEV_RESUME", "0") == "1":
                # v2: resuming a round the watchdog restarted: an item already done is not run again
                try:
                    r = json.load(open(out))
                    res.append(r)
                    print(f"{'OK  ' if r['success'] else 'FAIL'} {suite}-{task} seed {seed}" + ("" if r["success"] else f" | {(r['error'] or '')[:70]}") + " (done before)", flush=True)
                    continue
                except Exception:
                    pass
            if os.path.exists(out):
                os.remove(out)
            err = open(os.path.join(d, f"{suite}-{task}.err"), "w")
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--one", suite, str(task), str(seed), logdir, envs, out],
                                 stdout=err, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=os.getcwd())
            running[p] = ((suite, task, seed), out, time.time(), err)
        for p in list(running):
            job, out, ts, err = running[p]
            rc = p.poll()
            if rc is None:
                if time.time() - ts > TO:
                    p.kill()
                    p.wait()
                    rc = "timeout"
                else:
                    continue
            del running[p]
            err.close()
            suite, task, seed = job
            if rc == 0 and os.path.exists(out):
                r = json.load(open(out))
                res.append(r)
                print(f"{'OK  ' if r['success'] else 'FAIL'} {suite}-{task} seed {seed}" + ("" if r["success"] else f" | {(r['error'] or '')[:70]}"), flush=True)
            else:
                tries[job] += 1
                why = "killed (memory limit?)" if rc in (-9, 137) else f"exit {rc}"
                if tries[job] < 2:
                    print(f"LOST {suite}-{task} seed {seed} ({why}): running it again", flush=True)
                    queue.append(job)
                else:
                    print(f"LOST {suite}-{task} seed {seed} ({why}): given up", flush=True)
        time.sleep(0.5)
    by = collections.defaultdict(lambda: [0, 0])
    for r in res:
        k = f"{r['suite']}-{r['task']}"
        by[k][0] += r["success"]; by[k][1] += 1
    tot = sum(v[0] for v in by.values()), sum(v[1] for v in by.values())
    summ = f"EXP {name} [{envs}]: {tot[0]}/{tot[1]} | " + " ".join(f"{k.replace('libero_', '')}={v[0]}/{v[1]}" for k, v in sorted(by.items())) + f" | {time.time() - t0:.0f}s"
    print(summ)
    with open("/tmp/exp_summary.txt", "a") as f:
        f.write(summ + "\n")
    json.dump(res, open(os.path.join(logdir, "results.json"), "w"), indent=0)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--one":
        child(sys.argv[2:])
    else:
        main()
