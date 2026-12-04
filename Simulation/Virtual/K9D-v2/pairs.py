"""DEVELOPMENT ONLY: run (task, development seed) pairs with given settings, each in its own process.
  python pairs.py NAME "K9D_X=1 K9D_Y=2" libero_spatial_task-1@8401,libero_spatial_swap-3@8401
"""
import os, sys, json, time, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
name, envs, pairs = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
W = int(os.environ.get("K9D_DEV_WORKERS", "3"))
logdir = f"/tmp/exp_{name}"
queue = []
for p in pairs:
    it, seed = p.split("@")
    suite, task = it.rsplit("-", 1)
    queue.append((suite, task, seed))
running = {}
res = []
t0 = time.time()
while queue or running:
    while queue and len(running) < W:
        suite, task, seed = queue.pop(0)
        d = os.path.join(logdir, seed)
        os.makedirs(d, exist_ok=True)
        out = os.path.join(d, f"{suite}-{task}.result.json")
        if os.path.exists(out):
            os.remove(out)
        err = open(os.path.join(d, f"{suite}-{task}.err"), "w")
        pr = subprocess.Popen([sys.executable, os.path.join(HERE, "exp.py"), "--one", suite, task, seed, logdir, envs, out],
                              stdout=err, stderr=subprocess.STDOUT, cwd=HERE)
        running[pr] = (suite, task, seed, out)
    time.sleep(1.0)
    for pr in list(running):
        if pr.poll() is None:
            continue
        suite, task, seed, out = running.pop(pr)
        try:
            r = json.load(open(out))
            ok, e = r.get("success"), r.get("error")
        except Exception:
            ok, e = None, "LOST"
        res.append((f"{suite}-{task}@{seed}", ok, e))
        print(("OK  " if ok else "FAIL"), f"{suite}-{task}@{seed}", "" if ok else f"| {e}", flush=True)
n = len(res)
k = sum(1 for r in res if r[1])
print(f"== {name}: {k}/{n} ({time.time() - t0:.0f} s) [{envs}]", flush=True)
