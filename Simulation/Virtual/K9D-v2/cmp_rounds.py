"""Compare dev rounds from exp.py .out files (OK/FAIL lines). Dev only.
usage: python cmp_rounds.py A.out [B.out ...]   -> per-file score, then tasks that differ."""
import re, sys
from collections import OrderedDict

PAT = re.compile(r"^(OK|FAIL)\s+(\S+)\s+seed\s+(\d+)")

def load(path):
    res = OrderedDict()
    for line in open(path, errors="replace"):
        m = PAT.match(line)
        if m:
            res[(m.group(2), m.group(3))] = m.group(1) == "OK"
    return res

runs = [(p, load(p)) for p in sys.argv[1:]]
for p, r in runs:
    n = len(r); k = sum(r.values())
    print(f"{p}: {k}/{n}" + (f" = {100.0 * k / n:.1f}%" if n else ""))
    print("   FAIL: " + " ".join(sorted(t.replace("libero_", "") for (t, s), ok in r.items() if not ok)))
if len(runs) > 1:
    keys = set()
    for _, r in runs:
        keys |= {t for (t, s) in r}
    print("differences (task: " + " | ".join(p.split("/")[-1] for p, _ in runs) + "):")
    for t in sorted(keys):
        row = []
        for _, r in runs:
            v = [ok for (tt, s), ok in r.items() if tt == t]
            row.append("-" if not v else ("ok" if all(v) else ("FAIL" if not any(v) else f"{sum(v)}/{len(v)}")))
        if len(set(x for x in row if x != "-")) > 1:
            print(f"   {t.replace('libero_', ''):22s} " + "  ".join(f"{x:5s}" for x in row))
