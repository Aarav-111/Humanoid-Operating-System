"""Behind-the-scenes video of one K9D episode on a random practice-style setup (not an official test setup):
the planner's marked view first, then the fixed camera and the wrist camera side by side with the current step."""
import os, sys, subprocess
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official_eval as oe
from skills import Arm

suite, task, seed, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
frames, state = [], {"step": "looking at the scene", "k": 0}
key = f"{suite}-{task}"

def grab(env, label):
    sim = env.env.sim
    a = sim.render(camera_name="agentview", width=448, height=448)[::-1]
    w = sim.render(camera_name="robot0_eye_in_hand", width=448, height=448)[::-1]
    img = np.concatenate([a, w], 1).copy()
    bar = np.zeros((70, img.shape[1], 3), np.uint8)
    cv2.putText(bar, label, (14, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(bar, "fixed camera  |  wrist camera   (K9D sees these with depth; no simulator data)", (14, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (190, 190, 190), 1, cv2.LINE_AA)
    frames.append(np.concatenate([bar, img], 0))

def cb(arm, obs):
    state["k"] += 1
    if state["k"] % 2 == 0:
        grab(arm.env, f"{state['instr']}   >>  {state['step']}")
Arm.frame_cb = cb

orig_log = None
def log(*a):
    s = " ".join(str(x) for x in a)
    if s.strip().startswith("[t="):
        state["step"] = s.split("]", 1)[1].strip()
    elif "lies under" in s or "turning" in s or "correcting" in s:
        state["step"] = s.strip()

orig = oe.k9d_policy
def pol(env, obs, plan, refs, max_steps, _log):
    state["instr"] = env.language_instruction
    for _ in range(12):
        grab(env, f"{state['instr']}   >>  finding the planner's objects with the cameras")
    return orig(env, obs, plan, refs, max_steps, log)
oe.k9d_policy = pol
res = oe.run_task((suite, task, [0], "plans_vote.json", os.path.join(oe.HERE, "practice"), seed, False))[0]
print("success", res["success"], res["error"])
H, W = frames[0].shape[:2]
# title card: what the planner saw in the practice look
som = cv2.cvtColor(cv2.imread(os.path.join(oe.HERE, "practice", f"{key}-v0.png")), cv2.COLOR_BGR2RGB)
card = np.zeros((H, W, 3), np.uint8)
s_ = cv2.resize(som, (H - 90, H - 90))
card[70:70 + s_.shape[0], (W - s_.shape[1]) // 2:(W - s_.shape[1]) // 2 + s_.shape[1]] = s_
cv2.putText(card, "Practice look: gpt-6-luna names objects by these outline numbers and writes the steps", (14, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 2, cv2.LINE_AA)
end = frames[-1].copy()
cv2.rectangle(end, (0, H - 60), (W, H), (0, 0, 0), -1)
cv2.putText(end, ("SUCCESS (benchmark check)" if res["success"] else f"FAILED: {res['error']}"), (14, H - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (80, 255, 80) if res["success"] else (80, 80, 255), 2, cv2.LINE_AA)
seq = [card] * 45 + frames + [end] * 30
p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "15", "-i", "-",
                      "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
for f in seq:
    p.stdin.write(np.ascontiguousarray(f).tobytes())
p.stdin.close(); p.wait()
print("video", out, len(seq), "frames")
