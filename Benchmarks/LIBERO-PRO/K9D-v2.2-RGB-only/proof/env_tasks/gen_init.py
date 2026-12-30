"""LIBERO-PRO notebooks/generate_init_states.py logic for one task, with a fixed seed so the setups can be made again."""
import os, sys, zipfile, pickle, random, hashlib
import numpy as np
from libero.libero.envs import OffScreenRenderEnv
bddl, out, seed = sys.argv[1], sys.argv[2], int(sys.argv[3])
np.random.seed(seed); random.seed(seed)
S = []
for i in range(50):
    env = None
    try:
        env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=128, camera_widths=128)
        S.append(env.get_sim_state())
    finally:
        if env is not None:
            env.close()
with zipfile.ZipFile(out + ".tmp", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("archive/data.pkl", pickle.dumps(np.array(S)))
    z.writestr("archive/version", b"1")
os.replace(out + ".tmp", out)
print("saved", len(S), out)
