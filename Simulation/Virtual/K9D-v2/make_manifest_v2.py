"""Fingerprint of everything the official K9D-v2 run depends on (for external verification).

  python make_manifest_v2.py OUT.json --plans PLANS.json --frames FIRST_FRAME_DIR [--note TEXT]
"""
import hashlib, json, os, sys, glob, platform, time, subprocess, argparse

HERE = os.path.dirname(os.path.abspath(__file__))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_sha(files):
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(os.path.basename(f).encode())
        h.update(sha(f).encode())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--plans", required=True)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    import numpy, mujoco, robosuite
    frames = sorted(f for f in glob.glob(os.path.join(a.frames, "*")) if not f.endswith(".log"))
    lp = os.path.join(HERE, "..", "LIBERO-PRO")
    if not os.path.isdir(lp):
        lp = "/home/claude/libero/LIBERO-PRO"
    git = lambda *c: subprocess.run(["git", "-C", lp] + list(c), capture_output=True, text=True).stdout.strip()
    plans = json.load(open(a.plans))
    man = dict(
        created=time.strftime("%Y-%m-%d %H:%M:%S %Z"), note=a.note,
        model="K9D-v2",
        code={os.path.relpath(f, HERE): sha(f) for f in sorted(glob.glob(os.path.join(HERE, "*.py")))},
        code_tree_sha256=tree_sha(glob.glob(os.path.join(HERE, "*.py"))),
        repaired_task_files={os.path.basename(f): sha(f) for f in sorted(glob.glob(os.path.join(HERE, "repaired", "*.bddl")))},
        plans_file=os.path.basename(a.plans), plans_sha256=sha(a.plans), plans_tasks=len(plans),
        planner=dict(model=os.environ.get("K9D_PLANNER", "gpt-6-luna"), input="the first camera frame of each task's episode 0 only (rule 1)",
                     vote="3 answers per task, up to 5 when they disagree; the plan most answers agree on"),
        first_frames_dir=os.path.basename(os.path.normpath(a.frames)), first_frames_files=len(frames),
        first_frames_sha256=tree_sha(frames),
        catalog_sha256=sha(os.path.join(HERE, "catalog", "catalog.png")),
        python=platform.python_version(), platform=platform.platform(), cpus=os.cpu_count(),
        numpy=numpy.__version__, mujoco=mujoco.__version__, robosuite=robosuite.__version__,
        libero_pro_commit=git("rev-parse", "HEAD"), libero_pro_dirty=bool(git("status", "--porcelain")),
        protocol=dict(trials_per_task=50, init_states="official task init files; episode k uses init state k, in order",
                      env="OffScreenRenderEnv, camera_heights=camera_widths=256, camera_depths=True, env.seed(0) per task",
                      wait_steps=10, dummy_action=[0, 0, 0, 0, 0, 0, -1],
                      max_steps={"libero_goal": 300, "libero_spatial": 220, "libero_10": 520, "libero_object": 280},
                      success="the env's done flag (the benchmark's own goal check)",
                      cells="4 suites x 5 perturbations (object, position/swap, language, task, environment) x 10 tasks"),
        settings={k: v for k, v in os.environ.items() if k.startswith("K9D_") and "KEY" not in k},
    )
    json.dump(man, open(a.out, "w"), indent=1)
    print(f"manifest written: {a.out} ({len(man['code'])} code files, plans {man['plans_sha256'][:12]}, "
          f"frames {man['first_frames_sha256'][:12]}, LIBERO-PRO {man['libero_pro_commit'][:12]})")


if __name__ == "__main__":
    main()
