"""DEVELOPMENT: v2 practice looks (with v2 perception) into practice_v2/ for the given suites (the v1 folder is untouched)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vpractice
vpractice.OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "practice_v2")
for su in sys.argv[1].split(","):
    for i in range(10):
        if os.path.exists(os.path.join(vpractice.OUT, f"{su}-{i}.json")) and not os.path.islink(os.path.join(vpractice.OUT, f"{su}-{i}.json")):
            continue
        m = vpractice.practice(su, i)
        print(m["key"], m["nseg"], m["instruction"], flush=True)
