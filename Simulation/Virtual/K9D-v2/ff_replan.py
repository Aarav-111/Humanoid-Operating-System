"""Rule 1 check-and-ask-again: plans whose own words contradict themselves are asked for again, once, from the same
first frame (same pictures, same segment table), with the contradiction named. gpt-6-luna only; nothing but the
planner's own earlier answer is added (no simulator state, no result of any run).

  python ff_replan.py FFDIR PLANS.json [--rgb] [--dry]
"""
import os, sys, re, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vplan_ff

ap = argparse.ArgumentParser()
ap.add_argument("ffdir"); ap.add_argument("plans")
ap.add_argument("--rgb", action="store_true")
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()

plans = json.load(open(a.plans))
txt = open(vplan_ff.REPLY_LOG, encoding="utf-8", errors="ignore").read()
parts = re.split(r"===== call (\d+)", txt)
answer = {}                     # each task's latest answer text, by the call that made the plan in use
calls_used = {k: p.get("planner", {}).get("call") for k, p in plans.items()}
for i in range(1, len(parts) - 1, 2):
    c = int(parts[i])
    for blk in re.split(r"(?=^\s*#+\s*TASK\s+\S+\s*$)", parts[i + 1], flags=re.M):
        m = re.match(r"\s*#+\s*TASK\s+(\S+)", blk)
        if m and calls_used.get(m.group(1)) == c:
            answer[m.group(1)] = blk.strip()
todo = {}
for k, p in plans.items():
    if k not in answer:
        continue
    q = vplan_ff.parse(answer[k]).get(k)
    if q is None:
        continue
    errs = vplan_ff.check(q)
    if errs:
        todo[k] = errs
print(len(todo), "plans to ask again:", json.dumps(todo, indent=0))
if a.dry or not todo:
    sys.exit(0)
keys = sorted(todo)
for i in range(0, len(keys), 10):
    b = keys[i:i + 10]
    user = vplan_ff.build_user(b, a.ffdir, a.rgb)
    note = ["FEEDBACK. You answered these tasks before (your answers are below). Each answer contradicts itself as "
            "noted. Each mark is one thing: never give one mark to two things. Look at the pictures again and answer "
            "each of these tasks again, complete, in the same format (SEEN line, entities, steps)."]
    for k in b:
        note.append(f"### YOUR EARLIER ANSWER FOR {k}\n{answer[k]}\nPROBLEM: " + "; ".join(todo[k]))
    user.append({"type": "text", "text": "\n\n".join(note)})
    text, rec = vplan_ff.ask(vplan_ff.system_prompt(a.rgb), user)
    new = vplan_ff.parse(text)
    for k in b:
        q = new.get(k)
        if q is None:
            print(k, "MISSING in the new answer: kept the old plan", flush=True)
            continue
        errs = vplan_ff.check(q)
        if errs and len(errs) >= len(todo[k]):
            print(k, "new answer not better", errs, ": kept the old plan", flush=True)
            continue
        q["errors"] = errs
        q["planner"] = dict(model=rec["model"], call=rec["call"], replan_of=plans[k].get("planner", {}).get("call"),
                            frame=json.load(open(os.path.join(a.ffdir, k + ".json"))).get("frame_sha"))
        print(k, "old", plans[k]["entities"], plans[k]["steps"], "\n   new", q["entities"], q["steps"], errs or "", flush=True)
        plans[k] = q
    json.dump(plans, open(a.plans + ".tmp", "w"), indent=1)
    os.replace(a.plans + ".tmp", a.plans)
    print("call", rec["call"], rec["seconds"], "s", rec["prompt_tokens"], "in", rec["completion_tokens"], "out", flush=True)
