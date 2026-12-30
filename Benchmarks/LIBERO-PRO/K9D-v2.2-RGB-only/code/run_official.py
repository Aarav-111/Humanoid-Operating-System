#!/usr/bin/env python3
"""Full official LIBERO-PRO run of the locked colour-only K9D-v2: 200 tasks, episodes 0 to 49 in order, one process per task.

This runner lives OUTSIDE the locked code and changes nothing in it. It adds three things to the code's own official_run.py:
  - every episode is copied to the shared folder as soon as it is finished;
  - a task that was cut off (machine restart) goes on after its last finished episode without running a finished one again. What
    the robot measured in the earlier episodes is saved after every episode and given back, and the environment is reset once for every
    finished episode, so the episode that follows starts exactly as in an uncut run;
  - the first recorded result of an episode is the one that counts. Results are only ever added, never replaced.

  python run_official.py --part A --code /tmp/rgb/v31 --commit HASH --local /tmp/off/run --save SHARED/official-run-v31 [--workers 4]
"""
import argparse, collections, glob, hashlib, json, os, pickle, random, shutil, signal, subprocess, sys, time
ap = argparse.ArgumentParser()
ap.add_argument("--part", default="A"); ap.add_argument("--parts", default=None, help="json file: part -> list of tasks")
ap.add_argument("--code", required=True); ap.add_argument("--commit", required=True)
ap.add_argument("--plans", default="/tmp/off/plans_sealed/plans_official_rgb.json"); ap.add_argument("--ff", default="/tmp/off/ff")
ap.add_argument("--local", required=True); ap.add_argument("--save", required=True)
ap.add_argument("--workers", type=int, default=4); ap.add_argument("--episodes", default="0-49")
ap.add_argument("--ep_timeout", type=float, default=900)
ap.add_argument("--child", default=None)
a = ap.parse_args()
PLANS_SHA = "97b5071d3a66614da3fa7d684c6bb8beb7c1d3937303431f951869fe0ad1570f"
L, S = os.path.abspath(a.local), os.path.abspath(a.save)
lo, hi = map(int, a.episodes.split("-")); EPS = list(range(lo, hi + 1))
now = lambda: time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
rowf = lambda d, k: os.path.join(d, "tasks", k + ".jsonl")
statef = lambda d, k, e: os.path.join(d, "state", f"{k}.after{e:02d}.pkl")
SKIP = "ALREADY RUN: the first result is kept"


def rows(path):
    """episode -> its FIRST recorded row; broken last lines (cut off while writing) are left out"""
    r = {}
    if os.path.exists(path):
        for l in open(path):
            try:
                x = json.loads(l); r.setdefault(int(x["episode"]), x)
            except Exception:
                pass
    return r


def put(src, dst):
    for i in range(5):
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst + ".tmp"); os.replace(dst + ".tmp", dst); return
        except OSError:
            time.sleep(2)
    print(f"[{now()}] could not copy {src} to the shared folder (kept on this machine, tried again after the next episode)", flush=True)


def child(k):
    su, t = k.rsplit("-", 1)
    scratch = os.path.join(L, "scratch", f"{k}.{os.getpid()}.jsonl")
    os.environ.update(K9D_RGB_ONLY="1", K9D_EPISODE_JSONL=scratch, K9D_EPISODE_LOGS=os.path.join(L, "logs"), K9D_LOG_APPEND="1", OMP_NUM_THREADS="1")
    sys.path.insert(0, a.code); os.chdir(a.code)
    import official_eval as oe
    from skills import SkillError
    done0 = rows(rowf(L, k)); todo = [e for e in EPS if e not in done0]
    if not todo:
        return
    kept = [e for e in range(todo[0]) if os.path.exists(statef(L, k, e))]
    if done0 and not kept:
        print(f"[{now()}] {k}: NOTE: no saved measurements for the {len(done0)} finished episodes", flush=True)
    orig, st = oe.k9d_policy_rgb, dict(i=-1, given=False, nread=0)

    def forward():
        """new rows of the scratch file (written by the locked code) go to the task's file, local and shared"""
        ls = open(scratch).read().splitlines() if os.path.exists(scratch) else []
        new = [json.loads(l) for l in ls[st["nread"]:]]; st["nread"] = len(ls)
        new = [r for r in new if SKIP not in str(r.get("error")) and r["episode"] not in rows(rowf(L, k))]
        for r in new:
            r.update(commit=a.commit[:12], part=a.part, finished=now(), pid=os.getpid())
            with open(rowf(L, k), "a") as f:
                f.write(json.dumps(r) + "\n"); f.flush(); os.fsync(f.fileno())
        if new:
            put(rowf(L, k), rowf(S, k)); put(os.path.join(L, "logs", k + ".log"), os.path.join(S, "logs", k + ".log"))
            e = new[-1]["episode"]
            if os.path.exists(statef(L, k, e)):
                put(statef(L, k, e), statef(S, k, e))
            for d in (L, S):
                for f in glob.glob(os.path.join(d, "state", k + ".after*.pkl")):
                    if int(f[-6:-4]) < e - 1:
                        os.remove(f)

    def policy(env, obs, plan, max_steps, log, ffdir, key, holder):
        forward()
        st["i"] += 1; e = EPS[st["i"]]
        if e in done0 and e < todo[0]:
            raise SkillError(SKIP)
        if e in done0:                                  # (a gap can't happen in an uncut order; never run an episode twice)
            raise SkillError(SKIP)
        if not st["given"]:
            st["given"] = True
            if kept:
                holder.update(pickle.load(open(statef(L, k, kept[-1]), "rb")))
                log(f"  (runner: went on after a cut: what was measured up to episode {kept[-1]} given back)")
        try:
            return orig(env, obs, plan, max_steps, log, ffdir, key, holder)
        finally:
            f = statef(L, k, e)
            with open(f + ".tmp", "wb") as g:
                pickle.dump(dict(holder), g)
            os.replace(f + ".tmp", f)
    oe.k9d_policy_rgb = policy
    oe.run_task((su, int(t), EPS, a.plans, a.ff, None, False))
    forward()


for d in ("tasks", "logs", "state", "scratch"):
    os.makedirs(os.path.join(L, d), exist_ok=True)
if a.child:
    child(a.child); sys.exit(0)

# ---- checks before anything runs
sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
git = lambda *c: subprocess.run(["git", "-C", a.code, *c], capture_output=True, text=True).stdout.strip()
assert git("rev-parse", "HEAD") == git("rev-parse", a.commit + "^{commit}"), "the code is not at the locked commit"
assert not git("status", "--porcelain", "--untracked-files=no"), "the code tree was changed"
extra = [f for f in git("ls-files", "--others", "--exclude-standard").splitlines() if f.endswith(".py")]
assert not extra, f"python files that are not in the commit: {extra}"
assert sha(a.plans) == PLANS_SHA, "not the sealed plans"
K9 = "/mnt/project-files/k9d-rgb/"


def check_list(lst, base, want=lambda f: True):
    """every file of a sha256 list as it should be in base; returns how many were checked"""
    n = 0
    for l in open(lst):
        h, f = l.split(None, 1); f = f.strip().lstrip("*"); f = f[2:] if f.startswith("./") else f
        if want(f):
            assert sha(os.path.join(base, f)) == h, f"not the right file: {os.path.join(base, f)}"
            n += 1
    return n


import yaml
_b = yaml.safe_load(open(os.path.join(os.environ["LIBERO_CONFIG_PATH"], "config.yaml")))["benchmark_root"]
TASKF = lambda f: f.startswith(("bddl_files/", "init_files/")) and f.endswith((".bddl", ".pruned_init", ".init"))
checked = (check_list(K9 + "official-ff/ff_all_SHA256SUMS.txt", a.ff, lambda f: not f.endswith(".png")),      # (the pictures' files get a note from the file store; not read here)
           check_list(K9 + "libero-pro-tasks/SHA256SUMS", _b, TASKF), check_list(K9 + "env-suites/env_tasks_SHA256SUMS.txt", _b, TASKF))
print(f"[{now()}] files as listed: first frames {checked[0]}, task files {checked[1]}, environment task files {checked[2]}", flush=True)
bad = [v for v in os.environ if v.startswith("K9D_") and v not in ("K9D_RGB_ONLY",)]
assert not bad, f"settings in the environment: {bad}"
parts = json.load(open(a.parts or os.path.join(S, "PARTS.json")))
KEYS = parts[a.part]
os.environ["K9D_RGB_ONLY"] = "1"
for v in ("PYTHONPATH", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(v, None)
for d in ("tasks", "logs", "state"):
    os.makedirs(os.path.join(S, d), exist_ok=True)
for k in KEYS:                                          # a new machine: what is in the shared folder comes back first
    if len(rows(rowf(S, k))) > len(rows(rowf(L, k))):
        shutil.copyfile(rowf(S, k), rowf(L, k))
        if os.path.exists(os.path.join(S, "logs", k + ".log")):
            shutil.copyfile(os.path.join(S, "logs", k + ".log"), os.path.join(L, "logs", k + ".log"))
        for f in glob.glob(os.path.join(S, "state", k + ".after*.pkl")):
            shutil.copyfile(f, os.path.join(L, "state", os.path.basename(f)))
left = lambda k: [e for e in EPS if e not in rows(rowf(L, k))]
queue = [k for k in KEYS if left(k)]
queue.sort(key=lambda k: len(left(k)) == len(EPS))      # tasks already begun first, the rest in the part's own order
run, died = {}, collections.Counter()


def say(s):
    print(f"[{now()}] {s}", flush=True)


def start(k):
    err = open(os.path.join(L, "logs", k + ".err"), "a")
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), *sys.argv[1:], "--child", k], cwd=a.code, stdout=err, stderr=err,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    run[k] = dict(p=p, n=len(rows(rowf(L, k))), last=time.time())
    say(f"start {k} at episode {left(k)[0]}")


def stop(*_):
    for r in run.values():
        try: os.killpg(r["p"].pid, signal.SIGKILL)
        except Exception: pass
    sys.exit(1)


signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
say(f"part {a.part}: {len(KEYS)} tasks x {len(EPS)} episodes, {len(queue)} tasks not complete, commit {a.commit}, workers {a.workers}")
while queue or run:
    while queue and len(run) < a.workers:
        start(queue.pop(0))
    time.sleep(5)
    for k, r in list(run.items()):
        d = rows(rowf(L, k))
        if len(d) != r["n"]:
            r["n"], r["last"] = len(d), time.time()
        hung = time.time() - r["last"] > a.ep_timeout
        if r["p"].poll() is None and not hung:
            continue
        if hung:
            try: os.killpg(r["p"].pid, signal.SIGKILL)
            except Exception: pass
            r["p"].wait()
        del run[k]
        rem = left(k)
        if rem:
            why = "hung" if hung else f"exit code {r['p'].returncode}"
            died[(k, rem[0])] += 1
            say(f"{k}: process ended ({why}) in episode {rem[0]}")
            if died[(k, rem[0])] >= 2:                  # a failure, never left out
                su, t = k.rsplit("-", 1)
                with open(rowf(L, k), "a") as f:
                    f.write(json.dumps(dict(suite=su, task=int(t), episode=rem[0], success=False, init_state_index=rem[0], error=f"process died twice in this episode ({why})",
                                            secs=None, commit=a.commit[:12], part=a.part, finished=now())) + "\n")
                put(rowf(L, k), rowf(S, k)); rem = rem[1:]
            if rem:
                queue.insert(0, k)
        else:
            put(rowf(L, k), rowf(S, k)); put(os.path.join(L, "logs", k + ".log"), os.path.join(S, "logs", k + ".log"))
            put(os.path.join(L, "logs", k + ".err"), os.path.join(S, "logs", k + ".err"))
            say(f"{k} complete")
    n = sum(len(rows(rowf(L, k))) for k in KEYS)
    json.dump(dict(time=now(), part=a.part, episodes=n, of=len(KEYS) * len(EPS), tasks_complete=sum(not left(k) for k in KEYS), tasks=len(KEYS), running=sorted(run)),
              open(os.path.join(L, "progress.json"), "w"))
    if int(time.time()) % 300 < 6:
        put(os.path.join(L, "progress.json"), os.path.join(S, f"progress_{a.part}.json"))
if os.path.exists(os.path.join(L, "progress.json")):        # (not there when nothing was left to do)
    put(os.path.join(L, "progress.json"), os.path.join(S, f"progress_{a.part}.json"))
say(f"PART {a.part} DONE")
