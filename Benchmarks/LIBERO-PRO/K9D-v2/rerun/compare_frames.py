"""Compare first frames you regenerated (capture_official.py) with the sealed ones (proof/first_frames_sha256.txt).

  python compare_frames.py MY_FIRST_FRAMES_DIR

For each file of the sealed list that you regenerated, says whether it is byte-identical. The .json file of a task
holds frame_sha, the hash of the raw camera pixels the planner saw; when it matches, your simulator shows the planner's
exact frame. The .png and .npz files can differ in their last bits across machines (image encoding, compression)
even when the frame matches.
"""
import hashlib, json, os, sys, collections

HERE = os.path.dirname(os.path.abspath(__file__))
SEALED = os.path.join(os.path.dirname(HERE), "proof", "first_frames_sha256.txt")
mine = os.path.abspath(sys.argv[1])
want = {}
for line in open(SEALED):
    h, p = line.split()
    want[os.path.basename(p)] = h
stats = collections.Counter()
diff = []
for name, h in sorted(want.items()):
    if name.endswith(".log"):
        continue
    p = os.path.join(mine, name)
    if not os.path.exists(p):
        stats["not regenerated"] += 1
        continue
    kind = name.rsplit(".", 1)[1]
    same = hashlib.sha256(open(p, "rb").read()).hexdigest() == h
    stats[f"{kind} {'same' if same else 'different'}"] += 1
    if not same and kind == "json":
        diff.append(name)
for k in sorted(stats):
    print(f"{k}: {stats[k]}")
if diff:
    print("tasks whose first-frame record differs:", ", ".join(d[:-5] for d in diff))
