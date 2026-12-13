"""Check that the frozen code and the sealed plans are the ones the official run used (results/manifest_start.json).

  python check_code.py PATH/TO/K9D-v2_frozen_code
"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
K9D = os.path.dirname(HERE)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def tree_sha(files):
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(os.path.basename(f).encode())
        h.update(sha(f).encode())
    return h.hexdigest()


code = os.path.abspath(sys.argv[1])
m = json.load(open(os.path.join(K9D, "results", "manifest_start.json")))
bad = [f for f, h in m["code"].items() if not os.path.exists(os.path.join(code, f)) or sha(os.path.join(code, f)) != h]
tree = tree_sha([os.path.join(code, f) for f in m["code"]]) == m["code_tree_sha256"]
plans = sha(os.path.join(K9D, "proof", "plans_official.json")) == m["plans_sha256"]
print(f"code files: {len(m['code']) - len(bad)} of {len(m['code'])} match" + (f" (differ: {bad})" if bad else ""))
print(f"code tree hash matches: {tree}")
print(f"sealed plans hash matches: {plans}")
sys.exit(0 if not bad and tree and plans else 1)
