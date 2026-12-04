"""Episode video recorder for the official run (deliverable: a full video compilation of the benchmark running).

With K9D_RECORD_DIR set, every episode is written as one small MP4: the benchmark's fixed camera (agentview) and the
robot's wrist camera side by side, a caption with the task, the episode, the step and the plan step being done, and an
end card with the benchmark's own verdict. Rendering is off-screen and read-only: it does not change the simulation or
anything the policy sees (the policy renders its own camera views when it looks, as before).

  K9D_RECORD_DIR=/path  K9D_RECORD_EVERY=2  K9D_RECORD_RES=192
(The pictures are turned 180 degrees, as the LIBERO evaluation code does, so the scene shows upright and unmirrored.)
"""
import os, subprocess
import numpy as np

try:
    import cv2
except Exception:                     # (cv2 is part of the environment; without it no captions)
    cv2 = None


def enabled():
    return bool(os.environ.get("K9D_RECORD_DIR"))


class Recorder:
    def __init__(self, env, key, ep, instruction, outdir=None):
        self.env = env
        self.key, self.ep = key, ep
        self.instr = instruction or ""
        self.every = int(os.environ.get("K9D_RECORD_EVERY", "2"))
        self.res = int(os.environ.get("K9D_RECORD_RES", "192"))
        self.k = 0
        self.step_label = ""
        self.frames = 0
        outdir = outdir or os.environ["K9D_RECORD_DIR"]
        os.makedirs(outdir, exist_ok=True)
        self.path = os.path.join(outdir, f"{key}-ep{ep:02d}.mp4")
        self.W, self.H = 2 * self.res, self.res + 34
        self.p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                   "-s", f"{self.W}x{self.H}", "-r", os.environ.get("K9D_RECORD_FPS", "10"), "-i", "-", "-c:v", "libx264", "-preset",
                                   "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", self.path],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.grab(force=True)

    def _caption(self, img, t):
        bar = np.zeros((34, self.W, 3), np.uint8)
        if cv2 is not None:
            cv2.putText(bar, self.instr[:62], (4, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.34, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.putText(bar, f"{self.key.replace('libero_', '')} | episode {self.ep} | t={t} | {self.step_label}"[:66],
                        (4, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.32, (190, 220, 255), 1, cv2.LINE_AA)
        return np.concatenate([bar, img], 0)

    def grab(self, force=False, t=None):
        if self.p is None:
            return
        self.k += 1
        if not force and self.k % self.every:
            return
        try:
            sim = self.env.env.sim
            a = sim.render(camera_name="agentview", width=self.res, height=self.res)[::-1, ::-1]
            w = sim.render(camera_name="robot0_eye_in_hand", width=self.res, height=self.res)[::-1, ::-1]
            img = self._caption(np.ascontiguousarray(np.concatenate([a, w], 1)), self.k if t is None else t)
            self.p.stdin.write(np.ascontiguousarray(img, dtype=np.uint8).tobytes())
            self.frames += 1
        except Exception:
            pass

    def on_step(self, arm, obs):
        self.grab(t=getattr(arm, "t", self.k))

    def on_log(self, line):
        s = line.strip()
        if s.startswith("[t="):
            self.step_label = s.split("]", 1)[1].strip()

    def finish(self, success, error=None):
        if self.p is None:
            return
        try:
            sim = self.env.env.sim
            a = sim.render(camera_name="agentview", width=self.res, height=self.res)[::-1, ::-1]
            w = sim.render(camera_name="robot0_eye_in_hand", width=self.res, height=self.res)[::-1, ::-1]
            img = np.ascontiguousarray(np.concatenate([a, w], 1))
            if cv2 is not None:
                cv2.rectangle(img, (0, self.res - 22), (self.W, self.res), (0, 0, 0), -1)
                cv2.putText(img, "SUCCESS (benchmark check)" if success else f"FAIL: {(error or '')[:40]}",
                            (4, self.res - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                            (80, 255, 80) if success else (255, 90, 90), 1, cv2.LINE_AA)
            end = self._caption(img, "end")
            for _ in range(8):
                self.p.stdin.write(np.ascontiguousarray(end, dtype=np.uint8).tobytes())
            self.p.stdin.close()
            self.p.wait(timeout=60)
        except Exception:
            try:
                self.p.kill()
            except Exception:
                pass
        self.p = None
