"""DEVELOPMENT: gpt-6-luna plans for the unseen LIBERO-90 tasks from their practice looks (practice_l90/), the same
planner instructions and input as the benchmark, 10 tasks per call. Call records go to dev_planner_*.txt/jsonl here
(never into the benchmark's records). The key is read from OPENAI_API_KEY only.

  python l90_plan.py 0-89 [effort]"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["K9D_CALL_LOG"] = os.path.join(HERE, "dev_planner_calls.txt")
os.environ["K9D_USAGE_LOG"] = os.path.join(HERE, "dev_planner_usage.jsonl")
os.environ["K9D_REPLY_LOG"] = os.path.join(HERE, "dev_planner_replies.txt")
sys.path.insert(0, HERE)
import vplan
from lpplan import ask

vplan.PRACTICE = os.path.join(HERE, "practice_l90")
OUT = sys.argv[3] if len(sys.argv) > 3 else os.path.join(HERE, "plans_l90.json")
lo, hi = [int(x) for x in sys.argv[1].split("-")]
effort = sys.argv[2] if len(sys.argv) > 2 else "medium"
keys = [f"libero_90-{i}" for i in range(lo, hi + 1) if os.path.exists(os.path.join(vplan.PRACTICE, f"libero_90-{i}.json"))]
allp = json.load(open(OUT)) if os.path.exists(OUT) else {}
keys = [k for k in keys if k not in allp]
for b in range(0, len(keys), 10):
    batch = keys[b:b + 10]
    text, rec = ask(vplan.SYSTEM, vplan.build_user(batch), max_tokens=32000, effort=effort, timeout=900)
    plans = vplan.parse(text)
    for k in batch:
        p = plans.get(k)
        if p is None:
            print(k, "MISSING", flush=True)
            continue
        p["errors"] = vplan.check(p)
        allp[k] = p
        print(k, p["steps"], p["errors"] or "", flush=True)
    json.dump(allp, open(OUT, "w"), indent=1)
    print("call", rec["call"], rec["seconds"], "s", rec["prompt_tokens"], "in", rec["completion_tokens"], "out", flush=True)
