"""K9D-Sim: high-resolution pictures of generated scenes (for the documentation).
  python gallery.py --seeds 21,22 --objects 60 --out gallery/"""
import os, sys, argparse
os.environ.setdefault("MUJOCO_GL", "egl")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "K9D-v2"))
import numpy as np, mujoco, cv2
import scene as scn

ap = argparse.ArgumentParser()
ap.add_argument("--seeds", default="21")
ap.add_argument("--objects", type=int, default=60)
ap.add_argument("--res", type=int, default=1280)
ap.add_argument("--out", default=os.path.join(HERE, "gallery"))
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
from libero.libero.envs import OffScreenRenderEnv
for s in map(int, a.seeds.split(",")):
    S = scn.make_scene(s, n_objects=a.objects, n_task=2, receptacle="both")
    p = os.path.join(a.out, f"scene_{s}.bddl")
    open(p, "w").write(S["bddl"])
    env = OffScreenRenderEnv(bddl_file_name=p, camera_heights=128, camera_widths=128)
    env.seed(s); env.reset()
    env.env.sim.model._model.opt.enableflags |= int(mujoco.mjtEnableBit.mjENBL_MULTICCD)
    for _ in range(30):
        env.step([0] * 6 + [-1])
    sim = env.env.sim
    cams = [sim.model.camera_id2name(i) for i in range(sim.model.ncam)]
    for cam in [c for c in ("agentview", "frontview", "birdview", "sideview") if c in cams]:
        img = sim.render(camera_name=cam, width=a.res, height=a.res, depth=False)[::-1]
        cv2.imwrite(os.path.join(a.out, f"scene_{s}_{cam}.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    print(s, len(S["objects"]), "objects;", S["instruction"], "| cameras:", cams)
    env.close()
