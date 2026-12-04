"""K9D-v2 planner vote, as in K9D-v1: gpt-6-luna plans every task several times from the same first frame with the same
prompt (vplan_ff, reference cards included), and the biggest group of agreeing plans wins. Two plans agree when they
have the same steps and every pair of arguments shares a mark. A task whose samples
show no clear winner (fewer than three agreeing samples) gets more samples, up to --max. Plans that fail the plan
check (vplan_ff.check) do not vote, except for a SEEN line naming a mark twice (soft). Same planner, same inputs: only
asked more than once.

  python ff_vote.py FFDIR OUT.json [--samples 3] [--max 5] [--par 4] [--rgb]

All samples are kept in OUT.samples.json (resumable); OUT.json holds the winning plan of each task with its vote.
"""
import os, sys, json, glob, argparse, threading
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vplan_ff


def _steps(p):
    ents = p["entities"]
    return [(st[0], [(ents[x]["kind"], set(ents[x]["marks"])) if x in ents else x for x in st[1:]]) for st in p["steps"]]


def agree(p, q):
    """Same steps, every argument pair sharing a mark (K9D-v1's make_vote.equiv)."""
    if not p or not q or p.get("errors") or q.get("errors"):
        return False
    s, t = _steps(p), _steps(q)
    if len(s) != len(t):
        return False
    for (o1, a1), (o2, a2) in zip(s, t):
        if o1 != o2 or len(a1) != len(a2):
            return False
        for x, y in zip(a1, a2):
            if isinstance(x, tuple) != isinstance(y, tuple):
                return False
            if isinstance(x, tuple) and not (x[1] & y[1]):
                return False
            if not isinstance(x, tuple) and x != y:
                return False
    return True


SOFT = ("is given to more than one thing in SEEN",)


def hard_errors(p):
    """Errors that make a plan unusable (bad steps, unknown entities, a pick of no one object). A mark the SEEN line
    also gives to a second thing is a soft error: the plan still votes (seen: three of five samples named the right
    bowl but listed the plate's mark twice in SEEN, and the vote went to the one sample that named the wrong bowl)."""
    return [e for e in (p.get("errors") or []) if not any(w in e for w in SOFT)]


def geo_problems(plan, pts):
    """v2 (general): does each entity's shape in the first frame (the depth camera's points on its marks) fit its kind?
    Only plain impossibilities: a stove knob as tall as a bottle (15 cm), a plate standing tall, a bottle 2 cm high.
    pts = (P, lab, table_z) of the first frame, or None."""
    if pts is None:
        return []
    P, lab, tz = pts
    out = []
    for nm, e in plan.get("entities", {}).items():
        m = np.isin(lab, e.get("marks", []))
        if m.sum() < 20:
            continue
        Q = P[m]
        ex = np.ptp(Q, axis=0)
        k = e.get("kind", "")
        if "knob" in k and ex[2] > 0.08:
            out.append(f"{nm} ({k}) is {100 * ex[2]:.0f} cm tall")
        elif k == "plate" and ex[2] > 0.06:
            out.append(f"{nm} (plate) is {100 * ex[2]:.0f} cm tall")
        elif "bottle" in k and ex[2] < 0.04 and max(ex[0], ex[1]) < 0.08:
            out.append(f"{nm} (bottle) is {100 * ex[2]:.0f} cm high and {100 * max(ex[0], ex[1]):.0f} cm long")
    return out


def vote(samples, pts=None):
    """(winning plan, its group size, all group sizes, clear?) for one task's samples (in the order they were made).
    A group's plan is its earliest member without any error (else its earliest member). With the first frame's points
    (pts), groups whose plan names a thing that cannot be of its kind (geo_problems) come after all the others."""
    groups = []
    for i, p in enumerate(samples):
        if hard_errors(p) or not p.get("steps"):
            continue
        q = dict(p, errors=[])
        for g in groups:
            if agree(dict(samples[g[0]], errors=[]), q):
                g.append(i)
                break
        else:
            groups.append([i])
    if not groups:
        return (samples[0] if samples else None), 0, [], False
    if pts is not None and os.environ.get("K9D_VOTE_GEO", "1") != "0":
        bad = {g[0]: bool(geo_problems(samples[g[0]], pts)) for g in groups}
        groups.sort(key=lambda g: (bad[g[0]], -len(g), g[0]))
    else:
        groups.sort(key=lambda g: (-len(g), g[0]))      # biggest group first; a tie goes to the earliest sample
    sizes = [len(g) for g in groups]
    clear = sizes[0] >= 3 or (sizes[0] >= 2 and len(samples) >= 5 and (len(sizes) == 1 or sizes[0] > sizes[1]))
    rep = next((i for i in groups[0] if not samples[i].get("errors")), groups[0][0])
    return samples[rep], sizes[0], sizes, clear


def first_points(ffdir, k):
    f = os.path.join(ffdir, k + ".npz")
    if not os.path.exists(f):
        return None
    Z = np.load(f)
    return Z["P"], Z["lab"], float(Z["table_z"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ffdir")
    ap.add_argument("out")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--max", type=int, default=5)
    ap.add_argument("--par", type=int, default=4)
    ap.add_argument("--rgb", action="store_true")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    keys = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(a.ffdir, "*.json"))
                  if not p.endswith(".devtruth.json"))
    if a.only:
        keys = [k for k in keys if k in set(a.only.split(","))]
    sfile = a.out[:-5] + ".samples.json" if a.out.endswith(".json") else a.out + ".samples.json"
    S = json.load(open(sfile)) if os.path.exists(sfile) else {}
    lock = threading.Lock()

    def want(k):
        s = S.get(k, [])
        if len(s) < a.samples:
            return a.samples - len(s)
        if len(s) < a.max and not vote(s)[3]:
            return 1
        return 0

    while True:
        need = []
        for k in keys:
            need += [k] * want(k)
        if not need:
            break
        # one sample of each task per call (10 tasks a call, same suite and perturbation set kept together)
        rounds = []
        pending = list(need)
        while pending:
            seen, rest, batch = set(), [], []
            for k in pending:
                if k in seen:
                    rest.append(k)
                else:
                    seen.add(k)
                    batch.append(k)
            rounds.append(batch)
            pending = rest
        batches = []
        for r in rounds[:1]:                             # one sample per task per pass, then vote again
            r.sort(key=lambda k: (k.rsplit("-", 1)[0], int(k.rsplit("-", 1)[1])))
            bs_ = int(os.environ.get("K9D_FF_BATCH", "10"))       # tasks per planner call (smaller if a key's per-minute limit is low)
            mb_ = min(int(os.environ.get("K9D_FF_MIN_BATCH", "1")), bs_)
            if len(r) < mb_:
                # (the user's rule: no call for one or two tasks alone; a later vote pass for a few split tasks is
                # filled up with others of the same suites, whose extra answers only join their own votes)
                su_ = {k.rsplit("-", 1)[0] for k in r}
                ex_ = sorted((k for k in keys if k not in r and len(S.get(k, [])) < a.max),
                             key=lambda k: (k.rsplit("-", 1)[0] not in su_, k.rsplit("-", 1)[0], int(k.rsplit("-", 1)[1])))
                r += ex_[:mb_ - len(r)]
                r.sort(key=lambda k: (k.rsplit("-", 1)[0], int(k.rsplit("-", 1)[1])))
            for i in range(0, len(r), bs_):
                batches.append(r[i:i + bs_])
        print(f"pass: {len(batches)} calls for {sum(len(b) for b in batches)} samples", flush=True)
        failed = []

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
                    with lock:
                        failed.append(b)
                    if "budget" in str(ex):
                        return
                    continue
                plans = vplan_ff.parse(text)
                with lock:
                    for k in b:
                        p = plans.get(k)
                        if p is None:
                            print(k, "MISSING in call", rec["call"], flush=True)
                            p = dict(entities={}, steps=[], seen=[], errors=["missing from the answer"])
                        else:
                            p["errors"] = vplan_ff.check(p)
                        p["planner"] = dict(model=rec["model"], call=rec["call"],
                                            frame=json.load(open(os.path.join(a.ffdir, k + ".json"))).get("frame_sha"))
                        S.setdefault(k, []).append(p)
                    json.dump(S, open(sfile + ".tmp", "w"), indent=1)
                    os.replace(sfile + ".tmp", sfile)
                    print("call", rec["call"], rec["seconds"], "s", len(b), "tasks", rec["finish"], flush=True)

        ths = [threading.Thread(target=work) for _ in range(a.par)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        if failed and all("budget" in str(f) for f in failed):
            break
        if failed and len(failed) >= len(rounds[0]) / 10:
            print("too many failed calls; stopping", flush=True)
            break
    out, unclear = {}, []
    for k in keys:
        s = S.get(k, [])
        if not s:
            continue
        p, top, sizes, clear = vote(s, first_points(a.ffdir, k))
        p = dict(p)
        p["vote"] = dict(samples=len(s), top=top, groups=sizes, clear=clear,
                         calls=[q.get("planner", {}).get("call") for q in s])
        out[k] = p
        if not clear:
            unclear.append(f"{k} {sizes}")
    json.dump(out, open(a.out + ".tmp", "w"), indent=1)
    os.replace(a.out + ".tmp", a.out)
    print(len(out), "tasks voted;", len(unclear), "without a clear majority:", "; ".join(unclear), flush=True)


if __name__ == "__main__":
    main()
