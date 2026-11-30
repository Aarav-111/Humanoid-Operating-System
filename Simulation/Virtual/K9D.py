"""K9D V1: the camera-only K9D planner and skills of the Humanoid Operating System (HOS), Prolabs Robotics.
Scored on the official LIBERO-PRO benchmark (results and proof: Benchmarks/LIBERO-PRO/ in this repository).
The code is in K9D/V1/, exactly as it ran in the benchmark. This file adds a place to type your own tasks.

TYPE A TASK and K9D does it in the LIBERO simulator:
  1. it looks at the table with its two cameras (colour + depth) and numbers every segment it sees,
  2. gpt-6-luna reads your task and the numbered views and writes the steps (pick, place_on, open, ...),
  3. K9D's skills do the steps with the Panda arm, seeing only through the cameras,
  4. the cameras check the result, and a video of the whole task is saved in K9D_runs/.

Run:
    export OPENAI_API_KEY=...                  the planner's key (read from the environment only, never saved)
    python K9D.py                              type tasks at the "K9D task>" prompt
    python K9D.py --task "put the bowl on the plate" --scene libero_goal-0
    python K9D.py --scenes                     list the scenes you can use
    python K9D.py --benchmark --plans plans_final.json --out results/official_eval.jsonl --workers 2
                                               the official LIBERO-PRO run, as in Benchmarks/LIBERO-PRO
                                               (first make the practice looks once: python K9D/V1/vpractice.py
                                               --suites <the 20 suites>; no planner call happens in the run)

Needs LIBERO-PRO (github.com/Zxy-MLlab/LIBERO-PRO) installed with its task files, on Linux (MuJoCo, EGL).
"""

# ================================ TASK PLACE ================================
TASK = ""                  # type a task here, e.g. "put the bowl on the plate"; leave "" to type at the prompt
SCENE = "libero_goal-0"    # the scene: <suite>-<task number> (python K9D.py --scenes lists them)
VERSION = "V1"             # K9D/V1 = the version scored on LIBERO-PRO, 30 November 2026
# ============================================================================

import os
import re
import sys
import json
import time
import shutil
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.join(HERE, "K9D", VERSION)
RUNS = os.path.join(HERE, "K9D_runs")
KEY = "T1"                 # the task's id inside the planner's answer
WAIT = [0, 0, 0, 0, 0, 0, -1]


def _prepare():
    os.environ.setdefault("MUJOCO_GL", "egl")
    os.makedirs(RUNS, exist_ok=True)
    # the planner's call records go to K9D_runs/ (never into the benchmark's records)
    os.environ["K9D_CALL_LOG"] = os.path.join(RUNS, "planner_calls.txt")
    os.environ["K9D_USAGE_LOG"] = os.path.join(RUNS, "planner_usage.jsonl")
    os.environ["K9D_REPLY_LOG"] = os.path.join(RUNS, "planner_replies.txt")
    if CODE not in sys.path:
        sys.path.insert(0, CODE)


def slug(text, n=40):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:n].rstrip("-") or "task"


def list_scenes():
    _prepare()
    from libero.libero import benchmark
    for name in sorted(benchmark.get_benchmark_dict()):
        if not name.startswith("libero_") or name in ("libero_90", "libero_100"):
            continue
        try:
            s = benchmark.get_benchmark_dict()[name]()
            for i in range(s.n_tasks):
                print(f"{name}-{i}: {s.get_task(i).language}")
        except Exception:
            pass


class Session:
    """One LIBERO scene. Tasks run one after another on it; 'reset' puts it back to its start."""

    def __init__(self, scene, init=0, effort="medium", max_steps=1500, closeups=True, show=False, verbose=False):
        _prepare()
        import numpy as np
        import perceive as pc
        from libero.libero import benchmark, get_libero_path
        from libero.libero.envs import OffScreenRenderEnv
        from skills import Arm
        self.np, self.pc, self.Arm = np, pc, Arm
        self.effort, self.max_steps, self.closeups, self.show, self.verbose = effort, max_steps, closeups, show, verbose
        suite, task = scene.rsplit("-", 1)
        s = benchmark.get_benchmark_dict()[suite]()
        t = s.get_task(int(task))
        bddl = os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file)
        self.scene, self.scene_task, self.init = scene, t.language, init
        self.env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=256, camera_widths=256, camera_depths=True,
                                      horizon=1000000)
        self.env.seed(0)
        self.inits = s.get_task_init_states(int(task))
        pc.quiet_cameras(self.env)
        # LIBERO's own success check (for the scene's built-in task) must not stop a typed task: only note it
        self.scene_goal_met = False
        raw_step = self.env.step

        def step(a):
            o, r, d, i = raw_step(a)
            if d:
                self.scene_goal_met = True
            return o, r, False, i
        self.env.step = step
        self.video, self.caption = None, ""
        Arm.frame_cb = self._frame
        self.done_tasks = 0
        self.reset()

    # ------------------------------------------------------------------ scene
    def reset(self):
        self.env.reset()
        self.env.set_init_state(self.inits[self.init % len(self.inits)])
        for _ in range(10):
            self.env.step(WAIT)
        arm = self.Arm(self.env, 10 ** 9)
        self.home, self.home_yaw = arm.pos(), arm.yaw()
        self.scene_goal_met = False
        print(f"Scene {self.scene} (start {self.init}). Its own LIBERO task: \"{self.scene_task}\"")

    def go_home(self, log):
        """Arm back where it started, hand open, so the cameras see the table as at the start."""
        np = self.np
        arm = self.Arm(self.env, 10 ** 9)
        if np.linalg.norm(arm.pos() - self.home) < 0.03:
            return
        log("  arm back to its start pose")
        arm.set_grip(False, 6)
        cur = arm.pos()
        top = max(cur[2], self.home[2]) + 0.05
        arm.goto([cur[0], cur[1], top], tol=0.02, max_n=60, rtol=0.3)
        arm.goto([self.home[0], self.home[1], top], yaw=self.home_yaw, tol=0.02, max_n=120, rtol=0.1)
        arm.goto(self.home, yaw=self.home_yaw, tol=0.01, max_n=60)
        arm.hold(5)

    # ------------------------------------------------------------------ video
    def _frame(self, arm, obs):
        if self.video is None:
            return
        self._k = getattr(self, "_k", 0) + 1
        if self._k % 2:
            return
        import cv2
        np = self.np
        sim = self.env.env.sim
        a = sim.render(camera_name="agentview", width=320, height=320)[::-1]
        w = sim.render(camera_name="robot0_eye_in_hand", width=320, height=320)[::-1]
        img = np.concatenate([a, w], 1).copy()
        bar = np.zeros((56, img.shape[1], 3), np.uint8)
        cv2.putText(bar, f"K9D {VERSION}: {self.prompt}"[:92], (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(bar, self.caption[:100], (10, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (170, 220, 255), 1, cv2.LINE_AA)
        frame = cv2.cvtColor(np.concatenate([bar, img], 0), cv2.COLOR_RGB2BGR)
        self.video.write(frame)
        if self.show:
            try:
                cv2.imshow("K9D", frame)
                cv2.waitKey(1)
            except Exception:
                self.show = False

    # ------------------------------------------------------------------ one task
    def run(self, prompt, reply_file=None):
        import cv2
        import vscene
        import vground
        import vinspect
        import vplan
        import lpplan
        from vskills import VSkills
        from official_eval import vexec
        from skills import SkillError, OutOfTime, Done
        np, pc = self.np, self.pc
        prompt = " ".join(prompt.split())
        if not reply_file and not os.environ.get("OPENAI_API_KEY"):
            print("Set the planner's key first:  export OPENAI_API_KEY=...")
            return None
        rd = os.path.join(RUNS, datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + slug(prompt))
        os.makedirs(rd, exist_ok=True)
        lf = open(os.path.join(rd, "log.txt"), "w")
        t_start = time.time()

        def log(*a):
            line = " ".join(str(x) for x in a)
            lf.write(line + "\n")
            lf.flush()
            st = line.strip()
            if st.startswith("[t="):
                self.caption = st.split("]", 1)[1].strip()
            if self.verbose or st.startswith(("[t=", "check ")) or any(w in st for w in ("could not", "failed", "slipped", "MISSED")):
                print(line)
        self.prompt, self.caption, self._k = prompt, "looking at the table", 0
        H, W = 56 + 320, 640
        self.video = cv2.VideoWriter(os.path.join(rd, "video_raw.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 20, (W, H))
        result = dict(task=prompt, scene=self.scene, version=VERSION, status=None, steps=None)
        try:
            if self.done_tasks:
                self.go_home(log)
            sim = self.env.env.sim
            # 1. look: both cameras, segments numbered (set-of-marks), plus close-ups with the hand camera
            print("K9D: looking at the table ...")
            obs = pc.render_obs(self.env)
            sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
            npz = os.path.join(rd, "look.npz")
            np.savez_compressed(npz, P=sc.P, C=sc.C, lab=sc.lab, table_z=sc.table_z, blo=sc.bounds[0], bhi=sc.bounds[1])
            for vi in range(2):
                cv2.imwrite(os.path.join(rd, f"look-v{vi}.png"), cv2.cvtColor(sc.som(vi, scale=3), cv2.COLOR_RGB2BGR))
            nimg = 2
            if self.closeups:
                self.caption = "close looks with the hand camera"
                sheet = vinspect.inspect(self.env, sc, obs, log=log)
                if sheet is not None:
                    cv2.imwrite(os.path.join(rd, "look-v2.png"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
                    nimg = 3
                self.go_home(log)
            table = sc.table_text()
            json.dump(dict(task=prompt, scene=self.scene, segments=len(sc.segs), table=table), open(os.path.join(rd, "look.json"), "w"), indent=1)
            # 2. plan: gpt-6-luna sees the task, the numbered views and the depth table (no simulator state)
            self.caption = "planning"
            if reply_file:
                text = open(reply_file).read()
                print(f"K9D: using the saved plan reply {reply_file}")
            else:
                print(f"K9D: planning with {lpplan.MODEL} ...")
                content = self._planner_input(vplan, prompt, rd, nimg, table)
                text, rec = lpplan.ask(vplan.SYSTEM, content, max_tokens=32000, effort=self.effort, timeout=900)
            plans = vplan.parse(text)
            plan = plans.get(KEY) or (next(iter(plans.values())) if plans else None)
            errs = vplan.check(plan) if plan else ["no plan in the answer"]
            if errs and not reply_file:
                print("K9D: the plan has problems (" + "; ".join(errs) + "), asking once more ...")
                content.append({"type": "text", "text": "Your answer was:\n" + text + "\n\nIt has these problems: " + "; ".join(errs)
                                + ". Answer the task again in the same format, with the problems fixed."})
                text, rec = lpplan.ask(vplan.SYSTEM, content, max_tokens=32000, effort=self.effort, timeout=900)
                plans = vplan.parse(text)
                plan = plans.get(KEY) or (next(iter(plans.values())) if plans else None)
                errs = vplan.check(plan) if plan else ["no plan in the answer"]
            open(os.path.join(rd, "reply.txt"), "w").write(text or "")
            if plan is None or not plan["steps"]:
                raise SkillError("the planner gave no steps for this task")
            if errs:
                raise SkillError("the plan still has problems: " + "; ".join(errs))
            json.dump(plan, open(os.path.join(rd, "plan.json"), "w"), indent=1)
            print("K9D plan:")
            for n, e in plan["entities"].items():
                print(f"   {n} = {e['kind']}: marks {', '.join(map(str, e['marks']))}")
            for st in plan["steps"]:
                print(f"   {st[0]}({', '.join(st[1:])})")
            # 3. do it: find the planner's things in a fresh look, then the skills move the arm
            obs = pc.render_obs(self.env)
            refs = vground.reference(npz, plan)
            sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
            ents = vground.transfer(refs, sc, log=log)
            ents = vground.fix_parts(ents, plan["steps"], sc, refs, log=log)
            for st in plan["steps"]:
                for a in st[1:]:
                    if a not in ("left", "right", "front", "back") and a not in ents:
                        raise SkillError(f"could not find {a} in the cameras' view")
            sk = VSkills(self.env, self.max_steps, sc, ents, obs, log=log)
            sk.instruction = prompt
            try:
                vexec(sk, plan["steps"], log)
                sk.arm.hold(15)
                result["status"] = "done"
            except OutOfTime:
                result["status"] = f"stopped: out of steps ({self.max_steps})"
            except Done:
                result["status"] = "done"
            except SkillError as e:
                result["status"] = f"stopped: {e}"
            result["steps"] = sk.arm.t
            # 4. the cameras check every pick-and-place pair
            checks = []
            if result["status"] == "done" and hasattr(sk, "placed_ok"):
                held = None
                for st in plan["steps"]:
                    if st[0] == "pick":
                        held = st[1]
                    elif st[0] in ("place_on", "place_in") and held:
                        ok = sk.placed_ok(held, st[1], st[0][6:])
                        checks.append(f"{held} {st[0][6:]} {st[1]}: {'yes' if ok else 'NO'}")
                        held = None
            result["camera_check"] = checks
        except SkillError as e:
            result["status"] = f"stopped: {e}"
        except Exception as e:
            result["status"] = f"error: {type(e).__name__}: {e}"
            import traceback
            lf.write(traceback.format_exc())
        finally:
            self.video.release()
            self.video = None
            lf.close()
            self.done_tasks += 1
        result["seconds"] = round(time.time() - t_start, 1)
        result["scene_task_met"] = self.scene_goal_met
        vid = self._finish_video(rd)
        json.dump(result, open(os.path.join(rd, "result.json"), "w"), indent=1)
        print(f"K9D: {result['status']}" + (f" ({result['steps']} arm steps, {result['seconds']} s)" if result["steps"] else ""))
        for c in result.get("camera_check") or []:
            print(f"   camera check: {c}")
        if self.scene_goal_met:
            print(f"   (LIBERO's check for this scene's own task, \"{self.scene_task}\", is now met too)")
        print(f"   video and log: {vid}")
        return result

    def _planner_input(self, vplan, prompt, rd, nimg, table):
        """The same input the benchmark's planner had: reference cards, the task, the numbered views, the depth table."""
        content = []
        if os.path.exists(vplan.CATALOG):
            content.append({"type": "text", "text": "REFERENCE CARDS: how the products named in instructions look in this simulator "
                            "(two views each, from the original training scenes; other objects may also appear in the pictures)."})
            content.append({"type": "image_url", "image_url": {"url": vplan.img_url(vplan.CATALOG), "detail": "high"}})
        content.append({"type": "text", "text": "1 tasks follow."})
        content.append({"type": "text", "text": f"### TASK {KEY}\nINSTRUCTION: {prompt}\nIMAGE 1, IMAGE 2" + (", IMAGE 3:" if nimg == 3 else ":")})
        for vi in range(nimg):
            content.append({"type": "image_url", "image_url": {"url": vplan.img_url(os.path.join(rd, f"look-v{vi}.png")), "detail": "high"}})
        content.append({"type": "text", "text": "SEGMENTS (number: colour, centre x,y cm, top height, extents):\n" + table})
        return content

    def _finish_video(self, rd):
        raw, out = os.path.join(rd, "video_raw.mp4"), os.path.join(rd, "video.mp4")
        if shutil.which("ffmpeg") and os.path.exists(raw):
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                                "-pix_fmt", "yuv420p", out])
            if r.returncode == 0:
                os.remove(raw)
                return out
        return raw if os.path.exists(raw) else rd


HELP = """Type a task for the robot, e.g.  put the bowl on the plate
Other commands:  reset (scene back to its start)   scene <name> (another scene)   scenes (list them)   quit"""


def main():
    if "--benchmark" in sys.argv:              # the official LIBERO-PRO run, exactly as in Benchmarks/LIBERO-PRO
        import runpy
        sys.argv = [os.path.join(CODE, "official_eval.py")] + [a for a in sys.argv[1:] if a != "--benchmark"]
        sys.path.insert(0, CODE)
        os.chdir(CODE)
        runpy.run_path(sys.argv[0], run_name="__main__")
        return
    ap = argparse.ArgumentParser(description="K9D V1: type a task, the robot does it (LIBERO simulator).")
    ap.add_argument("--task", default=TASK, help="the task (otherwise TASK at the top of this file, or the prompt)")
    ap.add_argument("--scene", default=SCENE, help="<suite>-<task number>, e.g. libero_goal-0 (see --scenes)")
    ap.add_argument("--scenes", action="store_true", help="list the scenes and exit")
    ap.add_argument("--init", type=int, default=0, help="which of the scene's 50 standard start setups to use")
    ap.add_argument("--effort", default="medium", help="the planner's reasoning effort (low, medium, high)")
    ap.add_argument("--max-steps", type=int, default=1500, help="arm steps allowed per task")
    ap.add_argument("--no-closeups", action="store_true", help="skip the hand camera's close looks (faster, less sure)")
    ap.add_argument("--reply", help="use a saved planner reply (e.g. K9D_runs/.../reply.txt) instead of asking the planner")
    ap.add_argument("--show", action="store_true", help="also show the cameras live in a window")
    ap.add_argument("--verbose", action="store_true", help="print every log line")
    a = ap.parse_args()
    if a.scenes:
        list_scenes()
        return
    print(f"K9D {VERSION} (code: {os.path.relpath(CODE, os.getcwd())})")
    ses = Session(a.scene, a.init, a.effort, a.max_steps, not a.no_closeups, a.show, a.verbose)
    if a.task.strip():
        ses.run(a.task, a.reply)
        return
    print(HELP)
    while True:
        try:
            line = input("\nK9D task> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        low = line.lower()
        if low in ("quit", "exit", "q"):
            break
        if low in ("help", "?"):
            print(HELP)
        elif low == "reset":
            ses.reset()
        elif low == "scenes":
            list_scenes()
        elif low.startswith("scene "):
            ses.env.close()
            ses = Session(line.split(None, 1)[1].strip(), a.init, a.effort, a.max_steps, not a.no_closeups, a.show, a.verbose)
        else:
            ses.run(line)


if __name__ == "__main__":
    main()
