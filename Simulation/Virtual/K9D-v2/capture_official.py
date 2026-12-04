"""Rule 1 of the official run: the planner sees only the first camera frame of each task's first episode.

For every task this runs the official protocol up to the first policy step of episode 0 (official init state 0, the
10 waiting steps) on exactly the code path of the real run, saves what the cameras see then (official_eval capture
mode, K9D_FIRST_FRAME_DIR) and stops. Nothing is executed. The real run checks at that episode that its first frame is
the saved one ("first frame is the frame the planner saw", in every task's log).

  python capture_official.py OUT_DIR [--keys k1,k2] [--workers 3]
"""
import os, sys, json, time, subprocess, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
SETS = ["_object", "_swap", "_lan", "_task", "_env"]
SUITES = ["libero_goal", "libero_spatial", "libero_10", "libero_object"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--keys", default="")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    keys = a.keys.split(",") if a.keys else [f"{su}{st}-{i}" for i in range(10) for st in SETS for su in SUITES]
    env = dict(os.environ, K9D_FIRST_FRAME_DIR=out, OMP_NUM_THREADS="1")
    env.pop("OPENAI_API_KEY", None)
    env.pop("K9D_DEV_FF_TRUTH", None)          # (development only: the simulator's record; never in the official run)
    todo = [k for k in keys if not os.path.exists(os.path.join(out, k + ".npz"))]
    print(f"[{time.strftime('%H:%M:%S')}] capturing {len(todo)} of {len(keys)} first frames into {out}", flush=True)
    running = {}
    tries = {}
    while todo or running:
        while todo and len(running) < a.workers:
            k = todo.pop(0)
            su, t = k.rsplit("-", 1)
            code = ("import official_eval as oe; "
                    f"r = oe.run_task(({su!r}, {int(t)}, [0], '', {out!r}, None, False)); "
                    "import json; print('CAPTURED', json.dumps(r[0]))")
            logf = open(os.path.join(out, k + ".capture.log"), "w")
            running[k] = (subprocess.Popen([sys.executable, "-c", code], cwd=HERE, env=env, stdout=logf,
                                           stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL), time.time(), 0)
        time.sleep(2)
        for k, (p, t0, n) in list(running.items()):
            rc = p.poll()
            if rc is None and time.time() - t0 < 600:
                continue
            if rc is None:
                p.kill()
            del running[k]
            ok = os.path.exists(os.path.join(out, k + ".npz"))
            print(f"[{time.strftime('%H:%M:%S')}] {'saved ' if ok else 'FAILED'} {k}", flush=True)
            tries[k] = tries.get(k, 0) + 1
            if not ok and tries[k] < 3:
                todo.append(k)                    # once more (a simulator killed by the memory limit)
    missing = [k for k in keys if not os.path.exists(os.path.join(out, k + ".npz"))]
    print(f"done: {len(keys) - len(missing)} saved, missing {missing}", flush=True)


if __name__ == "__main__":
    main()
