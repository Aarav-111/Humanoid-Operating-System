#!/usr/bin/env python3
"""Check the K9D-v2 LIBERO-PRO official run from its published files, with one command.

  python3 rerun/verify.py            (run from Benchmarks/LIBERO-PRO/K9D-v2)
  python3 verify.py --root PATH      (PATH = the K9D-v2 folder)

Needs only Python 3 (tested with 3.13): no LIBERO, no simulator, no GPU, no extra packages.
It does not rerun any episode. It checks that the published records agree with each other:
  1. the evaluation log is complete (10,000 episodes, 200 tasks x setups 0-49, no duplicates)
  2. the score: 9,380 successes, mean of the 20 cells = 93.80%, and every line of results/SCORE.txt
  3. the per-task logs in logs/eval_logs.tar.gz match the evaluation log line for line
  4. the code did not change: start and end manifests, and every file in the frozen code zip
  5. the sealed plans and first frames: hashes in proof/SEAL.txt and in the manifest
  6. the planner record: every call numbered once, total cost
  7. restarts: process kills in results/run_log.txt and episodes that began a restarted process
Exit code 0 when every check passes, 1 otherwise. Rerunning the episodes themselves is in RERUN.md.
"""
import argparse, collections, hashlib, io, json, os, re, sys, tarfile, zipfile

OK, BAD = "PASS", "FAIL"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{OK if ok else BAD}] {name}" + (f": {detail}" if detail else ""))


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_sha(pairs):
    """Same rule as make_manifest_v2.py: sorted by name, hash of (name, file hash) pairs."""
    h = hashlib.sha256()
    for name, digest in sorted(pairs):
        h.update(name.encode())
        h.update(digest.encode())
    return h.hexdigest()


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=os.path.dirname(here), help="the K9D-v2 folder (default: this script's parent)")
    R = os.path.abspath(ap.parse_args().root)
    P = lambda *a: os.path.join(R, *a)
    if not os.path.exists(P("results", "official_eval.jsonl")):
        sys.exit(f"results/official_eval.jsonl not found under {R}; pass --root PATH/TO/K9D-v2")
    print(f"K9D-v2 folder: {R}\n")

    # 1. completeness of the evaluation log
    rows = [json.loads(l) for l in open(P("results", "official_eval.jsonl")) if l.strip()]
    keys = collections.Counter((r["suite"], r["task"], r["episode"]) for r in rows)
    dup = sum(1 for v in keys.values() if v > 1)
    tasks = collections.defaultdict(set)
    for r in rows:
        tasks[(r["suite"], r["task"])].add(r["episode"])
    cells = collections.defaultdict(list)
    for r in rows:
        cells[r["suite"]].append(bool(r["success"]))
    check("episodes in the evaluation log", len(rows) == 10000 and dup == 0, f"{len(rows)} rows, {dup} duplicates")
    check("cells and tasks", len(cells) == 20 and all(len(v) == 500 for v in cells.values()) and len(tasks) == 200
          and all(v == set(range(50)) for v in tasks.values()), f"{len(cells)} cells, {len(tasks)} tasks, setups 0-49 each")
    check("episode k uses official setup k", all(r.get("init_state_index") == r["episode"] for r in rows))
    check("no repaired task in the headline", not any(r.get("repaired") for r in rows))

    # 2. score
    succ = sum(bool(r["success"]) for r in rows)
    mean = sum(sum(v) / len(v) for v in cells.values()) / len(cells)
    check("headline score", succ == 9380 and round(mean * 100, 2) == 93.80, f"{succ}/10000, mean of 20 cells {mean*100:.2f}%")
    per_task = {k: sum(bool(r["success"]) for r in rows if (r["suite"], r["task"]) == k) for k in tasks}
    zero = sorted(f"{s}-{t}" for (s, t), n in per_task.items() if n == 0)
    no_def = succ / (10000 - 150) * 100
    no_zero = succ / (10000 - 50 * len(zero)) * 100
    check("scores without the zero-score tasks", len(zero) == 5 and f"{no_def:.2f}" == "95.23" and f"{no_zero:.2f}" == "96.21",
          f"{len(zero)} zero tasks; {no_def:.2f}% without 3, {no_zero:.2f}% without 5")
    want = {}
    for line in open(P("results", "SCORE.txt")):
        m = re.match(r"^\s+(libero_\S+|env|lan|object|swap|task)\s+(\d+)/\s*(\d+)", line)
        if m:
            want[m.group(1)] = (int(m.group(2)), int(m.group(3)))
    got = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        fam, pert = r["suite"].rsplit("_", 1)
        for k in (r["suite"], fam, pert, f"{r['suite']}-{r['task']}"):
            got[k][0] += bool(r["success"])
            got[k][1] += 1
    got = {k: tuple(v) for k, v in got.items()}
    mism = [k for k, v in want.items() if got.get(k) != v]
    check("every count line of SCORE.txt", want and not mism, f"{len(want)} lines checked" + (f", differ: {mism}" if mism else ""))

    # 3. per-task logs inside logs/eval_logs.tar.gz
    off = {(r["suite"], r["task"], r["episode"]): r for r in rows}
    seen, differ = 0, 0
    with tarfile.open(P("logs", "eval_logs.tar.gz")) as tf:
        for m in tf.getmembers():
            if m.isfile() and "/tasks/" in m.name and m.name.endswith(".jsonl"):
                for line in io.TextIOWrapper(tf.extractfile(m), encoding="utf-8"):
                    if line.strip():
                        r = json.loads(line)
                        seen += 1
                        differ += off.get((r["suite"], r["task"], r["episode"])) != r
    check("per-task logs match the evaluation log", seen == 10000 and differ == 0, f"{seen} lines, {differ} differ")

    # 4. code
    m0 = json.load(open(P("results", "manifest_start.json")))
    m1 = json.load(open(P("results", "manifest_end.json")))
    check("code hashes identical at start and end", m0["code"] == m1["code"] and m0["code_tree_sha256"] == m1["code_tree_sha256"],
          f"{len(m0['code'])} files")
    changed = sorted(k for k in set(m0) | set(m1) if m0.get(k) != m1.get(k))
    print(f"       other manifest fields that differ start vs end: {', '.join(changed) or 'none'}")
    zpath = P("code", "K9D-v2_frozen_code.zip")
    sums = dict(l.split()[::-1] for l in open(P("code", "SHA256SUMS.txt")) if l.strip())
    check("frozen code zip matches code/SHA256SUMS.txt", sums.get("K9D-v2_frozen_code.zip") == sha_file(zpath))
    with zipfile.ZipFile(zpath) as z:
        py = {os.path.basename(n): sha_bytes(z.read(n)) for n in z.namelist()
              if n.endswith(".py") and n.count("/") <= 1}
    bad = sorted(k for k, h in m0["code"].items() if py.get(k) != h)
    extra = sorted(set(py) - set(m0["code"]))
    check("every code file in the zip matches the manifest", not bad and not extra and tree_sha(py.items()) == m0["code_tree_sha256"],
          f"{len(py)} files" + (f", differ: {bad}" if bad else "") + (f", extra: {extra}" if extra else ""))

    # 5. plans and frames
    seal = {}
    for line in open(P("proof", "SEAL.txt")):
        p = line.split()
        if len(p) == 2 and re.fullmatch(r"[0-9a-f]{64}", p[0]):
            seal.setdefault(p[1], p[0])
    for f in ("plans_official.json", "plans_official.samples.json", "plans_official_repaired.json", "plans_official_repaired.samples.json"):
        h = sha_file(P("proof", f))
        extra = (h == m0["plans_sha256"]) if f == "plans_official.json" else True
        check(f"{f} matches the seal", seal.get(f) == h and extra, h[:12] + (" (and the manifest)" if f == "plans_official.json" else ""))
    ff = []
    for line in open(P("proof", "first_frames_sha256.txt")):
        h, p = line.split()
        if p.startswith(m0["first_frames_dir"] + "/") and not p.endswith(".log"):
            ff.append((os.path.basename(p), h))
    check("first-frame list matches the manifest", len(ff) == m0["first_frames_files"] and tree_sha(ff) == m0["first_frames_sha256"],
          f"{len(ff)} files, tree hash {tree_sha(ff)[:12]}")

    # 6. planner record
    calls = [json.loads(l) for l in open(P("proof", "planner_usage.jsonl")) if l.strip()]
    nums = sorted(c["call"] for c in calls)
    usd = sum(c["usd"] for c in calls)
    check("planner calls numbered once each", nums == list(range(1, len(nums) + 1)),
          f"{len(calls)} calls, ${usd:.4f}, models {sorted(set(c['model'] for c in calls))}")

    # 7. restarts (information, not pass or fail)
    log = open(P("results", "run_log.txt"), encoding="utf-8", errors="replace").read().splitlines()
    kills = [l for l in log if "process ended" in l and "starting it again" in l]
    rerun = [r for r in rows if r.get("first_frame_match") is False]
    rt = {(r["suite"], r["task"]) for r in rerun}
    rest = [r for r in rows if (r["suite"], r["task"]) in rt and r.get("first_frame_match") is not False]
    died = [f"{r['suite']}-{r['task']} setup {r['episode']}" for r in rows if r.get("error") and "died twice" in r["error"]]
    print(f"[INFO] process restarts in run_log.txt: {len(kills)} in {len({l.split()[2] for l in kills})} tasks")
    if rerun and rest:
        print(f"[INFO] episodes that began a restarted process: {len(rerun)}, {sum(bool(r['success']) for r in rerun)} succeeded "
              f"({100*sum(bool(r['success']) for r in rerun)/len(rerun):.1f}%); other episodes of the same {len(rt)} tasks: "
              f"{100*sum(bool(r['success']) for r in rest)/len(rest):.1f}%")
    print(f"[INFO] episodes counted as failures after their process died twice: {', '.join(died) or 'none'}")

    n_bad = results.count(False)
    print(f"\n{len(results) - n_bad} of {len(results)} checks passed." + (" All good." if not n_bad else ""))
    return 0 if not n_bad else 1


if __name__ == "__main__":
    sys.exit(main())
