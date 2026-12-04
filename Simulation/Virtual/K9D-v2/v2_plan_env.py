"""DEVELOPMENT (v2 plans): gpt-6-luna plans the 40 Env tasks again from their v2 practice looks (practice_v2/, made with
v2 perception, which no longer drops what is near the robot), with the same planner instructions and input as the
benchmark, 10 tasks per call; a plan with errors is asked once more. plans_v2.json = plans_final.json (v1) with these
40 replaced. Call records: dev_planner_*.txt/jsonl here. The key is read from OPENAI_API_KEY only."""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["K9D_CALL_LOG"] = os.path.join(HERE, "dev_planner_calls.txt")
os.environ["K9D_USAGE_LOG"] = os.path.join(HERE, "dev_planner_usage.jsonl")
os.environ["K9D_REPLY_LOG"] = os.path.join(HERE, "dev_planner_replies.txt")
sys.path.insert(0, HERE)
import vplan
from lpplan import ask

vplan.PRACTICE = os.path.join(HERE, "practice_v2")
OUT = os.path.join(HERE, "plans_v2_env.json")
keys = [f"libero_{s}_env-{i}" for s in ("goal", "spatial", "10", "object") for i in range(10)]
allp = json.load(open(OUT)) if os.path.exists(OUT) else {}
for rnd in range(2):
    todo = [k for k in keys if k not in allp or allp[k].get("errors")]
    for b in range(0, len(todo), 10):
        batch = todo[b:b + 10]
        text, rec = ask(vplan.SYSTEM, vplan.build_user(batch), max_tokens=32000, effort="medium", timeout=900)
        plans = vplan.parse(text)
        for k in batch:
            p = plans.get(k)
            if p is None:
                print(k, "MISSING", flush=True)
                continue
            p["errors"] = vplan.check(p)
            p["source"] = "gpt-6-luna v2 practice"
            allp[k] = p
            print(k, p["steps"], p["errors"] or "", flush=True)
        json.dump(allp, open(OUT, "w"), indent=1)
        print("call", rec["call"], rec["seconds"], "s", flush=True)
final = json.load(open(os.path.join(HERE, "plans_final.json")))
for k in keys:
    if k in allp and not allp[k].get("errors"):
        final[k] = allp[k]
json.dump(final, open(os.path.join(HERE, "plans_v2.json"), "w"), indent=1)
print("plans_v2.json:", sum(1 for k in keys if k in allp and not allp[k].get("errors")), "Env plans replaced")
