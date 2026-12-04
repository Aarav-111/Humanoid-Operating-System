"""DEVELOPMENT: practice looks for the unseen LIBERO-90 tasks (own folder practice_l90/), part k of n."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vpractice
vpractice.OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "practice_l90")
k, n = int(sys.argv[1]), int(sys.argv[2])
for i in range(90):
    if i % n != k or os.path.exists(os.path.join(vpractice.OUT, f"libero_90-{i}.json")):
        continue
    try:
        m = vpractice.practice("libero_90", i)
        print(m["key"], m["nseg"], m["instruction"], flush=True)
    except Exception as e:
        print(f"libero_90-{i} FAILED {type(e).__name__}: {e}", flush=True)
