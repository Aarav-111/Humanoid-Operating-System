"""Fingerprint of everything the official run depends on (for external verification)."""
import hashlib, json, os, sys, glob, platform, time, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
def sha(p):
    h = hashlib.sha256(); h.update(open(p, "rb").read()); return h.hexdigest()
def tree_sha(files):
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(os.path.basename(f).encode()); h.update(open(f, "rb").read())
    return h.hexdigest()
import numpy, mujoco, robosuite
PLANS = os.environ.get("K9D_PLANS_FILE", "plans_vote.json")
_pl = json.load(open(os.path.join(HERE, PLANS)))
PLANNERS = {"gpt-6.2-sol": sorted(k for k, v in _pl.items() if "sol" in str(v.get("source", ""))),
            "gpt-6-luna": "all other task-cells"}
man = dict(
    created=time.strftime("%Y-%m-%d %H:%M:%S %Z"), command=" ".join(sys.argv[1:]),
    code={os.path.basename(f): sha(f) for f in sorted(glob.glob(os.path.join(HERE, "*.py")))},
    plans_file=PLANS, plans_sha256=sha(os.path.join(HERE, PLANS)),
    planner_models=PLANNERS,
    practice_files=len(glob.glob(os.path.join(HERE, "practice", "*"))), practice_sha256=tree_sha(glob.glob(os.path.join(HERE, "practice", "*"))),
    catalog_sha256=sha(os.path.join(HERE, "catalog", "catalog.png")),
    python=platform.python_version(), platform=platform.platform(), cpus=os.cpu_count(),
    numpy=numpy.__version__, mujoco=mujoco.__version__, robosuite=robosuite.__version__,
    libero_pro_commit=subprocess.run(["git", "-C", os.path.join(HERE, "..", "LIBERO-PRO"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
    protocol=dict(trials_per_task=50, init_states="official task init files, episode k uses init state k, in order",
                  env="OffScreenRenderEnv, camera_heights=camera_widths=256, camera_depths=True, env.seed(0) once per task",
                  wait_steps=10, dummy_action=[0, 0, 0, 0, 0, 0, -1],
                  max_steps={"libero_goal": 300, "libero_spatial": 220, "libero_10": 520, "libero_object": 280},
                  success="env done flag", total="mean of the 20 suite x perturbation cells"),
)
json.dump(man, open(sys.argv[1], "w"), indent=1)
print("manifest written")
