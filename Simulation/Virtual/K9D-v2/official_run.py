"""The official LIBERO-PRO run of K9D-v2, made robust for a long unattended run (10,000 episodes on a small machine).

Each task runs in its own process (official_eval.run_task: the official protocol, one env per task, episodes in order
on the task's own init states). Every episode's result is written the moment it is known (DIR/tasks/KEY.jsonl), so a
process that dies or hangs loses at most the episode it was in: the task is started again at its first unfinished
episode, in a fresh process (the init state of every episode comes from the benchmark's file, so where a task starts
again does not change what an episode is). An episode whose process dies twice is recorded as a failure (never as a
success) and the task goes on with the next episode.

  python official_run.py --plans PLANS.json --practice FIRST_FRAMES_DIR --out DIR [--workers 3] [--record]
         [--keys k1,k2] [--sets obj,pos,sem,task,env] [--suites ...] [--episodes 0-49] [--dev_seed N]

DIR/official_eval.jsonl   all episodes (one line each, written when a task is complete, in task order)
DIR/tasks/KEY.jsonl       the episodes of one task as they finish
DIR/episode_logs/KEY.log  what the policy did, step by step
DIR/videos/KEY/KEY-epNN.mp4  (with --record) every episode's video
DIR/progress.json         counts so far (for the hourly updates)
The last line of the output is OFFICIAL_RUN_DONE when every task is complete.
"""
import os, sys, json, time, argparse, subprocess, collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SETS = {"orig": "", "obj": "_object", "pos": "_swap", "sem": "_lan", "task": "_task", "env": "_env"}
PY = sys.executable


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def child(a):
    """One task, the given episodes, in this process."""
    import official_eval as oe
    eps = [int(x) for x in a.child_eps.split(",")]
    oe.run_task((a.child_suite, a.child_task, eps, a.plans, a.practice, a.dev_seed, False))


def read_done(path):
    rows = {}
    if os.path.exists(path):
        for line in open(path):
            try:
                r = json.loads(line)
                rows[int(r["episode"])] = r
            except Exception:
                pass
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plans", required=True)
    ap.add_argument("--practice", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--sets", default="obj,pos,sem,task,env")
    ap.add_argument("--suites", default="libero_goal,libero_spatial,libero_10,libero_object")
    ap.add_argument("--keys", default="", help="only these tasks (suite-task, comma separated)")
    ap.add_argument("--episodes", default="0-49")
    ap.add_argument("--dev_seed", type=int, default=None, help="DEVELOPMENT ONLY: random setups instead of the official init states")
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--task_timeout", type=float, default=float(os.environ.get("K9D_TASK_TIMEOUT", "7200")))
    ap.add_argument("--ep_timeout", type=float, default=float(os.environ.get("K9D_EP_TIMEOUT", "600")),
                    help="a process that writes no episode for this long is taken as hung")
    ap.add_argument("--child_suite"); ap.add_argument("--child_task", type=int); ap.add_argument("--child_eps")
    a = ap.parse_args()
    if a.child_suite:
        return child(a)

    D = os.path.abspath(a.out)
    for sub in ("tasks", "episode_logs", "videos"):
        os.makedirs(os.path.join(D, sub), exist_ok=True)
    lo, hi = [int(x) for x in a.episodes.split("-")]
    eps = list(range(lo, hi + 1))
    keys = []
    if a.keys:
        for k in a.keys.split(","):
            su, t = k.rsplit("-", 1)
            keys.append((su, int(t)))
    else:
        for i in range(10):                                  # round-robin over the cells: early counts are fair samples
            for st in a.sets.split(","):
                for su in a.suites.split(","):
                    keys.append((su + SETS[st], i))
    tries = collections.Counter()                            # (key, episode) -> processes that died in it
    running = {}                                             # key -> dict(p, started, last, eps)
    t0 = time.time()
    seen = {}

    def tfile(su, t):
        return os.path.join(D, "tasks", f"{su}-{t}.jsonl")

    def remaining(su, t):
        done = read_done(tfile(su, t))
        return [e for e in eps if e not in done]

    def progress():
        n = ok = 0
        cells = collections.defaultdict(lambda: [0, 0])
        tasks_done = 0
        for su, t in keys:
            done = read_done(tfile(su, t))
            n += len(done)
            s = sum(1 for r in done.values() if r.get("success"))
            ok += s
            cells[su][0] += s
            cells[su][1] += len(done)
            tasks_done += int(all(e in done for e in eps))
        P = dict(time=now(), episodes=n, of=len(keys) * len(eps), success=ok, rate=round(100.0 * ok / n, 2) if n else None,
                 tasks_done=tasks_done, tasks=len(keys), hours=round((time.time() - t0) / 3600, 2),
                 cells={k: dict(success=v[0], episodes=v[1]) for k, v in sorted(cells.items())})
        tmp = os.path.join(D, "progress.json.tmp")
        json.dump(P, open(tmp, "w"), indent=1)
        os.replace(tmp, os.path.join(D, "progress.json"))
        return P

    def start(su, t):
        tf = tfile(su, t)
        if os.path.exists(tf):
            # a process killed while writing leaves a broken last line: keep the whole lines only
            good = []
            for line in open(tf):
                try:
                    json.loads(line)
                    good.append(line if line.endswith("\n") else line + "\n")
                except Exception:
                    pass
            open(tf, "w").writelines(good)
        rem = remaining(su, t)
        if not rem:
            return
        key = f"{su}-{t}"
        env = dict(os.environ, K9D_EPISODE_JSONL=tfile(su, t), K9D_EPISODE_LOGS=os.path.join(D, "episode_logs"),
                   K9D_LOG_APPEND="1", OMP_NUM_THREADS="1")
        env.pop("OPENAI_API_KEY", None)                       # the plans are fixed before the run: no model is called
        if a.record:
            env["K9D_RECORD_DIR"] = os.path.join(D, "videos")
        else:
            env.pop("K9D_RECORD_DIR", None)
        cmd = [PY, os.path.abspath(__file__), "--plans", a.plans, "--practice", a.practice, "--out", D,
               "--child_suite", su, "--child_task", str(t), "--child_eps", ",".join(map(str, rem))]
        if a.dev_seed is not None:
            cmd += ["--dev_seed", str(a.dev_seed)]
        errf = open(os.path.join(D, "episode_logs", f"{key}.err"), "a")
        errf.write(f"\n[{now()}] start at episode {rem[0]} ({len(rem)} left)\n")
        errf.flush()
        p = subprocess.Popen(cmd, cwd=HERE, env=env, stdout=errf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        running[key] = dict(p=p, su=su, t=t, started=time.time(), last=time.time(), n=len(read_done(tfile(su, t))))
        save_children()
        print(f"[{now()}] start {key} at episode {rem[0]} ({len(rem)} left)", flush=True)

    def kill(info):
        import signal
        try:
            os.killpg(os.getpgid(info["p"].pid), signal.SIGKILL)
        except Exception:
            pass
        try:
            info["p"].wait(timeout=20)
        except Exception:
            pass

    def mark_failed(su, t, why):
        """The episode a process died in twice: a failure, recorded as such; the task goes on after it."""
        rem = remaining(su, t)
        if not rem:
            return
        e = rem[0]
        tries[(su, t, e)] += 1
        if tries[(su, t, e)] >= 2:
            with open(tfile(su, t), "a") as f:
                f.write(json.dumps(dict(suite=su, task=t, episode=e, success=False, init_state_index=e,
                                        error=f"process died twice in this episode ({why})", secs=None)) + "\n")
            print(f"[{now()}] {su}-{t} episode {e}: process died twice ({why}): recorded as a failure", flush=True)

    # children of an earlier instance of this run that outlived it (each child is its own process group, so a kill of
    # the runner does not reach them): stop them before anything is started again (two processes must never run the
    # same task)
    cfile = os.path.join(D, "children.json")
    import signal

    def stop_children(pids):
        for pid in pids:
            try:
                if "official_run.py" in open(f"/proc/{pid}/cmdline").read().replace("\0", " "):
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                    print(f"[{now()}] stopped a leftover task process {pid}", flush=True)
            except Exception:
                pass
    if os.path.exists(cfile):
        try:
            stop_children(json.load(open(cfile)))
        except Exception:
            pass

    def save_children():
        json.dump([i["p"].pid for i in running.values()], open(cfile, "w"))

    def on_term(signum, frame):
        stop_children([i["p"].pid for i in running.values()])
        sys.exit(1)
    signal.signal(signal.SIGTERM, on_term)

    queue = [k for k in keys if remaining(*k)]
    print(f"[{now()}] official run: {len(keys)} tasks x {len(eps)} episodes, {len(queue)} tasks not complete; "
          f"workers {a.workers}, record {a.record}, dev_seed {a.dev_seed}", flush=True)
    while queue or running:
        while queue and len(running) < a.workers:
            su, t = queue.pop(0)
            start(su, t)
        time.sleep(10)
        for key, info in list(running.items()):
            su, t = info["su"], info["t"]
            done = read_done(tfile(su, t))
            for e in sorted(done):
                if (key, e) not in seen:
                    seen[(key, e)] = 1
                    r = done[e]
                    print(f"[{now()}] {'OK  ' if r.get('success') else 'FAIL'} {key} ep {e}"
                          + ("" if r.get("success") else f" | {r.get('error')}"), flush=True)
            if len(done) != info["n"]:
                info["n"], info["last"] = len(done), time.time()
            rc = info["p"].poll()
            if rc is not None:
                del running[key]
                if remaining(su, t):
                    why = f"exit code {rc}"
                    print(f"[{now()}] {key}: process ended ({why}) with episodes left: starting it again", flush=True)
                    mark_failed(su, t, why)
                    queue.insert(0, (su, t))
            elif time.time() - info["last"] > a.ep_timeout or time.time() - info["started"] > a.task_timeout:
                why = "no episode for %.0f min" % ((time.time() - info["last"]) / 60)
                print(f"[{now()}] {key}: hung ({why}): stopping it and starting again", flush=True)
                kill(info)
                del running[key]
                mark_failed(su, t, why)
                queue.insert(0, (su, t))
        save_children()
        P = progress()
        if int(time.time() - t0) % 600 < 10:
            print(f"[{now()}] progress: {P['episodes']}/{P['of']} episodes, success {P['success']} "
                  f"({P['rate']}%), tasks complete {P['tasks_done']}/{P['tasks']}", flush=True)
    # everything complete: one file with all episodes, in task order
    allf = os.path.join(D, "official_eval.jsonl")
    with open(allf + ".tmp", "w") as f:
        for su, t in keys:
            done = read_done(tfile(su, t))
            for e in eps:
                f.write(json.dumps(done[e]) + "\n")
    os.replace(allf + ".tmp", allf)
    P = progress()
    print(f"[{now()}] complete: {P['episodes']} episodes, success {P['success']} ({P['rate']}%)", flush=True)
    print("OFFICIAL_RUN_DONE", flush=True)


if __name__ == "__main__":
    main()
