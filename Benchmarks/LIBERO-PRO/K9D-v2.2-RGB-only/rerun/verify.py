#!/usr/bin/env python3
"""Check the colour-only K9D-v2 LIBERO-PRO run from its published files, with one command.

  python3 rerun/verify.py            (from this package's folder)
  python3 verify.py --root PATH      (PATH = the package's folder)

Needs only Python 3: no LIBERO, no simulator, no extra packages. It does not run any episode.
It checks that the published records agree with each other:
  1. the evaluation log is complete (10,000 episodes, 200 tasks x setups 0-49, no duplicates, one commit)
  2. the score, counted again from the log, and every count in results/SCORE.txt and in the README's tables
  3. the raw result files are the evaluation log, byte for byte, and have the listed hashes
  4. each episode's own log ends the way its result line says
  5. the sealed plans, planner answers, first pictures and Env task files have the sealed hashes
  6. the runner, the code manifest, the split over the machines and the runner's logs agree
  7. every file of the package has the hash in SHA256SUMS.txt
Exit code 0 when every check passes, 1 otherwise.
"""
import argparse, collections, hashlib, json, math, os, re, sys, tarfile

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(p):
    return sha_bytes(open(p, "rb").read())


def sums(path):
    """{file: sha256} from a sha256sum list"""
    out = {}
    for line in open(path, encoding="utf-8"):
        if line.strip():
            h, f = line.split(None, 1)
            f = f.strip().lstrip("*")
            out[f[2:] if f.startswith("./") else f] = h
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    R = os.path.abspath(ap.parse_args().root)
    P = lambda *a: os.path.join(R, *a)
    if not os.path.exists(P("results", "official_eval.jsonl")):
        sys.exit(f"results/official_eval.jsonl not found under {R}; pass --root PATH")
    print(f"Folder: {R}\n")
    man = json.load(open(P("results", "manifest.json")))

    # 1. completeness
    raw = open(P("results", "official_eval.jsonl"), "rb").read()
    rows = [json.loads(l) for l in raw.splitlines() if l.strip()]
    key = lambda r: f"{r['suite']}-{r['task']}"
    n_key = collections.Counter((key(r), r["episode"]) for r in rows)
    tasks, cells = collections.defaultdict(list), collections.defaultdict(list)
    for r in rows:
        tasks[key(r)].append(r)
        cells[r["suite"]].append(r["success"] is True)
    dup = sum(v > 1 for v in n_key.values())
    check("episodes in the evaluation log", len(rows) == 10000 and not dup, f"{len(rows)} rows, {dup} duplicates")
    check("cells and tasks", len(cells) == 20 and len(tasks) == 200 and all(len(v) == 500 for v in cells.values())
          and all(sorted(r["episode"] for r in v) == list(range(50)) for v in tasks.values()),
          f"{len(cells)} cells, {len(tasks)} tasks, setups 0-49 each")
    check("episode k uses setup k", all(r["init_state_index"] == r["episode"] for r in rows))
    check("no repaired task file was used", not any(r.get("repaired") for r in rows))
    com = {r["commit"] for r in rows}
    check("one code commit in every row, the manifest's", len(com) == 1 and man["code_commit"].startswith(next(iter(com))), ", ".join(com))

    # 2. score
    per = {k: sum(r["success"] is True for r in v) for k, v in tasks.items()}
    succ, mean = sum(per.values()), sum(sum(v) / len(v) for v in cells.values()) / len(cells)
    check("headline score", succ == 9207 and f"{100 * mean:.2f}" == "92.07", f"{succ}/{len(rows)}, mean of 20 cells {100 * mean:.2f}%")
    x = [n / 50 for n in per.values()]
    m = sum(x) / len(x)
    se = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1) / len(x))
    lo, hi = 100 * (m - 1.96 * se), 100 * (m + 1.96 * se)
    check("95% interval, tasks as clusters", (f"{lo:.1f}", f"{hi:.1f}") == ("89.7", "94.5"), f"{lo:.1f}% to {hi:.1f}%")
    zero = sorted(k for k, n in per.items() if not n)
    a, b = 100 * succ / (10000 - 150), 100 * succ / (10000 - 50 * len(zero))
    check("scores without the zero-score tasks", len(zero) == 4 and (f"{a:.2f}", f"{b:.2f}") == ("93.47", "93.95"),
          f"zero: {', '.join(zero)}; {a:.2f}% without 3, {b:.2f}% without 4")
    got = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        fam, pert = r["suite"].rsplit("_", 1)
        for k in (r["suite"], fam, pert, key(r)):
            got[k][0] += r["success"] is True
            got[k][1] += 1
    score = open(P("results", "SCORE.txt")).read()
    want = {k: [int(p), int(q)] for k, p, q in re.findall(r"^\s+(libero_\S+|env|lan|object|swap|task)\s+(\d+)/\s*(\d+)", score, re.M)}
    bad = [k for k, v in want.items() if got.get(k) != v]
    check("every count line of SCORE.txt", len(want) == 229 and not bad, f"{len(want)} lines checked" + (f", differ: {bad}" if bad else ""))
    fam = {"Goal": "libero_goal", "Spatial": "libero_spatial", "LIBERO-10": "libero_10", "Object": "libero_object"}
    prt = {"Obj": "object", "Pos": "swap", "Sem": "lan", "Task": "task", "Env": "env"}
    readme = open(P("README.md"), encoding="utf-8").read()
    n_ok = n_all = 0
    for s, p, rest in re.findall(r"^\| (Goal|Spatial|LIBERO-10|Object) \| (Obj|Pos|Sem|Task|Env) \| (.*) \|$", readme, re.M):
        c = [re.sub(r"<sup>.*?</sup>", "", v).strip() for v in rest.split("|")]
        mine = [str(per[f"{fam[s]}_{prt[p]}-{t}"]) for t in range(10)]
        n_all += 1
        n_ok += c == mine + [f"{sum(map(int, mine)) / 5:.1f}"]
    check("the README's table of all 200 tasks", n_all == n_ok == 20, f"{n_ok} of {n_all} rows agree")
    fails = collections.Counter("crash" if str(r["error"]).startswith("crash") else "other" for r in rows if not r["success"])
    check("a failure has a reason, a success has none", all(bool(r["error"]) != (r["success"] is True) for r in rows),
          f"{sum(fails.values())} failures, {fails['crash']} of them errors of our own code")

    # 3. raw result files, 4. episode logs
    lst, seen, line_ok, end_ok, ends = sums(P("logs", "RAW_SHA256SUMS.txt")), {}, 0, 0, 0
    by = collections.defaultdict(list)
    for l in raw.splitlines(True):
        r = json.loads(l)
        by[key(r)].append(l)
    for arc in ("eval_logs.tar.gz", "episode_logs.tar.gz"):
        with tarfile.open(P("logs", arc)) as tf:
            for mem in tf:
                if not mem.isfile():
                    continue
                d, name = tf.extractfile(mem).read(), "/".join(mem.name.split("/")[-2:])
                seen[name] = sha_bytes(d)
                base, ext = os.path.splitext(os.path.basename(name))
                if ext == ".jsonl":
                    line_ok += d == b"".join(by.get(base, []))
                elif ext == ".log":
                    end = re.findall(rf"^{re.escape(base)} ep (\d+): (OK|FAIL)(.*?)\(policy steps used", d.decode("utf-8", "replace"), re.M)
                    ends += len(end)
                    rr = {r["episode"]: r for r in tasks[base]}
                    end_ok += sum((w == "OK") == (rr[int(e)]["success"] is True) and t.strip() == (rr[int(e)]["error"] or "") for e, w, t in end)
    check("raw result files are the evaluation log, byte for byte", line_ok == 200, f"{line_ok} of 200 files")
    check("hashes of the raw files", len(lst) == 600 and seen == lst, f"{sum(seen.get(k) == v for k, v in lst.items())} of {len(lst)} files")
    check("each episode's own log ends as its result line says", ends == end_ok == 10000, f"{end_ok} of {ends} episodes")

    # 5. plans, first pictures, Env files
    seal = json.load(open(P("proof", "SEAL.json")))
    h = sha_file(P("proof", "plans_official_rgb.json"))
    check("the plans match the seal and the manifest", h == seal["plans_sha256"] == man["plans_sha256"], h[:12])
    h = sha_file(P("proof", "plans_official_rgb.samples.json"))
    check("the planner answers match the seal", h == seal["samples_sha256"], h[:12])
    plans, ans = (json.load(open(P("proof", f))) for f in ("plans_official_rgb.json", "plans_official_rgb.samples.json"))
    cnt = collections.Counter(len(v) for v in ans.values())
    check("one plan per task, 2 answers for 160 tasks and 1 for 40, one model", set(plans) == set(ans) == set(tasks) and cnt == {2: 160, 1: 40}
          and {p["planner"]["model"] for v in ans.values() for p in v} == {man["planner"]}, man["planner"])
    h = sha_file(P("proof", "first_frames_sha256.txt"))
    check("the list of first pictures matches the seal", h == seal["first_frames_all_sha256"] == man["first_frames_list_sha256"], h[:12])
    env = sums(P("proof", "env_tasks_sha256.txt"))
    good = sum(sha_file(P("proof", "env_tasks", *f.split("/"))) == v for f, v in env.items())
    h = sha_file(P("proof", "env_tasks_sha256.txt"))
    check("the Env task files match the seal", good == len(env) == 80 and h == seal["env_tasks_sha256"], f"{good} of {len(env)} files")

    # 6. runner, manifest, split, run logs
    src = open(P("code", "run_official.py"), encoding="utf-8").read()
    check("the runner is the manifest's and checks for the sealed plans", sha_file(P("code", "run_official.py")) == man["runner_sha256"] and man["plans_sha256"] in src)
    t = hashlib.sha256()
    for name, digest in sorted(man["code"].items()):
        t.update(name.encode())
        t.update(digest.encode())
    check("the manifest's code tree hash", t.hexdigest() == man["code_tree_sha256"], f"{len(man['code'])} Python files")
    parts = json.load(open(P("code", "PARTS.json")))
    where = {k: p for p, v in parts.items() for k in v}
    check("every task ran on the machine it was given to", sum(map(len, parts.values())) == 200 and all(where.get(k) == r["part"] for k, v in tasks.items() for r in v))
    st, done, died = collections.Counter(), collections.Counter(), 0
    for p in parts:
        log = open(P("results", f"run_log_{p}.txt"), encoding="utf-8").read()
        st.update(re.findall(r"start (\S+) at episode 0$", log, re.M))
        done.update(re.findall(r"\] (libero_\S+) complete$", log, re.M))
        died += len(re.findall("process ended", log)) + len(re.findall(r"at episode [1-9]", log))
    check("run logs: every task started once, finished once, none started again", set(st) == set(done) == set(tasks) and set(st.values()) == set(done.values()) == {1} and not died,
          f"{len(done)} tasks, {died} restarts")

    # 7. the package itself
    pk = sums(P("SHA256SUMS.txt"))
    have = {os.path.relpath(os.path.join(d, f), R).replace(os.sep, "/") for d, _, fs in os.walk(R) for f in fs if "__pycache__" not in d} - {"SHA256SUMS.txt"}
    diff = sorted(f for f in pk if f not in have or sha_file(P(*f.split("/"))) != pk[f])
    check("every file has the hash in SHA256SUMS.txt", have == set(pk) and not diff,
          f"{len(pk)} files" + (f", differ: {diff[:5]}" if diff else "") + (f", not listed: {sorted(have - set(pk))[:5]}" if have - set(pk) else ""))

    ff = [k for k, v in tasks.items() for r in v if r.get("first_frame_match") is False]
    print(f"[INFO] tasks whose first picture differs from the one the planner saw: {', '.join(sorted(ff)) or 'none'}")
    print(f"[INFO] episodes that ended in an error of our own code (counted as failures): "
          + ", ".join(f"{key(r)} episode {r['episode']}" for r in rows if str(r["error"]).startswith("crash")))
    n_bad = results.count(False)
    print(f"\n{len(results) - n_bad} of {len(results)} checks passed." + (" All good." if not n_bad else ""))
    return 1 if n_bad else 0


if __name__ == "__main__":
    sys.exit(main())
