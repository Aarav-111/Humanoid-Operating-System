"""Evaluate K9D on the official LIBERO-Pro task files in the real simulator (parallel over tasks)."""
import os, sys, json, time, argparse
import multiprocessing as mp

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SUITES = ["libero_goal", "libero_spatial", "libero_10", "libero_object"]
SETS = {"orig": "", "obj": "_object", "pos": "_swap", "sem": "_lan", "task": "_task", "env": "_env"}


def job(args):
    suite, i, inits, plans_file = args
    import runner
    from lpplan import describe
    plans = json.load(open(plans_file)) if plans_file else None
    out = []
    try:
        env, s, t = runner.make_env(suite, i)
    except Exception as e:
        return [dict(suite=suite, task=i, init=k, success=False, error=f"env: {e}", steps=0) for k in inits]
    key = f"{suite}-{i}"
    for k in inits:
        plan = None
        if plans is not None:
            plan = plans.get(key, {}).get("steps")
            if plan is None:
                out.append(dict(suite=suite, task=i, init=k, success=False, error="no plan", steps=0, plan=None))
                continue
        r = runner.run_episode(suite, i, k, plan=plan, env=env, log=lambda *a: None)
        r["instruction"] = env.language_instruction
        out.append(r)
    env.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="orig,obj,pos,sem,task,env")
    ap.add_argument("--suites", default=",".join(SUITES))
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--plans", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--tasks", default="")
    a = ap.parse_args()
    jobs = []
    for st in a.sets.split(","):
        for su in a.suites.split(","):
            name = su + SETS[st]
            for i in ([int(x) for x in a.tasks.split(",")] if a.tasks else range(10)):
                jobs.append((name, i, list(range(a.start, a.start + a.n)), a.plans or None))
    t0 = time.time()
    done = 0
    with open(a.out, "a") as f, mp.Pool(a.workers, maxtasksperchild=4) as pool:
        for res in pool.imap_unordered(job, jobs):
            for r in res:
                r.pop("trace", None)
                f.write(json.dumps(r) + "\n")
            f.flush()
            done += 1
            ok = sum(r["success"] for r in res)
            print(f"[{time.time() - t0:6.0f}s] {done}/{len(jobs)} {res[0]['suite']}[{res[0]['task']}] {ok}/{len(res)}"
                  + ("" if ok == len(res) else f"  e.g. {next(r['error'] for r in res if not r['success'])}"), flush=True)


if __name__ == "__main__":
    main()
