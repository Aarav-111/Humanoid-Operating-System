import os, sys
sys.path.insert(0, "/tmp/work/LIBERO-PRO")
from perturbation import BDDLCombinedPerturbator, PerturbFlags
from libero.libero.benchmark.libero_suite_task_map import libero_task_map
LP = "/tmp/work/LIBERO-PRO"
out_root = sys.argv[1]
cfg = {"environment": os.path.join(LP, "libero_ood/ood_environment.yaml")}
for su in ["libero_goal", "libero_spatial", "libero_10", "libero_object"]:
    names = libero_task_map[su + "_env"]
    assert names == libero_task_map[su], su
    od = os.path.join(out_root, su + "_env"); os.makedirs(od, exist_ok=True)
    for n in names:
        src = os.path.join(LP, "libero/libero/bddl_files", su, n + ".bddl")
        c = open(src, encoding="utf-8").read()
        new = BDDLCombinedPerturbator(cfg).perturb_content(c, su, n, PerturbFlags(use_environment=True), seed=None)
        print("  unchanged", n) if new == c else None
        open(os.path.join(od, n + ".bddl"), "w", encoding="utf-8").write(new)
    print(su, len(names))
