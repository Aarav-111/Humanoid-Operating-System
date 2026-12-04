"""DEVELOPMENT ONLY: run one task on a dev seed and save a contact sheet (fixed camera, every N arm steps, with the
current step written on each frame) to see what the arm does.   python devsheet.py suite-task seed out.png [every]"""
import os, sys
os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, cv2
import official_eval as oe
from skills import Arm
key, seed, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
every = int(sys.argv[4]) if len(sys.argv) > 4 else 20
suite, task = key.rsplit("-", 1)
frames, cap = [], {"s": ""}
def cb(arm, obs):
    if arm.t % every == 0:
        a = arm.env.env.sim.render(camera_name="agentview", width=256, height=256)[::-1].copy()
        cv2.putText(a, f"t={arm.t} {cap['s']}"[:40], (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 0), 1, cv2.LINE_AA)
        frames.append(a)
Arm.frame_cb = cb
orig = oe.k9d_policy
def pol(env, obs, plan, refs, max_steps, log):
    def lg(*a):
        s = " ".join(str(x) for x in a).strip()
        if s.startswith("[t=") or "put:" in s or "close" in s:
            cap["s"] = s.split("]", 1)[-1].strip()[:36]
        log(*a)
    return orig(env, obs, plan, refs, max_steps, lg)
oe.k9d_policy = pol
r = oe.run_task((suite, int(task), [0], os.environ.get("K9D_PLANS", "plans_final.json"),
                 os.environ.get("K9D_PRACTICE", os.path.join(oe.HERE, "practice")), seed, True))[0]
print("RESULT", r["success"], r["error"])
cols = 6
rows = [np.concatenate(frames[i:i + cols] + [np.zeros_like(frames[0])] * (cols - len(frames[i:i + cols])), 1) for i in range(0, len(frames), cols)]
cv2.imwrite(out, cv2.cvtColor(np.concatenate(rows, 0), cv2.COLOR_RGB2BGR))
print("sheet", out, len(frames), "frames")
