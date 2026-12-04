"""Plan every task of a first-frame directory with gpt-6-luna, 10 tasks per call (one suite and perturbation set per
call), a few calls at a time. Usage: python ff_plan_all.py FFDIR OUT.json [--rgb] [--par 2]"""
import os, sys, json, glob, argparse, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vplan_ff

ap = argparse.ArgumentParser()
ap.add_argument("ffdir"); ap.add_argument("out")
ap.add_argument("--rgb", action="store_true")
ap.add_argument("--par", type=int, default=2)
ap.add_argument("--only", default="")
a = ap.parse_args()
keys = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(a.ffdir, "*.json")))
if a.only:
    keys = [k for k in keys if k in set(a.only.split(","))]
done = set(json.load(open(a.out))) if os.path.exists(a.out) else set()
keys = [k for k in keys if k not in done]
groups = {}
for k in keys:
    groups.setdefault(k.rsplit("-", 1)[0], []).append(k)
batches = []
for g, ks in sorted(groups.items()):
    ks.sort(key=lambda k: int(k.rsplit("-", 1)[1]))
    for i in range(0, len(ks), 10):
        batches.append(ks[i:i + 10])
print(len(keys), "tasks in", len(batches), "calls", flush=True)
lock = threading.Lock()


def work():
    while True:
        with lock:
            if not batches:
                return
            b = batches.pop(0)
        try:
            text, rec = vplan_ff.ask(vplan_ff.system_prompt(a.rgb), vplan_ff.build_user(b, a.ffdir, a.rgb))
        except Exception as ex:
            print("CALL FAILED", b[0], type(ex).__name__, str(ex)[:200], flush=True)
            continue
        plans = vplan_ff.parse(text)
        with lock:
            allp = json.load(open(a.out)) if os.path.exists(a.out) else {}
            for k in b:
                p = plans.get(k)
                if p is None:
                    print(k, "MISSING", flush=True)
                    continue
                p["errors"] = vplan_ff.check(p)
                p["planner"] = dict(model=rec["model"], call=rec["call"], frame=json.load(open(os.path.join(a.ffdir, k + ".json"))).get("frame_sha"))
                allp[k] = p
                print(k, p["steps"], p["errors"] or "", flush=True)
            json.dump(allp, open(a.out + ".tmp", "w"), indent=1)
            os.replace(a.out + ".tmp", a.out)
            print("call", rec["call"], rec["seconds"], "s", rec["prompt_tokens"], "in", rec["completion_tokens"], "out", rec["finish"], flush=True)


ths = [threading.Thread(target=work) for _ in range(a.par)]
for t in ths:
    t.start()
for t in ths:
    t.join()
