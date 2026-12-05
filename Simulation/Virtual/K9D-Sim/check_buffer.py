import os, sys
os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from env import make_env
env, task = make_env(seed=11, n_objects=60, n_task=3, receptacle="both")
m = env.env.sim.model._model
print("nconmax", m.nconmax, "njmax", m.njmax, "objects", len(task["objects"]))
obs = env.reset_scene(settle=30)
print("ncon after settle", env.env.sim.data._data.ncon)
env.close()
