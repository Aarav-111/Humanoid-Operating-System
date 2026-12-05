#!/usr/bin/env python3
"""Check the SHA-256 hash of every LIBERO-PRO episode video against videos/SHA256SUMS.txt.

Usage: python3 Tools/verify_video_hashes.py [videos_folder]
"""
import hashlib, os, sys
root = sys.argv[1] if len(sys.argv) > 1 else "Benchmarks/LIBERO-PRO/K9D-v2/videos"
bad = missing = good = 0
for line in open(os.path.join(root, "SHA256SUMS.txt")):
    digest, name = line.split(None, 1)
    p = os.path.join(root, name.strip())
    if not os.path.exists(p):
        missing += 1; continue
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    if h == digest: good += 1
    else: bad += 1; print("MISMATCH", name.strip())
print(f"OK: {good}  mismatched: {bad}  missing: {missing}")
sys.exit(1 if bad else 0)
