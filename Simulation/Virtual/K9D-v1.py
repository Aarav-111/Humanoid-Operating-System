"""K9D V1, in one file: the camera-only K9D planner and skills of the Humanoid Operating System (HOS), Prolabs Robotics.

Scored 88.3% on the official LIBERO-PRO benchmark (10,000 episodes, 30 November 2026). The write-up, results and
every log are in Benchmarks/LIBERO-PRO/ of this repository. The V1 code that ran is inside this file (at the bottom),
each module byte-for-byte the same as in the run (SHA-256 checked at start). V2 will be added after its own full run.

TYPE A TASK and K9D does it in the LIBERO simulator:
  1. it looks at the table with its two cameras (colour + depth) and numbers every segment it sees,
  2. gpt-6-luna reads your task and the numbered views (through your API key) and writes the steps,
  3. K9D's skills do the steps with the Panda arm, seeing only through the cameras,
  4. the cameras check the result, and a video of the whole task is saved in K9D_runs/.

Run:
    export OPENAI_API_KEY=...            the planner's key (read from the environment only, never saved)
    python K9D.py                        then type tasks at the  K9D task>  prompt
    python K9D.py --task "put the bowl on the plate" --scene libero_goal-0
    python K9D.py --scenes               the scenes you can use
    python K9D.py --practice             the practice looks for the benchmark (once)
    python K9D.py --benchmark --plans plans_final.json --out results/official_eval.jsonl --workers 2
                                         the official LIBERO-PRO run, as in Benchmarks/LIBERO-PRO
                                         (no planner call happens in the run: the plans are fixed, inside this file)

Needs LIBERO-PRO (github.com/Zxy-MLlab/LIBERO-PRO) with its task files, on Linux (MuJoCo, EGL). The planner's
reference cards are read from assets/k9d/catalog.png of this repository.
"""

# ================================ TASK PLACE ================================
TASK = ""                  # type a task here, e.g. "put the bowl on the plate"; leave "" to type at the prompt
SCENE = "libero_goal-0"    # the scene: <suite>-<task number> (python K9D.py --scenes lists them)
# ============================================================================

import os
import re
import sys
import json
import time
import shutil
import hashlib
import argparse
import datetime
import linecache
import subprocess
import importlib.abc
import importlib.util

VERSION = "V1"
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "K9D_data")      # made at the first start: reference cards, plans, practice looks
RUNS = os.path.join(HERE, "K9D_runs")      # one folder per typed task: views, plan, log, video
KEY = "T1"                                 # the task's id inside the planner's answer
WAIT = [0, 0, 0, 0, 0, 0, -1]
SUITES = [s + x for s in ("libero_goal", "libero_spatial", "libero_10", "libero_object")
          for x in ("_object", "_swap", "_lan", "_task", "_env")]


class _V1Modules(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Serves the V1 modules from the text at the bottom of this file."""

    def find_spec(self, name, path=None, target=None):
        if name in _V1:
            return importlib.util.spec_from_loader(name, self, origin=os.path.join(DATA, name + ".py"))
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        fn = os.path.join(DATA, module.__name__ + ".py")
        src = _V1[module.__name__]
        module.__file__ = fn
        linecache.cache[fn] = (len(src), None, src.splitlines(True), fn)      # readable tracebacks
        exec(compile(src, fn, "exec"), module.__dict__)


def _prepare():
    os.environ.setdefault("MUJOCO_GL", "egl")
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(RUNS, exist_ok=True)
    # the planner's call records go to K9D_runs/ (never into the benchmark's records)
    os.environ["K9D_CALL_LOG"] = os.path.join(RUNS, "planner_calls.txt")
    os.environ["K9D_USAGE_LOG"] = os.path.join(RUNS, "planner_usage.jsonl")
    os.environ["K9D_REPLY_LOG"] = os.path.join(RUNS, "planner_replies.txt")
    cat = os.path.join(DATA, "catalog", "catalog.png")
    src = os.path.join(HERE, "..", "..", "assets", "k9d", "catalog.png")
    if not os.path.exists(cat) and os.path.exists(src):
        os.makedirs(os.path.dirname(cat), exist_ok=True)
        shutil.copyfile(src, cat)
    pf = os.path.join(DATA, "plans_final.json")
    if not os.path.exists(pf):
        open(pf, "w").write(_PLANS)
    # the module texts are also written out to K9D_data/ (numba's compile cache and tracebacks need a file on disk);
    # the code that runs is always the text inside this file
    for m, s in _V1.items():
        p = os.path.join(DATA, m + ".py")
        if not os.path.exists(p) or open(p, encoding="utf-8").read() != s:
            open(p, "w", encoding="utf-8").write(s)
    if not any(isinstance(f, _V1Modules) for f in sys.meta_path):
        sys.meta_path.insert(0, _V1Modules())
        changed = [m for m, s in _V1.items() if hashlib.sha256(s.encode("utf-8")).hexdigest() != _V1_SHA256[m]]
        if changed:
            print("note: these modules differ from the code that ran in the benchmark:", ", ".join(changed))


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


def benchmark_run():
    """The official LIBERO-PRO run with the V1 code and the fixed plans (as in Benchmarks/LIBERO-PRO)."""
    _prepare()
    args = [a for a in sys.argv[1:] if a != "--benchmark"]
    if "--out" in args:
        out = args[args.index("--out") + 1]
        os.makedirs(os.path.dirname(os.path.join(DATA, out)) or DATA, exist_ok=True)
    os.chdir(DATA)                              # plans_final.json and practice/ are here
    sys.argv = ["official_eval"] + args
    import official_eval
    official_eval.main()


def practice_looks():
    """One practice look per task (the simulator's own random setup from fixed seeds, never a test setup)."""
    _prepare()
    import vpractice
    for su in SUITES:
        for i in range(10):
            m = vpractice.practice(su, i)
            print(m["key"], m["nseg"], m["instruction"], flush=True)


def main():
    if "--benchmark" in sys.argv:
        return benchmark_run()
    ap = argparse.ArgumentParser(description="K9D V1: type a task, the robot does it (LIBERO simulator).")
    ap.add_argument("--task", default=TASK, help="the task (otherwise TASK at the top of this file, or the prompt)")
    ap.add_argument("--scene", default=SCENE, help="<suite>-<task number>, e.g. libero_goal-0 (see --scenes)")
    ap.add_argument("--scenes", action="store_true", help="list the scenes and exit")
    ap.add_argument("--practice", action="store_true", help="make the practice looks for the benchmark run and exit")
    ap.add_argument("--init", type=int, default=0, help="which of the scene's 50 standard start setups to use")
    ap.add_argument("--effort", default="medium", help="the planner's reasoning effort (low, medium, high)")
    ap.add_argument("--max-steps", type=int, default=1500, help="arm steps allowed per task")
    ap.add_argument("--no-closeups", action="store_true", help="skip the hand camera's close looks (faster, less sure)")
    ap.add_argument("--reply", help="use a saved planner reply (e.g. K9D_runs/.../reply.txt) instead of asking the planner")
    ap.add_argument("--show", action="store_true", help="also show the cameras live in a window")
    ap.add_argument("--verbose", action="store_true", help="print every log line")
    a = ap.parse_args()
    if a.scenes:
        return list_scenes()
    if a.practice:
        return practice_looks()
    print(f"K9D {VERSION} (one file: {os.path.basename(__file__)})")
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


# ====================================================================================================================
# K9D V1 code, exactly as it ran in the LIBERO-PRO benchmark: 15 modules. Each text below is byte-for-byte the file
# that ran. _V1_SHA256 holds their SHA-256 from the run's start manifest (Benchmarks/LIBERO-PRO/results/), and
# _prepare() compares them at every start. The same files are in Benchmarks/LIBERO-PRO/code/K9D-V_v1_code.zip.
# ====================================================================================================================
_V1_SHA256 = {
    "official_eval": "70ef6a97fd34a96b7ea4b4302319469fdd869f721f0c832ae2b0127d7edb3935",
    "vplan": "bfc5142822f6b8318b4cbb51a7e9612a5db8781d2259a96ae9f11e51da4f67dc",
    "lpplan": "28e0c8979c1e624b4768147954aaa2f72b2c116ce4e5870ea036e930af41346a",
    "vpractice": "f100536273d7ae24187697557eb29e0b02c09e1a878e6d5bf6bdae8ff7fe2494",
    "perceive": "d40a3714b2f7c86138f36dc54a6fbd9ddbfb6e34ff87e1d387561f84cede85d8",
    "vscene": "feb6cafe46bf3d8f09da0be5a25dab12b6e76e85ee8314c9a22fffdb0901381f",
    "vinspect": "f5996cfc15f33482ac7d7ffa61d40b0d9577cc84bd316d989da5f0ee677ac109",
    "vground": "5c8719fa79e2e4bf0e5017d214e5c7b80f2129c734495a8ec5a81a255b086e49",
    "vskills": "cee112214a94d5842d95f05eff48e80683e4b82806ac0a51a75c33f40d922fbe",
    "vfixtures": "96fbb9e900c8c93ca3e3e39f852e07368130f458cd1cdef3736baaaf788b7ba9",
    "vrack": "cf5cb5b0b97a33ff01c6dd2b50939005524fc6f53e7b2607d758eebf40ff9886",
    "vmicro": "d2d57668698e6852bacbf2fb28543f7bd9200cfff86c6790bb19c5d0a277517b",
    "skills": "07b51fd2d11c68195392f6ee92f46d38a264144e425143a565473396c3a286c4",
    "lpscene": "bbd085dbb87e864cdcb582e13c24cb702f568cc7e6707e8a1fbd15ce36f60e82",
    "score": "060e7281193df4f91c1f3594d669df0172a36ca68f2b8f83c6e5a34accfdb4e5",
}
_V1 = {}

# ---- official_eval.py -------------------------------------------------------------------------------------------------
_V1["official_eval"] = r'''"""LIBERO-PRO evaluation exactly as in the official protocol (LIBERO-PRO README + openvla-oft run_libero_eval.py):
OffScreenRenderEnv per task with 256x256 cameras, env.seed(0), 50 trials per task on the task's own init states
(episode k uses init state k, in order, in the same env), 10 waiting steps with the dummy action [0,0,0,0,0,0,-1],
then at most TASK_MAX_STEPS policy steps; success = the env's done flag. The only change to the env: the cameras
also return depth (camera_depths=True). The policy is K9D-V (cameras + depth + own joints + instruction)."""
import os, sys, json, time, argparse, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np
import multiprocessing as mp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TASK_MAX_STEPS = {"libero_goal": 300, "libero_spatial": 220, "libero_10": 520, "libero_object": 280}
NUM_STEPS_WAIT = 10
NUM_TRIALS = 50
DUMMY = [0, 0, 0, 0, 0, 0, -1]
SETS = {"orig": "", "obj": "_object", "pos": "_swap", "sem": "_lan", "task": "_task", "env": "_env"}


def base_suite(name):
    for b in TASK_MAX_STEPS:
        if name.startswith(b):
            return b
    raise KeyError(name)


def _place_watched(sk, log, do):
    """Put the held thing down; if it slips out of the fingers on the way, find it, pick it up once more, go on."""
    from skills import Slipped
    hname = sk.held["name"] if sk.held else None
    try:
        return do()
    except Slipped:
        if not hname:
            raise
        log(f"  {hname} slipped out of the hand on the way: finding it and picking it up again")
        sk.held = None
        sk.arm.tilt = 0.0
        sk.arm.set_grip(False, 4)
        cur = sk.arm.pos()
        sk.arm.goto(cur + np.array([0, 0, 0.04]), tol=0.02, max_n=10, rtol=0.4)
        sk.refresh(moved=(hname,))
        if hasattr(sk, "find_again"):
            sk.find_again(hname)
        sk.pick(hname)
        return do()


def vexec(sk, steps, log):
    from skills import SkillError
    for st in steps:                     # holders with compartments: a look from above first, while the hand is empty
        if st[0] == "place_in" and len(st) > 1 and "compartment" in sk.ent[st[1]].kind.lower() and hasattr(sk, "survey"):
            sk.survey(st[1])
            break
    skip = set()
    for j, st in enumerate(steps):
        op, args = st[0], st[1:]
        if j in skip:
            continue
        log(f"  [t={sk.arm.t}] {op}({', '.join(args)})")
        nxt = steps[j + 1] if j + 1 < len(steps) else None
        if (op == "pick" and nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 and nxt[1] in sk.ent
                and sk.ent[nxt[1]].kind.lower() == "microwave" and hasattr(sk, "microwave_put")):
            doors = [a for st2 in steps for a in st2[1:] if a in sk.ent and "door" in sk.ent[a].kind.lower()]
            log(f"  [t={sk.arm.t}] {nxt[0]}({nxt[1]}) together with the pick: in through the microwave's opening")
            try:
                sk.microwave_put(args[0], nxt[1], doors[0] if doors else None)
                sk._micro_in = getattr(sk, "_micro_in", 0) + 1
            except SkillError as ex:
                if not getattr(sk, "_micro_in", 0):
                    raise
                log(f"  {args[0]}: {ex}; one thing is in already, going on with the plan")
            skip.add(j + 1)
            continue
        if (op in ("close", "open") and args and args[0] in sk.ent and "microwave" in sk.ent[args[0]].kind.lower()
                and op == "close" and hasattr(sk, "microwave_close")):
            mws = [a for st2 in steps for a in st2[1:] if a in sk.ent and sk.ent[a].kind.lower() == "microwave"]
            sk.microwave_close(args[0], mws[0] if mws else None)
            continue
        if (op == "pick" and nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 and nxt[1] in sk.ent
                and "rack" in sk.ent[nxt[1]].kind.lower() and hasattr(sk, "rack_place")):
            log(f"  [t={sk.arm.t}] {nxt[0]}({nxt[1]}) together with the pick: laid on the rack's shelf")
            sk.rack_place(args[0], nxt[1])
            skip.add(j + 1)
            continue
        if (op == "pick" and nxt and nxt[0] == "place_next_to" and len(nxt) > 2 and "plate" in sk.ent[args[0]].kind.lower()
                and hasattr(sk, "slide_to")):
            # a plate moved next to something on the same table: slide it there (lifting a plate by its rim is the
            # riskier way)
            log(f"  [t={sk.arm.t}] place_next_to({nxt[1]}, {nxt[2]}) together with the pick: the plate is slid there")
            if (sk.drag_to if os.environ.get("K9D_PLATE_MOVE", "slide") == "drag" else sk.slide_to)(args[0], nxt[1], nxt[2]):
                skip.add(j + 1)
                continue
        if op == "pick":
            sk.next_target = nxt[1] if nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 else None
            side = sk.enclosure(nxt[1]) if nxt and nxt[0] == "place_in" and hasattr(sk, "enclosure") else None
            sk.pick(args[0], insert_side=side)
        elif op in ("place_on", "place_in"):
            same = [q for q, x in enumerate(steps) if x[0] == op and len(x) > 1 and x[1] == args[0]]
            _place_watched(sk, log, lambda: sk.place(args[0], mode=op[6:], slot=(same.index(j), len(same)) if len(same) > 1 else None))
        elif op == "place_next_to":
            _place_watched(sk, log, lambda: sk.place(args[0], mode="on", rel=args[1]))
        elif op == "push":
            mover = (sk.drag_to if os.environ.get("K9D_PLATE_MOVE", "slide") == "drag" else sk.slide_to) if hasattr(sk, "drag_to") else None
            if not ("plate" in sk.ent[args[0]].kind.lower() and mover and mover(args[0], args[1], args[2])):
                sk.pick(args[0])
                sk.place(args[1], mode="on", rel=args[2])
        elif op in ("open", "close", "turn_on", "turn_off") and hasattr(sk, op):
            if op == "open":
                # anything to be picked later that lies under where this drawer slides out is moved aside first
                for x in dict.fromkeys(st2[1] for st2 in steps[j + 1:] if st2[0] in ("pick", "push") and len(st2) > 1):
                    if sk.sweep_blocked(args[0], x):
                        sk.set_aside(x, args[0])
            getattr(sk, op)(args[0])
        else:
            raise SkillError(f"unknown step {op}")
    # the plan is done but the episode goes on: look whether the last thing put down really is where it should be,
    # and if the cameras see it is not, do that pick and place once more (time permitting)
    last = next((j for j in range(len(steps) - 1, -1, -1) if steps[j][0] in ("place_on", "place_in")), None)
    if (last is not None and last > 0 and steps[last - 1][0] == "pick" and last == len(steps) - 1
            and hasattr(sk, "placed_ok") and sk.arm.max_steps - sk.arm.t > 110):
        obj, tgt, mode = steps[last - 1][1], steps[last][1], steps[last][0][6:]
        sk.arm.hold(12)                        # first let it settle (a goal that is just met can register)
        if obj in sk.ent and tgt in sk.ent and not sk.placed_ok(obj, tgt, mode):
            log(f"  [t={sk.arm.t}] {obj} is not {mode} {tgt}: once more")
            sk.pick(obj)
            sk.place(tgt, mode=mode)


def k9d_policy(env, obs, plan, refs, max_steps, log):
    """Everything the policy uses: obs (camera images + depth), the robot's own state, the instruction's plan."""
    import vscene, vground
    from vskills import VSkills
    sim = env.env.sim
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    ents = vground.transfer(refs, sc, log=log)
    ents = vground.fix_parts(ents, plan["steps"], sc, refs, log=log)
    from skills import SkillError
    for st in plan["steps"]:
        for a in st[1:]:
            if a not in ("left", "right", "front", "back") and a not in ents:
                raise SkillError(f"entity {a} not found")
    sk = VSkills(env, max_steps, sc, ents, obs, log=log)
    sk.instruction = env.language_instruction       # the task's own words (for "back", "left", ... within an object)
    try:
        vexec(sk, plan["steps"], log)
        sk.arm.hold(15)                 # keep still: a goal that is just met can register
    finally:
        log(f"  steps used {sk.arm.t}")


def run_task(job):
    suite, task, episodes, plans_file, practice_dir, dev_seed, verbose = job
    from libero.libero import benchmark, get_libero_path
    from libero.libero.envs import OffScreenRenderEnv
    from skills import Done, OutOfTime, SkillError
    import vground
    logdir = os.environ.get("K9D_EPISODE_LOGS")
    lf = open(os.path.join(logdir, f"{suite}-{task}.log"), "w") if logdir else None

    def log(*a):
        if verbose:
            print(*a)
        if lf:
            lf.write(" ".join(str(x) for x in a) + "\n")
    out = []
    s = benchmark.get_benchmark_dict()[suite]()
    t = s.get_task(task)
    bddl = os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file)
    env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=256, camera_widths=256, camera_depths=True)
    env.seed(0 if dev_seed is None else dev_seed)
    import perceive as pc
    pc.quiet_cameras(env)                  # compute only: the policy renders the same cameras when it looks
    inits = s.get_task_init_states(task)
    key = f"{suite}-{task}"
    plans = json.load(open(plans_file)) if plans_file else {}
    plan = plans.get(key)
    refs = vground.reference(os.path.join(practice_dir, key + ".npz"), plan) if plan else None
    max_steps = TASK_MAX_STEPS[base_suite(suite)]
    for ep in episodes:
        env.reset()
        obs = env.set_init_state(inits[ep]) if dev_seed is None else env.env._get_observations()
        for _ in range(NUM_STEPS_WAIT):
            obs, reward, done, info = env.step(DUMMY)
        obs = pc.render_obs(env)            # what the cameras see at the first policy step
        res = dict(suite=suite, task=task, episode=ep, success=False, error=None, instruction=env.language_instruction,
                   init_state_index=ep if dev_seed is None else None)
        log(f"=== {key} episode {ep} | {env.language_instruction}")
        t0 = time.time()
        if plan is None:
            res["error"] = "no plan"
        else:
            try:
                k9d_policy(env, obs, plan, refs, max_steps, log)
                res["error"] = "plan finished, goal not met"
            except Done:
                res["success"] = True
            except OutOfTime:
                res["error"] = "out of steps"
            except SkillError as e:
                res["error"] = f"skill: {e}"
            except Exception as e:
                res["error"] = f"crash: {type(e).__name__}: {e}"
                res["trace"] = traceback.format_exc()[-1200:]
        res["secs"] = round(time.time() - t0, 1)
        log(f"{key} ep {ep}: {'OK' if res['success'] else 'FAIL'} {res['error'] or ''} (policy steps used: see above, {res['secs']} s)")
        if lf:
            lf.flush()
        out.append(res)
    env.close()
    if lf:
        lf.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="obj,pos,sem,task,env")
    ap.add_argument("--suites", default="libero_goal,libero_spatial,libero_10,libero_object")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--episodes", default=f"0-{NUM_TRIALS - 1}")
    ap.add_argument("--plans", required=True)
    ap.add_argument("--practice", default=os.path.join(HERE, "practice"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--dev_seed", type=int, default=None, help="DEVELOPMENT: random setups from this seed instead of the official init states")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    lo, hi = [int(x) for x in a.episodes.split("-")]
    eps = list(range(lo, hi + 1))
    done_keys = set()
    if os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line)
            done_keys.add((r["suite"], r["task"], r["episode"]))
    jobs = []
    for i in ([int(x) for x in a.tasks.split(",")] if a.tasks else range(10)):      # round-robin over the cells
        for st in a.sets.split(","):
            for su in a.suites.split(","):
                name = su + SETS[st]
                done_here = [e for e in eps if (name, i, e) in done_keys]
                if len(done_here) == len(eps):
                    continue
                # a task's episodes always run in order in one env (the env's random state follows the sequence)
                jobs.append((name, i, eps, a.plans, a.practice, a.dev_seed, a.v))
                for e in done_here:
                    done_keys.discard((name, i, e))
    if os.path.exists(a.out):
        redo = {(j[0], j[1]) for j in jobs}
        keep = [l for l in open(a.out) if (json.loads(l)["suite"], json.loads(l)["task"]) not in redo]
        open(a.out, "w").writelines(keep)
    t0 = time.time()
    n = 0
    with open(a.out, "a") as f:
        it = map(run_task, jobs) if a.workers <= 1 else mp.Pool(a.workers, maxtasksperchild=1).imap_unordered(run_task, jobs)
        for res in it:
            for r in res:
                r.pop("trace", None) if not a.v else None
                f.write(json.dumps(r) + "\n")
            f.flush()
            n += 1
            ok = sum(r["success"] for r in res)
            print(f"[{time.time() - t0:6.0f}s] {n}/{len(jobs)} {res[0]['suite']}[{res[0]['task']}] {ok}/{len(res)}"
                  + ("" if ok == len(res) else f"  e.g. {next(r['error'] for r in res if not r['success'])}"), flush=True)


if __name__ == "__main__":
    main()
'''

# ---- vplan.py ---------------------------------------------------------------------------------------------------------
_V1["vplan"] = r'''"""gpt-6-luna plans from the cameras: per task, it sees the instruction and two camera images of a practice setup with
numbered segments (set-of-marks) plus what the depth camera measured for each segment. It names the entities by
segment numbers and lists the steps. It never sees simulator state, object names or goals."""
import os, sys, re, json, base64, argparse
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lpplan import ask

HERE = os.path.dirname(os.path.abspath(__file__))
PRACTICE = os.path.join(HERE, "practice")

KINDS = ("bowl, plate, mug, cup, ramekin, bottle, can, box, carton, jar, book, moka_pot, pan, fruit, other_object, "
         "basket, tray, caddy_compartment, cabinet_top, drawer, stove_burner, stove_knob, microwave, microwave_door, rack, table_spot")

SYSTEM = f"""You plan for a Franka Panda arm with a two-finger gripper at a table. The robot's own controller does all motion;
you only choose the steps and say which things they apply to.

For every TASK you get the instruction and what the robot's cameras see in a practice setup of that task:
IMAGE 1: the fixed camera that faces the robot across the table (the robot is at the top of this image).
IMAGE 2: the camera on the robot's hand, looking straight down (the top of this image is the far side of the table,
away from the robot, so it is turned 180 degrees from IMAGE 1).
IMAGE 3 (when given): close-up views of single objects (two views of each, side by side), taken by the hand camera;
use them to read labels and recognise objects. The numbers are the same segments. Products here need not look like
the real brands: compare with the REFERENCE CARDS (label colours, text, cap, shape, size) and decide from that.
Both images show the same numbered segments (marks), outlined, found by the robot's depth camera. A segment can be a
whole object or only part of one (a bowl's rim and its inside, the faces of a box, a drawer handle, a stove's burner
and knob). A table lists for each segment its colour, centre (cm, x grows toward the camera of IMAGE 1, y grows to
the right of IMAGE 1), height above the table and extent.

Answer for each task: first a line "SEEN:" naming every object in IMAGE 3 by its marks with what you can read or see
on it (e.g. "SEEN: 16 can, blue label, text 'SOUP'; 12 grey bottle, green cap; ..."), then the entities the steps
need, then the steps.
Entity line:  NAME = KIND: mark, mark, ...      (NAME is a capital letter; list every mark that belongs to that thing)
KIND is one of: {KINDS}.
Steps (one per line, in braces):
{{pick(X)}}                  grasp movable object X (the hand must be empty)
{{place_on(Y)}}              put the held object on Y (plate, bowl, tray, stove_burner, cabinet_top, rack, another object)
{{place_in(Y)}}              put the held object into container Y (basket, bowl, drawer, microwave, caddy_compartment)
{{place_next_to(Y, DIR)}}    put the held object on the table beside Y; DIR is left, right, front or back
{{open(D)}} / {{close(D)}}     D is a drawer (its front and handle marks) or a microwave_door
{{turn_on(K)}} / {{turn_off(K)}} K is the stove_knob of the stove
{{push(X, Y, DIR)}}          move X along the table to the DIR side of Y (the controller may lift it)

Rules:
1. Do exactly what the instruction asks, in a sensible order, nothing else. Read it literally: it may ask for a
   different object, drawer, place or state than the scene suggests is usual.
2. Directions are as seen in IMAGE 1: left/right are IMAGE 1's left/right; front means nearer the camera of IMAGE 1
   (lower in that image); back/behind means farther from it (toward the robot). "Left plate" = the plate on the left
   of IMAGE 1. Drawers: top, middle, bottom by height.
3. Use the images to recognise things; use the table to check sizes and positions (between, next to, on top of, left of).
   An object resting on another (a bowl on a box, a mug on a plate) is a separate entity: give only its own marks.
4. A drawer must be opened before something is put into it: write {{open(D)}} before {{place_in(D)}}, even if it looks
   open (the step is skipped if it is). Close a drawer or door only if asked; then write {{close(...)}} at the end.
5. "Turn on/off the stove" -> turn_on/turn_off with the knob. Always write the step asked for.
6. "On the stove" means on its burner (stove_burner). "On top of the cabinet" (or "of the drawer") -> cabinet_top: the
   flat horizontal top face of the cabinet itself (the table lists it as a flat horizontal surface at the cabinet's
   full height), never a rack or anything standing behind or on the cabinet.
   A drawer entity is that drawer's handle marks (plus its front panel if it is a separate mark), not the cabinet body.
   "In the top/middle/bottom layer (or drawer) of the cabinet" means inside that drawer: the object's top is lower
   than the cabinet's top surface. "On (top of) the cabinet" means resting on the cabinet's top surface: the object's
   bottom is at the cabinet's top height. Use the heights in the table to tell them apart.
7. Two objects into or onto the same place: one place step each; the controller spreads them out.
8. If a named object seems missing, the scene may have changed: an object can be swapped for one of another colour,
   size or shape while the instruction keeps the old words. Then use the object that stands in for it (same kind if
   possible, otherwise the movable object the rest of the instruction does not use). Never leave out a step.
   Colours can be changed on purpose (a sauce bottle may come green, a box red): name products by their shape, size
   (the table's height and extents) and label text first, and by colour only last. Compare sizes with the reference
   cards: e.g. a BBQ sauce bottle is short and slim, a salad dressing bottle is taller and wider, ketchup is in between.
9. Fixtures (cabinet, stove, rack, microwave, basket, caddy) are not picked up.
10. Containers with parts (a caddy's compartments, a rack's slots): give only the marks of the part meant (e.g. the
   back compartment's own walls and floor; the rack's topmost bar where a bottle would rest).
11. A thing to pick is a separate object standing on the table or on or in something else, never a piece of a fixture
   (a caddy's walls or compartments, a cabinet's side, a drawer front, the stove's body). If the named object is not
   there, rule 8 applies: use the free-standing object that stands in for it.
12. The marks of each entity must be exactly the marks your SEEN line gives that object (or that fixture part).

Answer format: for every task a line "### TASK <id>", then its SEEN line, its entity lines, its steps. Nothing else."""


def img_url(path, q=90):
    im = cv2.imread(path)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, q])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()


CATALOG = os.path.join(HERE, "catalog", "catalog.png")


def build_user(keys):
    content = []
    if os.path.exists(CATALOG):
        content.append({"type": "text", "text": "REFERENCE CARDS: how the products named in instructions look in this simulator "
                        "(two views each, from the original training scenes; other objects may also appear in the pictures)."})
        content.append({"type": "image_url", "image_url": {"url": img_url(CATALOG), "detail": "high"}})
    content.append({"type": "text", "text": f"{len(keys)} tasks follow."})
    for k in keys:
        meta = json.load(open(os.path.join(PRACTICE, k + ".json")))
        nimg = 3 if os.path.exists(os.path.join(PRACTICE, f"{k}-v2.png")) else 2
        content.append({"type": "text", "text": f"### TASK {k}\nINSTRUCTION: {meta['instruction']}\nIMAGE 1, IMAGE 2" + (", IMAGE 3:" if nimg == 3 else ":")})
        for vi in range(nimg):
            content.append({"type": "image_url", "image_url": {"url": img_url(os.path.join(PRACTICE, f"{k}-v{vi}.png")), "detail": "high"}})
        content.append({"type": "text", "text": "SEGMENTS (number: colour, centre x,y cm, top height, extents):\n" + meta["table"]})
    return content


def seen_groups(body):
    """The SEEN line as groups of marks (one group per thing named)."""
    m = re.search(r"^\s*SEEN:\s*(.+)$", body, flags=re.M)
    if not m:
        return []
    groups = []
    for part in re.split(r";", m.group(1)):
        lead = re.match(r"\s*([\d,\s\-–]+)", part)
        if not lead:
            continue
        nums = set()
        for a, b in re.findall(r"(\d+)\s*[\-–]\s*(\d+)", lead.group(1)):
            nums.update(range(int(a), int(b) + 1))
        nums.update(int(x) for x in re.findall(r"\d+", re.sub(r"\d+\s*[\-–]\s*\d+", "", lead.group(1))))
        if nums:
            groups.append(nums)
    return groups


def parse(text):
    out = {}
    parts = re.split(r"^\s*#+\s*TASK\s+(\S+)\s*$", text or "", flags=re.M)
    for k in range(1, len(parts) - 1, 2):
        body = parts[k + 1]
        ents, steps = {}, []
        for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*([a-z_ ]+?)\s*:\s*([\d,\s]+)\s*$", body, flags=re.M):
            ents[m.group(1)] = dict(kind=m.group(2).strip(), marks=[int(x) for x in re.findall(r"\d+", m.group(3))])
        for cmd in re.findall(r"\{([^{}]+)\}", body):
            mm = re.match(r"\s*([a-z_]+)\s*\((.*)\)\s*$", cmd)
            if mm:
                steps.append([mm.group(1)] + [a.strip().strip("'\"") for a in mm.group(2).split(",") if a.strip()])
        out[parts[k]] = dict(entities=ents, steps=steps, seen=[sorted(g) for g in seen_groups(body)])
    return out


ARGS = {"pick": 1, "place_on": 1, "place_in": 1, "place_next_to": 2, "open": 1, "close": 1, "turn_on": 1, "turn_off": 1, "push": 3}


def check(plan):
    errs, held = [], None
    for st in plan["steps"]:
        op, args = st[0], st[1:]
        if op not in ARGS or len(args) != ARGS[op]:
            errs.append(f"bad step {st}")
            continue
        for a in args:
            if a not in ("left", "right", "front", "back") and a not in plan["entities"]:
                errs.append(f"step {st}: unknown entity {a}")
        if op == "pick":
            if held:
                errs.append(f"pick while holding {held}")
            held = args[0]
        elif op.startswith("place"):
            if not held:
                errs.append(f"{op} with empty hand")
            held = None
        elif held and op != "push":
            errs.append(f"{op} while holding {held}")
    if held:
        errs.append("ends holding")
    # a thing to pick must be one thing of the SEEN line (its marks all inside one named group)
    groups = [set(g) for g in plan.get("seen", [])]
    if groups:
        for st in plan["steps"]:
            if st[0] == "pick" and st[1] in plan["entities"]:
                mk = set(plan["entities"][st[1]]["marks"])
                if not any(mk <= g for g in groups):
                    errs.append(f"{st[1]}'s marks {sorted(mk)} are not one object of the SEEN line")
    return errs


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--keys", required=True, help="comma list of suite-task keys")
    ap.add_argument("--out", required=True)
    ap.add_argument("--effort", default="medium")
    a = ap.parse_args()
    keys = a.keys.split(",")
    text, rec = ask(SYSTEM, build_user(keys), max_tokens=32000, effort=a.effort, timeout=900)
    plans = parse(text)
    allp = json.load(open(a.out)) if os.path.exists(a.out) else {}
    for k in keys:
        p = plans.get(k)
        if p is None:
            print(k, "MISSING")
            continue
        p["errors"] = check(p)
        allp[k] = p
        print(k, p["entities"], p["steps"], p["errors"] or "")
    json.dump(allp, open(a.out, "w"), indent=1)
    print("call", rec["call"], rec["seconds"], "s", rec["prompt_tokens"], "in", rec["completion_tokens"], "out")
'''

# ---- lpplan.py --------------------------------------------------------------------------------------------------------
_V1["lpplan"] = r'''"""Scene description for gpt-6-luna and plan parsing (K9D planner on the real LIBERO / LIBERO-Pro simulator).

The planner sees: the instruction, every object and fixture with its type, position, size and what it rests on
or is inside, open/closed and on/off states, and the named places of the scene. It never sees the goal."""
import json, os, re, time, urllib.request, ssl
import numpy as np

from skills import Geo, cloud

MODEL = os.environ.get("K9D_MODEL", "gpt-6-luna")      # the planner; gpt-6.2-sol only where the user allowed it
CALL_LOG = os.environ.get("K9D_CALL_LOG", "/home/claude/k9d_tests/live2/calls.txt")
USAGE_LOG = os.environ.get("K9D_USAGE_LOG", "/home/claude/libero/k9lp/usage.jsonl")
REPLY_LOG = os.environ.get("K9D_REPLY_LOG", "/home/claude/libero/k9lp/replies.txt")


def words(cls):
    return re.sub(r"(?<!^)(?=[A-Z])", " ", cls).lower().replace("  ", " ").strip()


def cm(v):
    return f"({v[0] * 100:.0f}, {v[1] * 100:.0f}, {v[2] * 100:.0f})"


def describe(env, ep_id):
    E = env.env
    geo = Geo(env)
    lines = [f"### EPISODE {ep_id}", f"INSTRUCTION: {env.language_instruction.strip()}"]
    lines.append("OBJECTS (movable; position = center of the bottom in cm; size = width x depth x height cm):")
    boxes = {}
    for n in list(E.objects_dict) + list(E.fixtures_dict):
        P = cloud(geo, n, 3)
        boxes[n] = (P.min(0), P.max(0), P)
    sites = {k: v for k, v in E.object_sites_dict.items()}
    for n in E.objects_dict:
        lo, hi, P = boxes[n]
        ctr = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        rel = []
        # rests on: another object or fixture just under this one
        foot = P[P[:, 2] < lo[2] + 0.01][:, :2]
        for m, (lo2, hi2, P2) in boxes.items():
            if m == n:
                continue
            near = P2[(np.abs(P2[:, 2] - lo[2]) < 0.025)]
            if len(near) and len(foot):
                d = np.min(np.linalg.norm(near[:, None, :2] - foot[None, :: max(1, len(foot) // 40), :], axis=2))
                if d < 0.01 and hi2[2] < hi[2]:
                    rel.append(f"on {m}")
        pos = E.sim.data.body_xpos[E.obj_body_id[n]]
        for s, so in sites.items():
            if "init_region" in s or not hasattr(so, "in_box"):
                continue
            try:
                sid = E.sim.model.site_name2id(s)
                inside = so.in_box(E.sim.data.site_xpos[sid], E.sim.data.site_xmat[sid].reshape(3, 3), pos)
            except Exception:
                inside = False
            if inside and ("contain" in s or "region" in s) and ("drawer" in s or "contain" in s or "heating" in s or s.endswith(("top_region", "middle_region", "bottom_region"))):
                rel.append(f"inside {s}")
        size = (hi - lo) * 100
        lines.append(f"- {n}: {words(type(E.objects_dict[n]).__name__)}, at {cm(ctr)}, size {size[0]:.0f}x{size[1]:.0f}x{size[2]:.0f}"
                     + (f", {'; '.join(sorted(set(rel)))}" if rel else ""))
    lines.append("FIXTURES (do not move):")
    for n in E.fixtures_dict:
        lo, hi, P = boxes[n]
        ctr = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        st = []
        os_ = E.object_states_dict.get(n)
        o = E.fixtures_dict[n]
        if hasattr(o, "turn_on"):
            st.append("ON" if os_.turn_on() else "OFF")
        if type(o).__name__ == "Microwave":
            st.append("door OPEN" if os_.is_open() else "door CLOSED")
        size = (hi - lo) * 100
        lines.append(f"- {n}: {words(type(o).__name__)}, at {cm(ctr)}, size {size[0]:.0f}x{size[1]:.0f}x{size[2]:.0f}" + (f", {', '.join(st)}" if st else ""))
    lines.append("PLACES (named spots; center in cm):")
    init_zones = {a[2] for a in E.parsed_problem.get("initial_state", []) if len(a) == 3 and a[0].lower() == "on"}
    for s, so in sites.items():
        if "init_region" in s:
            continue
        if getattr(so, "parent_name", None) is None and s in init_zones:
            continue                                     # where objects were placed at the start: not a goal spot
        try:
            sid = E.sim.model.site_name2id(s)
            p = E.sim.data.site_xpos[sid]
        except Exception:
            continue
        extra = ""
        if getattr(so, "joints", None):
            stt = E.object_states_dict[s]
            extra = ", drawer OPEN" if stt.is_open() else ", drawer CLOSED"
        lines.append(f"- {s}: at {cm(p)}{extra}")
    return "\n".join(lines)


SYSTEM = """You plan for a Franka Panda arm with a two-finger gripper working at a table in a simulator.
You get one or more EPISODES. Each has an INSTRUCTION and the exact scene: every movable object, every fixture,
their positions (x grows away from the robot, y grows to the robot's left, z is height; all in cm), what each
object rests on or is inside, open/closed and on/off states, and the named PLACES of the scene.
Your job is only to choose the steps; the robot's own controller does all motion.

Steps (one per line, each in braces, names copied exactly from the scene):
{pick(OBJECT)}                 grasp a movable object (the hand must be empty)
{place_on(TARGET)}             put the held object on an object or on a named PLACE
{place_in(TARGET)}             put the held object into a container PLACE (basket, drawer, microwave, caddy compartment)
{open(DRAWER_PLACE)}           open a drawer, named by its place, e.g. wooden_cabinet_1_top_region
{close(DRAWER_PLACE or DOOR)}  close a drawer (its place) or a door (the microwave name)
{turn_on(STOVE)} / {turn_off(STOVE)}
{push(OBJECT, PLACE)}          slide a plate along the table to a place (plates cannot be lifted)

Rules:
R1. Do exactly what the instruction asks, in a sensible order, and nothing else. Read the instruction literally:
    it may ask for a different object, drawer, place or state than the scene suggests is usual.
R2. Match each thing the instruction names to the scene by its type words (a "bowl" is an object whose type says
    bowl; "the cabinet" is the cabinet fixture; "the stove" is the stove). Words like big, yellow, red, white,
    akita may be part of a type; a single object of the named kind is the one meant.
R3. Spatial words decide between objects of the same kind: use the "on ..." / "inside ..." facts first, then the
    coordinates ("between A and B" = the one whose x,y lies between them; "next to A" = the closest one to A;
    "table center" = the one nearest the middle of the objects; "not between ..." = the other one).
    LEFT/RIGHT in instructions are as seen by the camera that faces the robot across the table: "left" means the
    smaller y, "right" the larger y (the camera's left is the robot's right).
R4. Containers: "in/into/inside" a basket, drawer, microwave or caddy compartment -> place_in with that container's
    place. "on/onto/on top of" -> place_on with the object, or with the place that names that surface (a stove's
    cook_region, a cabinet's top_side, a rack's top_region, a table's ..._region for "front of", "left of", "right of").
R5. A closed drawer must be opened before something is put into it. Close a drawer or door only if asked.
    Always write an open step before putting something into a drawer (it is skipped if the drawer is already open).
R6. "Turn on/switch on" -> turn_on; "turn off/switch off" -> turn_off. Always write the step the instruction asks
    for, even if the scene already shows that state: the same plan is reused on other starting scenes, and the
    controller skips a step that is already done.
R7. Plates are moved with push(plate, place) when they must slide along the table; to put a plate on top of
    something else, use pick and place_on.
R8. Two objects onto the same place: place each with its own place_on step; the controller spreads them out.
R9. Never leave out a step because a named object seems missing. Scenes are sometimes changed: an object can be
    swapped for one with another color, size or shape while the instruction keeps the old words. Then the object
    meant is the movable object that stands in for it: the same kind if there is one (e.g. "the yellow and white
    mug" -> the only mug-like object left), otherwise the movable object the rest of the instruction does not use.
R10. When several objects fit the words, prefer the one whose type adds no color the instruction does not say
    ("the white mug" is a plain porcelain mug, not a "white yellow mug").

Answer format: for every episode, a line "### EPISODE <id>" followed by its steps, nothing else."""


def parse_plans(text):
    out = {}
    parts = re.split(r"^\s*#+\s*EPISODE\s+(\S+)\s*$", text or "", flags=re.M)
    for k in range(1, len(parts) - 1, 2):
        steps = []
        for cmd in re.findall(r"\{([^{}]+)\}", parts[k + 1]):
            m = re.match(r"\s*([a-z_]+)\s*\((.*)\)\s*$", cmd)
            if not m:
                continue
            args = [a.strip().strip("'\"") for a in m.group(2).split(",") if a.strip()]
            steps.append([m.group(1)] + args)
        out[parts[k]] = steps
    return out


VALID = {"pick": 1, "place_on": 1, "place_in": 1, "open": 1, "close": 1, "turn_on": 1, "turn_off": 1, "push": 2}


def check_plan(env, steps):
    E = env.env
    names = set(E.objects_dict) | set(E.fixtures_dict) | set(E.object_sites_dict)
    errs = []
    held = None
    for i, st in enumerate(steps):
        op, args = st[0], st[1:]
        if op not in VALID or len(args) != VALID[op]:
            errs.append(f"step {i + 1} {st}: unknown step or wrong number of names")
            continue
        for a in args:
            if a not in names:
                errs.append(f"step {i + 1}: '{a}' is not in the scene")
        if op == "pick":
            if held:
                errs.append(f"step {i + 1}: the hand already holds {held}")
            held = args[0]
        elif op in ("place_on", "place_in"):
            if not held:
                errs.append(f"step {i + 1}: nothing is held")
            held = None
        elif held:
            errs.append(f"step {i + 1}: {op} needs an empty hand (holding {held})")
    if held:
        errs.append(f"the plan ends still holding {held}")
    return errs


def _count_call():
    try:
        n = int(open(CALL_LOG).read().strip() or 0)
    except Exception:
        n = 0
    open(CALL_LOG, "w").write(str(n + 1))
    return n + 1


def ask(system, user, max_tokens=32000, effort="medium", timeout=420):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    body = {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_completion_tokens": max_tokens, "reasoning_effort": effort}
    n = _count_call()
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}, method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    u = data.get("usage") or {}
    rec = {"call": n, "seconds": round(time.time() - t0, 1), "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
           "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"), "effort": effort,
           "finish": data["choices"][0].get("finish_reason"), "phase": "libero-pro-real", "model": MODEL}
    with open(USAGE_LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    text = data["choices"][0]["message"].get("content") or ""
    with open(REPLY_LOG, "a") as f:
        f.write(f"\n===== call {n} ({rec['seconds']} s)\n{text}\n")
    return text, rec
'''

# ---- vpractice.py -----------------------------------------------------------------------------------------------------
_V1["vpractice"] = r'''"""Practice look: before a task's trials, K9D looks once at a practice setup of that task (the simulator's own random
setup from the task file, NOT one of the 50 official test setups). Saves the segmented view and set-of-marks images."""
import os, sys, json, argparse
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from libero.libero import benchmark, get_libero_path
from libero.libero.envs import OffScreenRenderEnv
import vscene, vinspect
import perceive as pc

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "practice")
PRACTICE_SEED = 20261129


def make_env(suite, i, res=256, horizon=None):
    s = benchmark.get_benchmark_dict()[suite]()
    t = s.get_task(i)
    env = OffScreenRenderEnv(bddl_file_name=os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file),
                             camera_heights=res, camera_widths=res, camera_depths=True, **({"horizon": horizon} if horizon else {}))
    return env, s, t


def practice(suite, i):
    np.random.seed(PRACTICE_SEED + i)
    env, s, t = make_env(suite, i, horizon=20000)      # practice only: the arm may look around for long
    env.seed(PRACTICE_SEED + i)
    env.reset()
    pc.quiet_cameras(env)
    for _ in range(10):
        env.step([0, 0, 0, 0, 0, 0, -1])
    obs = pc.render_obs(env)
    sim = env.env.sim
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    key = f"{suite}-{i}"
    os.makedirs(OUT, exist_ok=True)
    np.savez_compressed(os.path.join(OUT, key + ".npz"), P=sc.P, C=sc.C, lab=sc.lab, table_z=sc.table_z,
                        blo=sc.bounds[0], bhi=sc.bounds[1])
    for vi in range(2):
        cv2.imwrite(os.path.join(OUT, f"{key}-v{vi}.png"), cv2.cvtColor(sc.som(vi, scale=3), cv2.COLOR_RGB2BGR))
    sheet = vinspect.inspect(env, sc, obs)
    if sheet is not None:
        cv2.imwrite(os.path.join(OUT, f"{key}-v2.png"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    meta = dict(key=key, instruction=env.language_instruction.strip(), table=sc.table_text(), nseg=len(sc.segs))
    json.dump(meta, open(os.path.join(OUT, key + ".json"), "w"))
    env.close()
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--suites", required=True)
    ap.add_argument("--tasks", default="0,1,2,3,4,5,6,7,8,9")
    a = ap.parse_args()
    for su in a.suites.split(","):
        for i in [int(x) for x in a.tasks.split(",")]:
            try:
                m = practice(su, i)
                print(m["key"], m["nseg"], m["instruction"], flush=True)
            except Exception as e:
                print(f"{su}-{i} FAILED {type(e).__name__}: {e}", flush=True)
'''

# ---- perceive.py ------------------------------------------------------------------------------------------------------
_V1["perceive"] = r'''"""K9D vision: what the robot knows about the scene comes only from its two cameras (the fixed agentview camera and
the wrist camera, RGB + depth), the camera calibration and its own joint angles. No object poses, shapes, names or
goals are read from the simulator."""
import numpy as np
from scipy.spatial import cKDTree

CAMS = ("agentview", "robot0_eye_in_hand")


def _real_depth(sim, d):
    ext = sim.model.stat.extent
    far = sim.model.vis.map.zfar * ext
    near = sim.model.vis.map.znear * ext
    return near / (1.0 - d * (1.0 - near / far))


def capture(sim, cam, H=512, W=512):
    """RGB (H,W,3) uint8, depth in metres (H,W), intrinsics K, camera-to-world 4x4 (OpenCV axes)."""
    rgb, d = sim.render(camera_name=cam, width=W, height=H, depth=True)
    rgb = rgb[::-1].copy()
    d = _real_depth(sim, d[::-1].copy())
    m = sim.model._model
    cid = m.camera(cam).id
    fovy = float(m.cam_fovy[cid])
    f = 0.5 * H / np.tan(fovy * np.pi / 360)
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])
    Rc = sim.data.cam_xmat[cid].reshape(3, 3)
    T = np.eye(4)
    T[:3, :3] = Rc @ np.diag([1.0, -1.0, -1.0])
    T[:3, 3] = sim.data.cam_xpos[cid]
    return dict(cam=cam, rgb=rgb, depth=d, K=K, T=T, H=H, W=W)


def _intrinsics(sim, cam, H, W):
    m = sim.model._model
    cid = m.camera(cam).id
    f = 0.5 * H / np.tan(float(m.cam_fovy[cid]) * np.pi / 360)
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])
    Rc = sim.data.cam_xmat[cid].reshape(3, 3)
    T = np.eye(4)
    T[:3, :3] = Rc @ np.diag([1.0, -1.0, -1.0])
    T[:3, 3] = sim.data.cam_xpos[cid]
    return K, T


def from_obs(sim, obs, cam):
    """A view from the benchmark's own observation (the env's camera image and depth at its resolution).
    Intrinsics and extrinsics are the camera calibration (the wrist camera's pose follows the arm's joints)."""
    rgb = obs[cam + "_image"][::-1].copy()
    d = _real_depth(sim, obs[cam + "_depth"][..., 0][::-1].astype(np.float64))
    H, W = rgb.shape[:2]
    K, T = _intrinsics(sim, cam, H, W)
    return dict(cam=cam, rgb=rgb, depth=d, K=K, T=T, H=H, W=W)


def backproject(view, stride=1, max_depth=3.0):
    """World points (N,3), colours (N,3) and pixel coords (N,2) of a captured view."""
    H, W = view["H"], view["W"]
    vs, us = np.mgrid[0:H:stride, 0:W:stride]
    d = view["depth"][vs, us]
    ok = (d > 0.02) & (d < max_depth)
    us, vs, d = us[ok], vs[ok], d[ok]
    K = view["K"]
    x = (us - K[0, 2]) * d / K[0, 0]
    y = (vs - K[1, 2]) * d / K[1, 1]
    Pc = np.stack([x, y, d, np.ones_like(d)], axis=1)
    Pw = (view["T"] @ Pc.T).T[:, :3]
    return Pw, view["rgb"][vs, us].astype(np.float32) / 255.0, np.stack([us, vs], axis=1)


def project(view, P):
    """World points -> pixel coords (u, v) and depth in that camera."""
    Ti = np.linalg.inv(view["T"])
    Pc = (Ti @ np.c_[P, np.ones(len(P))].T).T[:, :3]
    z = Pc[:, 2]
    u = view["K"][0, 0] * Pc[:, 0] / z + view["K"][0, 2]
    v = view["K"][1, 1] * Pc[:, 1] / z + view["K"][1, 2]
    return np.stack([u, v], axis=1), z


_ROBOT_LOCAL = {}


def robot_cloud(sim, step=0.012):
    """Surface points of the robot's own links at its current joint angles (from the robot's own model). Each link's
    points in its own frame are worked out once (4 mm apart at most), then only moved to where the link is now."""
    m, d = sim.model._model, sim.data._data
    key = (id(m), m.ngeom)
    if key not in _ROBOT_LOCAL:
        _ROBOT_LOCAL.clear()
        _ROBOT_LOCAL[key] = _robot_local(m, step)
    out = []
    for g, v in _ROBOT_LOCAL[key]:
        out.append(v @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g])
    return np.concatenate(out) if out else np.zeros((0, 3))


def _robot_local(m, step):
    import mujoco
    res = []
    for g in range(m.ngeom):
        b = m.body(m.geom_bodyid[g]).name
        if not (b.startswith("robot0_") or b.startswith("gripper0_") or b.startswith("mount0")):
            continue
        R, c = np.eye(3), np.zeros(3)
        t = m.geom_type[g]
        if t == mujoco.mjtGeom.mjGEOM_MESH:
            k = m.geom_dataid[g]
            a, n = m.mesh_vertadr[k], m.mesh_vertnum[k]
            v = m.mesh_vert[a:a + n]
            f0, nf = m.mesh_faceadr[k], m.mesh_facenum[k]
            F = m.mesh_face[f0:f0 + nf]
            # vertices plus face centres and edge midpoints: flat faces of big links have few vertices
            tri = v[F]
            extra = [tri.mean(1), (tri[:, 0] + tri[:, 1]) / 2, (tri[:, 1] + tri[:, 2]) / 2, (tri[:, 0] + tri[:, 2]) / 2]
            # big triangles (flat faces of the hand and links): fill them with points about 8 mm apart
            el = np.max(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2), axis=1)
            kk_all = np.minimum(np.ceil(el / 0.008).astype(int), 20)
            for kk in np.unique(kk_all[kk_all >= 3]):
                big = tri[kk_all == kk]
                ab = np.array([(i_ / kk, j_ / kk) for i_ in range(kk + 1) for j_ in range(kk + 1 - i_)])
                w0 = (1 - ab[:, 0] - ab[:, 1])[None, :, None]
                extra.append((big[:, None, 0] * w0 + big[:, None, 1] * ab[None, :, 0, None] + big[:, None, 2] * ab[None, :, 1, None]).reshape(-1, 3))
            v = np.concatenate([v] + extra)
            v = np.unique(np.round(v / 0.004).astype(np.int64), axis=0) * 0.004
            res.append((g, v))
        else:
            s = m.geom_size[g]
            if t == mujoco.mjtGeom.mjGEOM_BOX:
                hs = s
            elif t in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
                hs = np.array([s[0], s[0], s[1] + (s[0] if t == mujoco.mjtGeom.mjGEOM_CAPSULE else 0)])
            elif t == mujoco.mjtGeom.mjGEOM_SPHERE:
                hs = np.array([s[0]] * 3)
            else:
                continue
            k = [max(2, int(np.ceil(2 * h / step)) + 1) for h in hs]
            gx, gy, gz = np.meshgrid(*[np.linspace(-1, 1, kk) for kk in k], indexing="ij")
            pts = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], 1) * hs
            res.append((g, pts))
    return res


def robot_mask(sim, P, margin=0.014):
    """True for points on the robot itself (self-filtering with the robot's own model and joint angles)."""
    Rb = robot_cloud(sim)
    if not len(Rb) or not len(P):
        return np.zeros(len(P), bool)
    d, _ = cKDTree(Rb).query(P, k=1, distance_upper_bound=margin)
    return np.isfinite(d)


def table_height(P):
    """Height of the main support plane: the most populated horizontal layer of points in front of the robot."""
    z = P[:, 2]
    hist, edges = np.histogram(z, bins=np.arange(-0.2, 1.6, 0.003))
    k = int(np.argmax(hist))
    sel = (z > edges[k] - 0.004) & (z < edges[k + 1] + 0.004)
    return float(np.median(z[sel]))


def voxel(P, C, size=0.004):
    key = np.floor(P / size).astype(np.int64)
    _, idx = np.unique(key, axis=0, return_index=True)
    return P[idx], C[idx]


def clusters(P, C, eps=0.011, min_pts=12):
    """Connected components of a point set (Euclidean distance below eps)."""
    if not len(P):
        return []
    tree = cKDTree(P)
    pairs = tree.query_pairs(eps, output_type="ndarray")
    parent = np.arange(len(P))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    roots = np.array([find(i) for i in range(len(P))])
    out = []
    for r in np.unique(roots):
        idx = np.where(roots == r)[0]
        if len(idx) >= min_pts:
            out.append(idx)
    return out


def quiet_cameras(env):
    """Stop the env from rendering camera observations at every step (pure compute saving: the policy renders the
    same cameras, at the same resolution, only at the moments it looks)."""
    E = env.env
    names = [n for n in E._observables if n.endswith("_image") or n.endswith("_depth")]
    for n in names:
        E.modify_observable(observable_name=n, attribute="enabled", modifier=False)
        E.modify_observable(observable_name=n, attribute="active", modifier=False)
    E._cam_res = (E.camera_heights[0], E.camera_widths[0])
    return names


def render_obs(env, cams=CAMS):
    """The camera part of an observation, rendered now exactly as the env's camera sensors do (raw orientation)."""
    E = env.env
    H, W = getattr(E, "_cam_res", (E.camera_heights[0], E.camera_widths[0]))
    out = {}
    for c in cams:
        rgb, d = E.sim.render(camera_name=c, width=W, height=H, depth=True)
        out[c + "_image"] = rgb
        out[c + "_depth"] = d[..., None]
    return out
'''

# ---- vscene.py --------------------------------------------------------------------------------------------------------
_V1["vscene"] = r'''"""Scene from the robot's cameras: table plane, segments of what stands on it, and set-of-marks images for the VLM."""
import numpy as np
import cv2
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

import perceive as pc

VOX = 0.004


def lab(C):
    return cv2.cvtColor(C.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_RGB2LAB).reshape(-1, 3)


def color_name(rgb):
    r, g, b = rgb
    hsv = cv2.cvtColor(np.uint8([[np.clip(np.asarray(rgb) * 255, 0, 255)]]), cv2.COLOR_RGB2HSV)[0, 0]
    h, s, v = int(hsv[0]) * 2, hsv[1] / 255.0, hsv[2] / 255.0
    if v < 0.18:
        return "black"
    if s < 0.18:
        return "white" if v > 0.8 else ("light gray" if v > 0.55 else ("gray" if v > 0.3 else "dark gray"))
    if s < 0.35 and 20 <= h < 50 and v > 0.6:
        return "beige"
    names = [(15, "red"), (40, "orange"), (65, "yellow"), (160, "green"), (195, "cyan"), (255, "blue"), (290, "purple"), (340, "pink"), (361, "red")]
    for lim, nm in names:
        if h < lim:
            if nm in ("orange", "red") and v < 0.55:
                return "brown" if nm == "orange" else "dark red"
            if nm == "orange" and s < 0.55:
                return "tan"
            return nm
    return "red"


from numba import njit


@njit(cache=True)
def _find(par, a):
    r = a
    while par[r] != r:
        r = par[r]
    while par[a] != r:
        nx = par[a]
        par[a] = r
        a = nx
    return r


@njit(cache=True)
def _felz(n, ea, eb, w, k):
    """Graph segmentation (Felzenszwalb-Huttenlocher) over voxels; edges must be sorted by weight."""
    par = np.arange(n)
    size = np.ones(n)
    internal = np.zeros(n)
    for i in range(len(w)):
        ra = _find(par, ea[i])
        rb = _find(par, eb[i])
        if ra == rb:
            continue
        if w[i] <= min(internal[ra] + k / size[ra], internal[rb] + k / size[rb]):
            if size[ra] < size[rb]:
                ra, rb = rb, ra
            par[rb] = ra
            size[ra] += size[rb]
            internal[ra] = w[i]
    out = np.empty(n, np.int64)
    for i in range(n):
        out[i] = _find(par, i)
    return out


def _components(n, pairs):
    if not len(pairs):
        return np.arange(n)
    A = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    return connected_components(A, directed=False)[1]


class Scene:
    """Built from one observation (list of captured views). Points are in world coordinates (m)."""

    def __init__(self, sim, views, table_z=None, bounds=None, keep_robot=False):
        self.views = views
        Ps, Cs, Vs, UVs = [], [], [], []
        for vi, v in enumerate(views):
            P, C, uv = pc.backproject(v, stride=v.get("stride", 1))
            Ps.append(P); Cs.append(C); UVs.append(uv); Vs.append(np.full(len(P), vi))
        P, C, V, UV = np.concatenate(Ps), np.concatenate(Cs), np.concatenate(Vs), np.concatenate(UVs)
        self.table_z = pc.table_height(P) if table_z is None else table_z
        tz = self.table_z
        if bounds is None:
            onp = P[np.abs(P[:, 2] - tz) < 0.004]
            lo, hi = np.percentile(onp[:, :2], 0.5, axis=0), np.percentile(onp[:, :2], 99.5, axis=0)
            bounds = (lo - 0.12, hi + 0.12)
        self.bounds = bounds
        keep = (P[:, 2] > tz + 0.004) & (P[:, 2] < tz + 0.75)
        keep &= np.all(P[:, :2] > bounds[0], axis=1) & np.all(P[:, :2] < bounds[1], axis=1)
        # only what the arm can reach: within 0.95 m of its own base, in front of it
        b = np.asarray(sim.data.body_xpos[sim.model.body_name2id("robot0_base")][:2])
        keep &= (np.linalg.norm(P[:, :2] - b, axis=1) < 0.95) & (P[:, 0] > b[0] + 0.12)
        idx = np.where(keep)[0]
        if not keep_robot and len(idx):
            idx = idx[~pc.robot_mask(sim, P[idx])]
        self.raw = dict(P=P[idx], C=C[idx], V=V[idx], UV=UV[idx])
        # voxel grid
        key = np.floor(P[idx] / VOX).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        inv = inv.ravel()
        nv = len(first)
        cnt = np.bincount(inv, minlength=nv).astype(float)
        self.P = np.stack([np.bincount(inv, P[idx][:, k], nv) for k in range(3)], 1) / cnt[:, None]
        self.C = np.stack([np.bincount(inv, C[idx][:, k], nv) for k in range(3)], 1) / cnt[:, None]
        self.inv = inv
        self.lab = np.full(nv, -1)
        self.segs = {}

    # ---------------------------------------------------------- segmentation
    def segment(self, eps=0.0075, kfelz=200.0, min_seg=40, min_keep=12):
        P, C = self.P, self.C
        n = len(P)
        if n == 0:
            return self
        tree = cKDTree(P)
        pairs = tree.query_pairs(eps, output_type="ndarray")
        L = lab(C)
        dL = np.abs(L[pairs[:, 0], 0] - L[pairs[:, 1], 0]) * 0.3
        dab = np.linalg.norm(L[pairs[:, 0], 1:] - L[pairs[:, 1], 1:], axis=1)
        w = np.hypot(dL, dab)
        o = np.argsort(w, kind="stable")
        reg = _felz(n, pairs[o, 0].astype(np.int64), pairs[o, 1].astype(np.int64), w[o].astype(np.float64), float(kfelz))
        reg = np.unique(reg, return_inverse=True)[1].ravel()
        for _ in range(4):
            sizes = np.bincount(reg)
            small = sizes[reg] < min_seg
            if not small.any():
                break
            a, b = reg[pairs[:, 0]], reg[pairs[:, 1]]
            m = (a != b) & (small[pairs[:, 0]] | small[pairs[:, 1]])
            if not m.any():
                break
            # for each small region, the neighbour region it shares most edges with (prefer bigger neighbours)
            src = np.where(sizes[a[m]] < sizes[b[m]], a[m], b[m])
            dst = np.where(sizes[a[m]] < sizes[b[m]], b[m], a[m])
            ok = sizes[src] < min_seg
            src, dst = src[ok], dst[ok]
            if not len(src):
                break
            M = coo_matrix((np.ones(len(src)), (src, dst)), shape=(len(sizes), len(sizes))).tocsr()
            best = np.asarray(M.argmax(axis=1)).ravel()
            has = np.asarray(M.sum(axis=1)).ravel() > 0
            remap = np.arange(len(sizes))
            remap[has] = best[has]
            # resolve chains
            for _ in range(5):
                remap = remap[remap]
            reg = remap[reg]
        reg = np.unique(reg, return_inverse=True)[1].ravel()
        sizes = np.bincount(reg)
        # number segments: large first, front to back
        order = [r for r in np.argsort(-sizes) if sizes[r] >= min_keep]
        self.lab[:] = -1
        self.segs = {}
        cents = {r: P[reg == r].mean(0) for r in order}
        order.sort(key=lambda r: (-cents[r][0], cents[r][1]))
        for k, r in enumerate(order, start=1):
            m = reg == r
            self.lab[m] = k
        self._stats()
        return self

    def _stats(self):
        self.segs = {}
        for k in np.unique(self.lab[self.lab > 0]):
            m = self.lab == k
            Q, Cq = self.P[m], self.C[m]
            self.segs[int(k)] = dict(n=int(m.sum()), center=Q.mean(0), lo=Q.min(0), hi=Q.max(0),
                                     rgb=np.median(Cq, axis=0), cname=color_name(np.median(Cq, axis=0)))

    def points(self, ids):
        ids = [ids] if np.isscalar(ids) else list(ids)
        return self.P[np.isin(self.lab, ids)]

    def colors(self, ids):
        ids = [ids] if np.isscalar(ids) else list(ids)
        return self.C[np.isin(self.lab, ids)]

    # ---------------------------------------------------------- set-of-marks
    def label_image(self, vi):
        v = self.views[vi]
        img = np.zeros((v["H"], v["W"]), np.int32)
        sel = self.raw["V"] == vi
        uv = self.raw["UV"][sel]
        img[uv[:, 1], uv[:, 0]] = self.lab[self.inv[sel]]
        return img

    def som(self, vi, ids=None, scale=1.5):
        """The view's image with each segment outlined and numbered."""
        v = self.views[vi]
        lab_img = self.label_image(vi)
        st = v.get("stride", 1)
        if st > 1:
            lab_img = cv2.dilate(lab_img.astype(np.float32), np.ones((st + 1, st + 1))).astype(np.int32)
        H, W = int(v["H"] * scale), int(v["W"] * scale)
        img = cv2.resize(v["rgb"], (W, H), interpolation=cv2.INTER_CUBIC)
        lab_up = cv2.resize(lab_img.astype(np.float32), (W, H), interpolation=cv2.INTER_NEAREST).astype(np.int32)
        out = img.copy()
        rng = np.random.RandomState(7)
        pal = (rng.rand(512, 3) * 200 + 55).astype(np.uint8)
        ids = sorted(self.segs) if ids is None else ids
        labels = []
        for k in ids:
            m = (lab_up == k).astype(np.uint8)
            if m.sum() < 12:
                continue
            col = tuple(int(c) for c in pal[k])
            tint = out.copy()
            tint[m > 0] = (0.78 * out[m > 0] + 0.22 * np.array(col)).astype(np.uint8)
            out = tint
            cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(out, cs, -1, col, 1)
            dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
            y, x = np.unravel_index(np.argmax(dt), dt.shape)
            labels.append((k, x, y, col))
        for k, x, y, col in labels:
            t = str(k)
            fs = 0.5
            (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
            x0, y0 = int(np.clip(x - tw / 2, 0, W - tw - 2)), int(np.clip(y + th / 2, th + 2, H - 2))
            cv2.rectangle(out, (x0 - 2, y0 - th - 2), (x0 + tw + 1, y0 + 2), (0, 0, 0), -1)
            cv2.putText(out, t, (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255), 1, cv2.LINE_AA)
        return out

    def table_text(self):
        """One line per segment: what the cameras measured (for the planner)."""
        lines = []
        for k, s in sorted(self.segs.items()):
            lo, hi = s["lo"], s["hi"]
            c = s["center"]
            ext = hi - lo
            shape = ""
            if ext[2] < 0.015 and max(ext[0], ext[1]) > 0.06 and min(ext[0], ext[1]) > 0.04:
                shape = "flat horizontal surface, "
            elif ext[2] < 0.015 and min(ext[0], ext[1]) < 0.02:
                shape = "thin edge or strip, "
            elif min(ext[0], ext[1]) < 0.015 and ext[2] > 0.04:
                shape = "vertical face, "
            lines.append(f"{k}: {s['cname']}, {shape}center ({c[0]*100:.0f},{c[1]*100:.0f}) cm, top {(hi[2]-self.table_z)*100:.1f} cm,"
                         f" spans x {lo[0]*100:.0f}..{hi[0]*100:.0f} y {lo[1]*100:.0f}..{hi[1]*100:.0f} z {(lo[2]-self.table_z)*100:.1f}..{(hi[2]-self.table_z)*100:.1f}")
        return "\n".join(lines)


def observe(sim, cams=pc.CAMS, H=512, stride=1, obs=None):
    if obs is not None:
        views = []
        for c in cams:
            vw = pc.from_obs(sim, obs, c)
            vw["stride"] = stride
            views.append(vw)
        return views
    views = []
    for c in cams:
        v = pc.capture(sim, c, H, H)
        v["stride"] = stride
        views.append(v)
    return views
'''

# ---- vinspect.py ------------------------------------------------------------------------------------------------------
_V1["vinspect"] = r'''"""Active look for the practice setup: the arm moves its wrist camera close to each object (from the robot's side,
40 degrees down) and the views are cut into a contact sheet with the same segment numbers, so the planner can read
labels and shapes that are only a few pixels wide in the 256x256 overview."""
import numpy as np, cv2
from scipy.spatial import cKDTree
from skills import Arm, OutOfTime, Done
import perceive as pc
import vscene


def cam_rel(sim, arm):
    cid = sim.model._model.camera("robot0_eye_in_hand").id
    Rs, ps = arm.rot(), arm.pos()
    Rc, pcam = sim.data.cam_xmat[cid].reshape(3, 3), sim.data.cam_xpos[cid]
    return Rs.T @ Rc, Rs.T @ (pcam - ps)


def look_pose(target, R_rel, p_rel, d=0.24, el=40.0, az=0.0, drop=11.0):
    a, e = np.radians(az), np.radians(el)
    f = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), -np.sin(e)])      # viewing direction
    cpos = target - d * f
    e2 = np.radians(el + drop)            # aim a little below the object: it sits in the upper part of the image,
    f = np.array([np.cos(e2) * np.cos(a), np.cos(e2) * np.sin(a), -np.sin(e2)])   # clear of the fingers
    zc = -f
    xc = np.cross(f, [0, 0, 1.0]); xc /= np.linalg.norm(xc)
    yc = np.cross(zc, xc)
    Rc = np.stack([xc, yc, zc], 1)
    Rs = Rc @ R_rel.T
    return cpos - Rs @ p_rel, Rs


def objects(sc, eps=0.012):
    """Geometric groups of segments that look like movable things (not too big)."""
    tree = cKDTree(sc.P)
    pairs = tree.query_pairs(eps, output_type="ndarray")
    comp = vscene._components(len(sc.P), pairs)
    out = []
    for c in np.unique(comp):
        m = comp == c
        Q = sc.P[m]
        if m.sum() < 25:
            continue
        ext = np.ptp(Q, axis=0)
        segs = sorted(set(sc.lab[m][sc.lab[m] > 0].tolist()))
        if not segs:
            continue
        if ext[0] < 0.3 and ext[1] < 0.3 and ext[2] < 0.35:
            out.append((segs, Q))
        else:                     # a big group (fixture with things on it): look at its pieces that stick up
            for k in segs:
                Qk = sc.points(k)
                e = np.ptp(Qk, axis=0)
                if 0.02 < e[2] and e[0] < 0.2 and e[1] < 0.2 and len(Qk) > 25:
                    out.append(([k], Qk))
    return out


def tile_for(sc, view, segs_focus, Q, size=256):
    """Close-up view with segment outlines/numbers (by projecting the overview's points), cropped to the object."""
    H, W = view["H"], view["W"]
    lab_img = np.zeros((H, W), np.int32)
    uv, z = pc.project(view, sc.P)
    ok = (z > 0.02) & (uv[:, 0] >= 0) & (uv[:, 0] < W - 0.5) & (uv[:, 1] >= 0) & (uv[:, 1] < H - 0.5) & (sc.lab > 0)
    ui, vi = np.round(uv[ok]).astype(int).T
    vis = np.abs(view["depth"][vi, ui] - z[ok]) < 0.015
    for du in (-1, 0, 1):
        for dv in (-1, 0, 1):
            lab_img[np.clip(vi[vis] + dv, 0, H - 1), np.clip(ui[vis] + du, 0, W - 1)] = sc.lab[ok][vis]
    fake = dict(sc.__dict__)
    v2 = dict(view); v2["stride"] = 1
    img = view["rgb"].copy()
    out = img.copy()
    rng = np.random.RandomState(7)
    pal = (rng.rand(512, 3) * 200 + 55).astype(np.uint8)
    labels = []
    for k in np.unique(lab_img[lab_img > 0]):
        m = (lab_img == k).astype(np.uint8)
        if m.sum() < 6:
            continue
        col = tuple(int(c) for c in pal[k])
        dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
        y, x = np.unravel_index(np.argmax(dt), dt.shape)
        labels.append((k, x, y))
    # crop around the object
    uvq, zq = pc.project(view, Q)
    okq = zq > 0.02
    if okq.sum() < 3:
        return None
    lo, hi = uvq[okq].min(0), uvq[okq].max(0)
    c = (lo + hi) / 2
    half = max(hi - lo) / 2 + 18
    x0, y0 = int(max(0, c[0] - half)), int(max(0, c[1] - half))
    x1, y1 = int(min(W, c[0] + half)), int(min(H, c[1] + half))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    crop = cv2.resize(out[y0:y1, x0:x1], (size, size), interpolation=cv2.INTER_CUBIC)
    sx, sy = size / (x1 - x0), size / (y1 - y0)
    for k, x, y in labels:
        if x0 <= x < x1 and y0 <= y < y1:
            X, Y = int((x - x0) * sx), int((y - y0) * sy)
            t = str(k)
            (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(crop, (X - 2, Y - th - 2), (X + tw + 1, Y + 2), (0, 0, 0), -1)
            cv2.putText(crop, t, (X, Y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return crop


def inspect(env, sc, obs, log=print, max_objects=9):
    sim = env.env.sim
    arm = Arm(env, 10 ** 6)
    arm.obs = obs
    R_rel, p_rel = cam_rel(sim, arm)
    tiles = []
    objs = sorted(objects(sc), key=lambda o: o[1][:, 1].mean())[:max_objects]
    tz = sc.table_z
    for segs, Q in objs:
        lo, hi = Q.min(0), Q.max(0)
        target = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2])
        size = max(np.ptp(Q[:, 0]), np.ptp(Q[:, 1]), np.ptp(Q[:, 2]))
        d = 0.15 + 0.3 * size
        pair = []
        for az in (0.0, -90.0 if target[1] < 0 else 90.0):
            p, R = look_pose(target, R_rel, p_rel, d=d, el=30.0, az=az, drop=17.0)
            try:
                cur = arm.pos()
                up = max(cur[2], tz + 0.32, p[2])
                if np.linalg.norm(cur[:2] - p[:2]) > 0.05:
                    arm.goto([cur[0], cur[1], up], R=arm.rot(), tol=0.02, max_n=30, rtol=0.25)
                    arm.goto([p[0], p[1], up], R=R, tol=0.02, max_n=60, rtol=0.12)
                arm.goto(p, R=R, tol=0.008, max_n=60, rtol=0.04)
                arm.hold(1)
            except (OutOfTime, Done):
                return None if not tiles else _sheet(tiles)
            view = pc.from_obs(sim, pc.render_obs(env, ("robot0_eye_in_hand",)), "robot0_eye_in_hand")
            t = tile_for(sc, view, segs, Q, size=256)
            if t is not None:
                pair.append(t)
        if pair:
            tiles.append((segs, pair))
    return _sheet(tiles) if tiles else None


def _sheet(tiles):
    rows = int(np.ceil(len(tiles) / 2))
    T = 256
    sheet = np.full((rows * T, 4 * T, 3), 255, np.uint8)
    for j, (segs, pair) in enumerate(tiles):
        r, c = divmod(j, 2)
        for q, t in enumerate(pair[:2]):
            x = (2 * c + q) * T
            sheet[r * T:(r + 1) * T, x:x + T] = t
        cv2.rectangle(sheet, (2 * c * T, r * T), ((2 * c + 2) * T - 1, (r + 1) * T - 1), (255, 255, 255), 3)
    return sheet
'''

# ---- vground.py -------------------------------------------------------------------------------------------------------
_V1["vground"] = r'''"""Finding the planner's entities again in a new setup of the same task, from the cameras only: each entity's
practice-view points (shape and colour) are slid over the new view to where they fit best, then grown to whole segments."""
import os
import numpy as np
from scipy.spatial import cKDTree
import vscene
from vskills import Entity


def reference(practice_npz, plan):
    Z = np.load(practice_npz)
    P, C, lab = Z["P"], Z["C"], Z["lab"]
    L = vscene.lab(C)
    refs = {}
    movable = ("bowl", "plate", "mug", "cup", "ramekin", "bottle", "can", "box", "carton", "jar", "book", "moka", "pan",
               "fruit", "other_object")
    for name, e in plan["entities"].items():
        m = np.isin(lab, e["marks"])
        if m.sum() < 3:
            continue
        idx = np.where(m)[0]
        if any(k in e["kind"] for k in movable) and len(idx) > 10:
            # one movable thing is one connected piece: keep the piece that fits its kind best, drop the others
            pairs = cKDTree(P[idx]).query_pairs(0.012, output_type="ndarray")
            comp = vscene._components(len(idx), pairs)
            ids, cnt = np.unique(comp, return_counts=True)
            tz = float(Z["table_z"])

            def fit(i):
                Q = P[idx[comp == i]]
                ex = np.sort(np.ptp(Q[:, :2], axis=0))
                top = Q[:, 2].max() - tz
                k = e["kind"]
                ok = True
                if any(w in k for w in ("bowl", "ramekin", "mug", "cup", "can", "jar")):
                    ok = ex[1] < 1.35 * ex[0] + 0.01 and top > 0.03
                elif "plate" in k:
                    ok = ex[1] < 1.35 * ex[0] + 0.01 and ex[1] > 0.1
                elif "bottle" in k or "moka" in k:
                    ok = top > 0.08
                return len(Q) * (1.0 if ok else 0.15)
            idx = idx[comp == max(ids, key=fit)]
        refs[name] = dict(kind=e["kind"], P=P[idx], L=L[idx], marks=e["marks"])
    return refs


MOVABLE = ("bowl", "plate", "mug", "cup", "ramekin", "bottle", "can", "box", "carton", "jar", "book", "moka", "pan", "fruit")


def _find_by_look(sc, L, r, others):
    """An object whose practice shape fits nowhere (it may stand differently this time): the free-standing piece of
    the new view, apart from everything the other entities belong to, closest to it in colour and size."""
    P = sc.P
    keep = P[:, 2] > sc.table_z + 0.005
    taken = np.concatenate([o for o in others if len(o)]) if any(len(o) for o in others) else np.zeros(0, int)
    pairs = cKDTree(P).query_pairs(0.012, output_type="ndarray")
    comp = vscene._components(len(P), pairs)
    if len(taken):
        keep &= ~np.isin(comp, np.unique(comp[taken]))       # whole pieces another entity is part of
    Lr = np.median(r["L"], axis=0)
    er = np.sort(np.ptp(r["P"], axis=0))
    best = None
    for k in np.unique(comp[keep]):
        sel = np.where((comp == k) & keep)[0]
        if len(sel) < 40:
            continue
        ec = np.sort(np.ptp(P[sel], axis=0))
        dcol = float(np.linalg.norm((np.median(L[sel], axis=0) - Lr) * [0.4, 1, 1]))
        ratio = float(max(ec[2] / max(er[2], 1e-3), er[2] / max(ec[2], 1e-3)))
        if os.environ.get("K9D_DEBUG_LOOK"):
            print(f"    look-alike candidate n={len(sel)} centre {np.round(P[sel].mean(0), 3)} ext {np.round(ec, 3)} vs {np.round(er, 3)} dcol {dcol:.1f} ratio {ratio:.2f} Lab {np.round(np.median(L[sel], axis=0), 1)} vs {np.round(Lr, 1)}")
        if dcol > 25 or ratio > 1.8:
            continue
        key = dcol + 40 * np.log(ratio)
        if best is None or key < best[0]:
            best = (key, sel)
    return None if best is None else best[1]


def fix_parts(ents, steps, sc, refs, log=None):
    """The thing to put into a holder's compartment cannot be a piece of that same holder (a planner slip): then
    take the free-standing object that looks most like what the planner pointed at."""
    P = sc.P
    if not len(P):
        return ents
    L = vscene.lab(sc.C)
    tree = cKDTree(P)
    pairs = tree.query_pairs(0.012, output_type="ndarray")
    comp = vscene._components(len(P), pairs)
    for j, st in enumerate(steps[:-1]):
        nx = steps[j + 1]
        if st[0] != "pick" or nx[0] != "place_in" or len(nx) < 2 or "compartment" not in refs.get(nx[1], {}).get("kind", ""):
            continue
        a, b = st[1], nx[1]
        if a not in ents or b not in ents or a not in refs:
            continue
        da, ia = tree.query(ents[a].P, k=1, distance_upper_bound=0.006)
        db, ib = tree.query(ents[b].P, k=1, distance_upper_bound=0.006)
        ca, cb = comp[ia[np.isfinite(da)]], comp[ib[np.isfinite(db)]]
        if not len(ca) or not len(cb):
            continue
        ka = int(np.bincount(ca).argmax())
        if ka in set(cb.tolist()) and np.sum(comp == ka) > 2.5 * len(ents[a].P):
            alt = _find_by_look(sc, L, refs[a], [np.where(comp == ka)[0]] + [np.array([], int)])
            if alt is not None:
                ents[a] = Entity(a, refs[a]["kind"], P[alt], C=sc.C[alt])
                if log:
                    log(f"  {a} is a piece of the holder {b} goes in: taking the free object that looks like it ({len(alt)} voxels)")
    return ents


def _score(tree, Lt, R, LR, t, rad=0.008, dcol=22.0):
    d, j = tree.query(R + t, k=1, distance_upper_bound=rad)
    ok = np.isfinite(d)
    if not ok.any():
        return 0.0
    dc = np.linalg.norm((Lt[j[ok]] - LR[ok]) * [0.4, 1, 1], axis=1)
    return float((dc < dcol).sum())


def _rot(R, c, a):
    ca, sa = np.cos(a), np.sin(a)
    Q = R.copy()
    Q[:, :2] = (R[:, :2] - c) @ np.array([[ca, sa], [-sa, ca]]) + c
    return Q


def transfer(refs, sc, search=0.08, log=None):
    """Entities (points in the new scene) for every reference entity."""
    P = sc.P
    L = vscene.lab(sc.C)
    out, fits, aligned = {}, {}, {}
    claim = {}
    for name, r in refs.items():
        R, LR = r["P"], r["L"]
        rs = np.random.RandomState(0)
        k = rs.choice(len(R), min(len(R), 350), replace=False)
        Rs, LRs = R[k], LR[k]
        lo, hi = R.min(0) - [search + 0.02, search + 0.02, 0.05], R.max(0) + [search + 0.02, search + 0.02, 0.05]
        win = np.where(np.all(P > lo, axis=1) & np.all(P < hi, axis=1))[0]
        if len(win) < 3:
            continue
        tree = cKDTree(P[win])
        Lw = L[win]
        c = R[:, :2].mean(0)
        ext = np.ptp(R[:, :2], axis=0)
        small = len(R) < 900 and ext.max() < 0.2
        round_ = ext.max() < 1.25 * ext.min()                       # turning a round thing changes nothing
        angs = np.radians(np.arange(-180, 180, 30)) if small and not round_ else [0.0]
        best = (-1, None, 0.0)
        grid = np.arange(-search, search + 1e-9, 0.02)
        for a in angs:
            Ra = _rot(Rs, c, a) if a else Rs
            for dx in grid:
                for dy in grid:
                    sc_ = _score(tree, Lw, Ra, LRs, np.array([dx, dy, 0.0]), rad=0.012)
                    if sc_ > best[0]:
                        best = (sc_, np.array([dx, dy, 0.0]), a)
        s0, t, a = best
        if t is None:
            continue
        # refine translation (and height, and a little turn) finely
        for step in (0.008, 0.004, 0.002):
            for _ in range(2):
                cands = [(t + np.array([i * step, j * step, kk * step]), a + da) for i in (-1, 0, 1) for j in (-1, 0, 1)
                         for kk in (-1, 0, 1) for da in ((0.0,) if not small or round_ else (-0.12, 0.0, 0.12))]
                scs = [_score(tree, Lw, _rot(Rs, c, aa) if aa else Rs, LRs, q) for q, aa in cands]
                t, a = cands[int(np.argmax(scs))]
        s0 = max(scs)
        Rf = (_rot(R, c, a) if a else R) + t
        d, j = cKDTree(Rf).query(P[win], k=1, distance_upper_bound=0.010)
        ok = np.isfinite(d)
        dc = np.full(len(win), 99.0)
        dc[ok] = np.linalg.norm((Lw[ok] - LR[j[ok]]) * [0.4, 1, 1], axis=1)
        hit = win[ok & (dc < 26.0)]
        fits[name] = (s0 / max(1, len(Rs)), t, a)
        aligned[name] = Rf
        for v in hit:
            claim.setdefault(v, []).append(name)
        out[name] = hit
    # whole segments that are mostly claimed by one entity; contested voxels go to the best-fitting entity
    labs = sc.lab
    final = {}
    for name, hit in out.items():
        sel = set(hit.tolist())
        for k in np.unique(labs[hit]):
            if k <= 0:
                continue
            seg = np.where(labs == k)[0]
            frac = np.isin(seg, hit).mean()
            if frac > 0.5:                       # the rest of a mostly-matched segment, but only near the entity's shape
                dseg, _ = cKDTree(aligned[name]).query(P[seg], k=1, distance_upper_bound=0.02)
                sel.update(seg[np.isfinite(dseg)].tolist())
            elif frac < 0.15:
                sel.difference_update(seg.tolist())
        final[name] = sel
    owner = {}
    for name, sel in final.items():
        for v in sel:
            if v in owner:
                o = owner[v]
                if fits[name][0] > fits[o][0]:
                    owner[v] = name
            else:
                owner[v] = name
    ents = {}
    lost = [n for n in refs if any(k in refs[n]["kind"] for k in MOVABLE) and fits.get(n, (0,))[0] < 0.3]
    for name, r in refs.items():
        idx = np.array([v for v in final.get(name, ()) if owner.get(v) == name], int)
        if name in lost:
            alt = _find_by_look(sc, L, r, [np.array(sorted(final.get(o, ())), int) for o in refs if o not in lost])
            if alt is not None:
                idx = alt
                if log:
                    log(f"  ground {name}: its practice shape is not here; taking the free object that looks like it ({len(idx)} voxels)")
        if len(idx) >= 3:
            Pn = P[idx]
        else:                               # not found: assume it stands where it best fitted
            f = fits.get(name)
            Pn = r["P"] + (f[1] if f else 0)
        ents[name] = Entity(name, r["kind"], Pn, C=sc.C[idx] if len(idx) >= 3 else None)
        if log:
            f = fits.get(name, (0, np.zeros(3), 0))
            log(f"  ground {name} ({r['kind']}): fit {f[0]:.2f} shift ({f[1][0]*100:.1f},{f[1][1]*100:.1f}) cm rot {np.degrees(f[2]):.0f} -> {len(idx)} voxels")
    return ents
'''

# ---- vskills.py -------------------------------------------------------------------------------------------------------
_V1["vskills"] = r'''"""K9D-V skills: everything the robot knows about objects comes from its two cameras (RGB-D), its own model and
joint angles, and the VLM's grounding of the instruction to camera segments. No simulator object state is read."""
import numpy as np
import cv2
import os
from scipy.spatial import cKDTree

from skills import Arm, Done, OutOfTime, SkillError, rdown, gripper_hits, pinch_width, ROBOT_SIDE
import vscene
from vfixtures import FixtureSkills
from vrack import RackSkills
from vmicro import MicrowaveSkills

ROUND = ("bowl", "mug", "cup", "ramekin", "plate", "basket")


def circle_fit(xy):
    """Least-squares circle through 2-D points: centre, radius."""
    A = np.c_[2 * xy, np.ones(len(xy))]
    b = (xy ** 2).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:2]
    r = np.sqrt(max(sol[2] + c @ c, 1e-8))
    return c, r


def nearby(S, xy, r, zmax=None, zmin=None):
    sel = np.linalg.norm(S[:, :2] - xy, axis=1) < r
    if zmax is not None:
        sel &= S[:, 2] < zmax
    if zmin is not None:
        sel &= S[:, 2] > zmin
    return S[sel]


def body_centre(P, erode=0.02):
    """Middle of an object's main body seen from above: thin parts sticking out (a pan's handle) are worn away first."""
    from scipy import ndimage
    xy = P[:, :2]
    cell = 0.005
    lo = xy.min(0) - 0.02
    g = ((xy - lo) / cell).astype(int)
    occ = np.zeros(g.max(0) + 6, bool)
    occ[g[:, 0], g[:, 1]] = True
    occ = ndimage.binary_fill_holes(ndimage.binary_closing(occ, iterations=2))
    er = ndimage.binary_erosion(occ, iterations=int(round(erode / cell)))
    if er.sum() < 10:
        return xy.mean(0)
    lab, k = ndimage.label(er)
    big = np.argmax(np.bincount(lab[lab > 0])) if k else 0
    cells = np.argwhere(lab == big)
    return lo + (cells.mean(0) + 0.5) * cell


def footprint_centre(H, kind=""):
    """Centre of an object seen from above: the middle of the tightest rectangle around its footprint (a mug's
    handle counts), or for a pan the centre of its round part."""
    xy = H[:, :2]
    if len(xy) < 10:
        return xy.mean(0)
    if "pan" in kind.lower() and "pot" not in kind.lower():
        return body_centre(H)
    (cx, cy), _, _ = cv2.minAreaRect(xy.astype(np.float32))
    return np.array([cx, cy])


def ring_center(P, rmin=0.025, rmax=0.11):
    """Centre of the rim of a round thing: RANSAC circle through its highest points (other parts that reach the same
    height, like a stove knob merged into the same entity, do not pull it off)."""
    hi = P[:, 2].max()
    top = P[P[:, 2] > hi - 0.012]
    if len(top) < 8:
        return P[:, :2].mean(0), top
    xy = top[:, :2]
    rs = np.random.RandomState(1)
    best, bc, br = 0, None, None
    for _ in range(150):
        i = rs.choice(len(xy), 3, replace=False)
        try:
            c, r = circle_fit(xy[i])
        except Exception:
            continue
        if not (rmin < r < rmax):
            continue
        n = int((np.abs(np.linalg.norm(xy - c, axis=1) - r) < 0.004).sum())
        # a rim encloses a lower inside (a plate's well, a bowl's hollow); a flat top crossing the circle does not
        dP = np.linalg.norm(P[:, :2] - c, axis=1)
        n -= int(0.5 * np.sum((dP < r - 0.012) & (P[:, 2] > hi - 0.004)))
        if n > best:
            best, bc, br = n, c, r
    if bc is not None and best >= max(8, 0.3 * len(xy)):
        inl = np.abs(np.linalg.norm(xy - bc, axis=1) - br) < 0.006
        c, r = circle_fit(xy[inl])
        return c, top[inl]
    c, r = circle_fit(xy)
    if np.linalg.norm(c - xy.mean(0)) < 0.05:
        return c, top
    return xy.mean(0), top


def plan_grasp_v(P, kind, S, base_xy, insert_side=None, avoid=(), lower=False, table_z=None):
    """Top-down grasp from perceived points P of the object (S: perceived points of everything else)."""
    low = kind.lower()
    lo, hi = P.min(0), P.max(0)
    h = hi[2] - lo[2]
    if insert_side is not None and any(k in low for k in ("mug", "cup", "bowl", "ramekin")):
        c, top = ring_center(P)
        R = np.percentile(np.linalg.norm(top[:, :2] - c, axis=1), 60)
        u = np.asarray(insert_side, float)
        g = c + u * (R - 0.004)
        zg = max(hi[2] - 0.016, lo[2] + 0.025)
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim-deep", top=hi[2], bottom=lo[2])
    if any(k in low for k in ROUND):
        c, top = ring_center(P)
        rr = np.linalg.norm(top[:, :2] - c, axis=1)
        R = np.percentile(rr, 60) if len(rr) else (hi[0] - lo[0]) / 2
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else None
        best, bscore = None, -1e9
        for ang in np.linspace(0, 2 * np.pi, 24, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            score = 2.0 * float(u @ ROBOT_SIDE)
            gb = np.linalg.norm(c + u * R - base_xy)
            if gb < 0.43:
                score -= (0.43 - gb) * 60.0
            if hdir is not None:
                score -= 9.0 * max(0.0, float(u @ hdir)) ** 2
            g = c + u * R
            o = nearby(S, g + u * 0.02, 0.025, zmax=hi[2] + 0.05)
            if len(o) and o[:, 2].max() > lo[2] + 0.01:
                score -= 4.0
            if len(nearby(S, g, 0.04, zmin=hi[2] - 0.02, zmax=hi[2] + 0.2)):
                score -= 20.0
            nh = gripper_hits(S, np.array([g[0], g[1], hi[2] - 0.012]), ang)
            if nh:
                score -= 12.0 + min(nh, 40) * 0.1
            for av in avoid:
                if np.cos(ang - av) > 0.5:
                    score -= 30.0
            if score > bscore:
                best, bscore = u, score
        u = best
        flat = "plate" in low
        g = c + u * (R - (0.008 if flat else 0.004))
        zg = hi[2] - (0.006 if flat else (0.018 if (hi[2] - lo[2] > 0.045 and "bowl" in low) else 0.012))
        if flat:
            zg = max(zg, lo[2] + 0.012)
            if os.environ.get("K9D_PLATE_TILT", "0") != "0" and table_z is not None:
                zg = lo[2] + float(os.environ.get("K9D_PLATE_ZG", "0.006"))      # low on the rim: the tipped pinch crosses it
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim", top=hi[2], bottom=lo[2], center=c, R=R,
                    out=u, tilt=np.radians(float(os.environ.get("K9D_PLATE_TILT", "0"))) if flat else 0.0)
    if "pan" in low and "japan" not in low:
        # a frying pan: pinch its handle (the part that sticks out farthest from the round body), across the handle
        cb = body_centre(P)                 # the round body (its handle is worn away), not the raised handle's end
        rall = np.linalg.norm(P[:, :2] - cb, axis=1)
        far = P[np.argmax(rall), :2]
        hv = (far - cb) / (np.linalg.norm(far - cb) + 1e-9)
        L = rall.max()
        nv = np.array([-hv[1], hv[0]])
        best = None
        for k, back in enumerate((0.05, 0.035, 0.065, 0.08, 0.095, 0.11)):
            g = cb + hv * (L - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03]
            zg = near[:, 2].max() - 0.008 if len(near) else hi[2] - 0.01
            zg = max(zg, lo[2] + 0.019)                           # fingertips stay off the table
            for j, dy in enumerate((0.0, 0.3, -0.3, 0.6, -0.6)):
                yaw = float(np.arctan2(nv[1], nv[0])) + dy
                nh = gripper_hits(S, np.array([g[0], g[1], zg]), yaw)
                key = (nh > 0, nh, k + j)
                if best is None or key < best[0]:
                    best = (key, g, zg, yaw)
        _, g, zg, yaw = best
        n = np.array([np.cos(yaw), np.sin(yaw)])
        w, _ = pinch_width(P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.04], g, n, zg - 0.02, zg + 0.03)
        w = float(w) if w is not None and w < 0.06 else None          # open only a little wider than the handle
        return dict(p=np.array([g[0], g[1], zg]), yaw=yaw, kind="handle", top=hi[2], bottom=lo[2], width=w, sweep=w)
    if "moka" in low:
        # a moka pot: pinch its handle across (its body is about as wide as the open hand, and a grip on the small
        # lid knob slips when the pot is carried)
        cb = body_centre(P)
        rall = np.linalg.norm(P[:, :2] - cb, axis=1)
        far = float(rall.max())
        hv = P[np.argmax(rall), :2] - cb
        hv = hv / (np.linalg.norm(hv) + 1e-9)
        nv = np.array([-hv[1], hv[0]])
        best = None
        for back in (0.03, 0.022, 0.015, 0.038):      # near where the handle meets the pot: it tips less in the hand
            g = cb + hv * (far - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.012]
            if len(near) < 5:
                continue
            zg = float(near[:, 2].max()) - 0.009
            for dy in (0.0, 0.25, -0.25):
                yaw = float(np.arctan2(nv[1], nv[0])) + dy
                n = np.array([np.cos(yaw), np.sin(yaw)])
                w, off = pinch_width(P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03], g, n, zg - 0.017, zg + 0.03, half_w=0.008)
                if w is None or w > 0.04:
                    continue
                cc = g + n * off
                nh = gripper_hits(S, np.array([cc[0], cc[1], zg]), yaw, opening=min(0.08, w + 0.024))
                key = (nh > 0, nh, abs(dy), abs(back - 0.03))
                if best is None or key < best[0]:
                    best = (key, cc, zg, yaw, w)
        if best is not None:
            _, cc, zg, yaw, w = best
            return dict(p=np.array([cc[0], cc[1], zg]), yaw=yaw, kind="pinch", top=hi[2], bottom=lo[2], width=float(w), sweep=float(w))
    # compact things: pinch across the thinnest direction
    c = (lo[:2] + hi[:2]) / 2
    if "moka" in low or "pot" in low:
        mid = P[(P[:, 2] > lo[2] + 0.3 * h) & (P[:, 2] < lo[2] + 0.7 * h)]
        if len(mid) > 5:
            c = np.median(mid[:, :2], axis=0)
    exy = sorted([np.ptp(P[:, 0]), np.ptp(P[:, 1])])
    thin, wide = exy
    toplayer = P[P[:, 2] > hi[2] - 0.01]
    round_obj = wide < 1.2 * thin and len(toplayer) > 15 and "moka" not in low and "pot" not in low
    if round_obj:                                   # a can or jar: its lid's circle gives the centre best
        cf, rf = circle_fit(toplayer[:, :2])
        tl = np.sort(np.ptp(toplayer[:, :2], axis=0))
        mid = (lo[:2] + hi[:2]) / 2
        # a lid or cap is about as long as it is wide; a carton's ridge is a long thin strip
        if rf < 0.75 * wide and tl[0] > 0.5 * tl[1] and np.all(np.abs(cf - mid) < 0.3 * thin):
            c = cf
        else:                                       # not a round lid after all (a carton's ridge): its middle
            round_obj = False
    elif h > 0.09 and "moka" not in low and "pot" not in low:
        top3 = P[P[:, 2] > hi[2] - 0.03]            # a tall thing is grasped near its top: centre on that part
        if len(top3) > 10:
            c = (top3[:, :2].min(0) + top3[:, :2].max(0)) / 2
    if h > 0.09 and thin < 0.35 * h and wide > 2.5 * thin and "bottle" not in low and "pot" not in low:
        # a thin wide thing standing up (a book on its edge): across its thickness, near the top (so that it does not
        # reach into the palm) or lower down
        cands_z = [lo[2] + 0.4 * h, lo[2] + 0.5 * h, hi[2] - 0.045, hi[2] - 0.03]
    elif h > 0.09:
        cands_z = [hi[2] - 0.03, hi[2] - 0.045, hi[2] - 0.06, lo[2] + 0.5 * h]
        if lower:                                   # it slipped out from up there before: hold it lower, on its body
            cands_z = [hi[2] - 0.06, lo[2] + 0.5 * h, hi[2] - 0.045]
    elif h > 0.04:
        cands_z = [hi[2] - min(0.022, h / 2), lo[2] + 0.5 * h]
    else:
        cands_z = [max(lo[2] + h / 2, lo[2] + 0.011)]
    angs = list(np.linspace(0, np.pi, 24, endpoint=False))
    Q = P[:, :2] - P[:, :2].mean(0)
    if len(Q) > 3:
        ev = np.linalg.eigh(Q.T @ Q)[1]
        for col in (0, 1):
            angs.append(float(np.arctan2(ev[1, col], ev[0, col]) % np.pi))
    rect_ang = None
    if not round_obj and len(P) > 20:
        import cv2
        (_, _), (rw, rh), ra = cv2.minAreaRect((P[:, :2] * 1000).astype(np.float32))
        th = np.radians(ra)
        rect_ang = float((th if rw <= rh else th + np.pi / 2) % np.pi)   # direction across the short side
        angs.append(rect_ang)
    cands = []
    for zi, zg in enumerate(cands_z):
        above = P[P[:, 2] > zg - 0.017]                       # everything the fingers pass on the way down
        band = P[(P[:, 2] > zg - 0.015) & (P[:, 2] < zg + 0.01)]   # what they close on
        if len(band) < 4:
            band = above
        if len(above) < 4:
            continue
        ws0 = {}
        for ang in angs:
            n = np.array([np.cos(ang), np.sin(ang)])
            w, _ = pinch_width(above, c, n, -1, 9)
            ws0[ang] = w if w is not None else 9.0
        wmin = min(ws0.values())
        for ang in angs:
            if ws0[ang] > 0.068 or ws0[ang] > wmin * 1.15 + 0.002:
                continue
            n = np.array([np.cos(ang), np.sin(ang)])
            tv = np.array([-n[1], n[0]])
            span = (above[:, :2] - c) @ tv
            for sh in (0.0, 0.015, -0.015, 0.025, -0.025, 0.035, -0.035):
                if sh and (sh > span.max() - 0.009 or sh < span.min() + 0.009):
                    continue
                c2 = c + tv * sh
                ws, off = pinch_width(above, c2, n, -1, 9)
                ws_all, _ = pinch_width(above, c2, n, -1, 9, half_w=0.03)     # what the finger pads may meet
                if ws is not None and ws_all is not None:
                    ws = max(ws, ws_all)
                if ws is None or ws > 0.068 or ws < 0.85 * ws0[ang]:
                    continue
                wc, _ = pinch_width(band, c2, n, -1, 9)
                wc = ws if wc is None else wc
                cc = c2 + n * off if not (round_obj and sh == 0.0) else c.copy()
                hi_own = P[P[:, 2] > zg + 0.033]                 # the object itself must not reach into the palm
                if len(hi_own):
                    rel = hi_own[:, :2] - cc
                    if np.sum((np.abs(rel @ n) < 0.105) & (np.abs(rel @ tv) < 0.036)) > 2:
                        continue
                nh = gripper_hits(S, np.array([cc[0], cc[1], zg]), ang, opening=min(0.08, ws + 0.024))
                cands.append((wc, ang, zg, cc, nh, zi, abs(sh), ws))
    if not cands:
        return dict(p=np.array([c[0], c[1], hi[2] - 0.02]), yaw=0.0, kind="pinch", top=hi[2], bottom=lo[2], width=None)
    wz = {}
    for w, ang, zg, cc, nh, zi, sh, ws in cands:
        wz[zi] = min(wz.get(zi, 9), w)
    Wb = max(wz.values())

    def score(cd):
        w, ang, zg, cc, nh, zi, sh, ws = cd
        sc = -100.0 * (nh > 0) - 0.3 * min(nh, 50)
        if Wb > 0.03 and wz[zi] < 0.55 * Wb:
            sc -= 20.0                                       # a thin neck or cap: poor grasp
        if rect_ang is not None:                              # square to the box's sides beats a diagonal
            d = abs((ang - rect_ang + np.pi / 2) % np.pi - np.pi / 2)
            sc -= 25.0 * min(d, 0.5)
        return sc - 2.0 * zi - 40.0 * (w - wz[zi]) - 30.0 * sh - 20.0 * max(0.0, ws - w - 0.01)
    w, ang, zg, cc, nh, zi, sh, ws = max(cands, key=score)
    return dict(p=np.array([cc[0], cc[1], zg]), yaw=float(ang), kind="pinch", top=hi[2], bottom=lo[2], width=float(w), sweep=float(ws))


class Entity:
    def __init__(self, name, kind, P, C=None, segs=()):
        self.name, self.kind, self.P, self.C, self.segs = name, kind, P, C, tuple(segs)
        self.moved = False

    def __repr__(self):
        return f"<{self.name}:{self.kind} n={len(self.P)}>"


class VSkills(FixtureSkills, RackSkills, MicrowaveSkills):
    TRANSIT_MAX_Z_ABOVE_BASE = 0.62

    def __init__(self, env, max_steps, scene, entities, obs, log=None):
        self.env = env
        self.arm = Arm(env, max_steps, log)
        self.arm.obs = obs
        self.sim = env.env.sim
        self.log = log or (lambda *a: None)
        self.base_xy = np.asarray(env.env.robots[0].base_pos[:2], float)       # the robot's own base
        self.base_z = float(env.env.robots[0].base_pos[2])
        self.scene = scene
        self.table_z = scene.table_z
        self.ent = dict(entities)
        self.S = scene.P.copy()             # current perceived points of the whole scene (above the table)
        self.held = None

    # ---------------------------------------------------------------- perception
    def look(self, cams=("agentview", "robot0_eye_in_hand"), stride=1):
        import perceive as pc
        views = vscene.observe(self.sim, cams, stride=stride, obs=pc.render_obs(self.env, cams))
        sc = vscene.Scene(self.sim, views, table_z=self.table_z, bounds=self.scene.bounds)
        return sc

    def refresh(self, sc=None, moved=()):
        """New look at the scene: the collision cloud is replaced; moved entities re-read their points."""
        sc = sc or self.look()
        if len(sc.P) > 50:
            self.S = sc.P.copy()
        tree = cKDTree(sc.P) if len(sc.P) else None
        for e in self.ent.values():
            if tree is None or not (e.moved or e.name in moved):
                continue
            d, j = tree.query(e.P, k=1, distance_upper_bound=0.012)
            j = np.unique(j[np.isfinite(d)])
            if len(j) > 0.3 * min(len(e.P), 200):
                core = sc.P[j]
                # grow into the new points around the matched core (parts the old view missed)
                d2, _ = cKDTree(core).query(sc.P, k=1, distance_upper_bound=0.008)
                lo, hi = e.P.min(0) - 0.03, e.P.max(0) + 0.03
                grow = np.isfinite(d2) & np.all(sc.P > lo, axis=1) & np.all(sc.P < hi, axis=1)
                e.P = sc.P[grow | np.isin(np.arange(len(sc.P)), j)]
        return sc

    def others(self, exclude=()):
        """Scene points not belonging to the excluded entities (or the held object)."""
        S = self.S
        ex = [self.ent[n] for n in exclude if n in self.ent]
        if self.held:
            ex.append(self.ent[self.held["name"]])
        if not ex or not len(S):
            return S
        E = np.concatenate([e.P for e in ex])
        d, _ = cKDTree(E).query(S, k=1, distance_upper_bound=0.009)
        keep = ~np.isfinite(d)
        if self.held:                         # the held object as it hangs now (a fresh look sees it under the hand)
            dh, _ = cKDTree(self.held_points()).query(S, k=1, distance_upper_bound=0.018)
            keep &= ~np.isfinite(dh)
            gp = self.arm.pos()
            keep &= ~((np.linalg.norm(S[:, :2] - gp[:2], axis=1) < 0.06) & (S[:, 2] > gp[2] - 0.02))
            H = self.held_points()                # everything in the held object's column, down to its bottom
            hc = H[:, :2].mean(0)
            hr = float(np.max(np.linalg.norm(H[:, :2] - hc, axis=1)))
            keep &= ~((np.linalg.norm(S[:, :2] - hc, axis=1) < hr + 0.02) & (S[:, 2] > H[:, 2].min() - 0.04))
        return S[keep]

    # ---------------------------------------------------------------- held object
    def held_points(self):
        h = self.held
        gp, yaw = self.arm.pos(), self.arm.yaw()
        c, s = np.cos(yaw), np.sin(yaw)
        Rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
        return h["local"] @ Rz.T + gp

    def held_info(self):
        if not self.held:
            return None
        H = self.held_points()
        gp = self.arm.pos()
        kind = self.ent[self.held["name"]].kind
        foot = footprint_centre(H, kind)
        own = H[: len(H) // 2]
        if "plate" in kind.lower() and np.ptp(own[:, 2]) > 0.03:
            # a plate hanging tipped from its rim lands on its lowest edge and falls flat away from... toward the
            # hand: it ends up one radius from that edge, on the hand's side
            low = own[np.argmin(own[:, 2]), :2]
            R = 0.5 * float(np.max(np.ptp(own[:, :2], axis=0)))
            v = gp[:2] - low
            if np.linalg.norm(v) > 0.01:
                R = max(R, 0.5 * float(np.linalg.norm(np.ptp(own, axis=0))))
                foot = low + v / np.linalg.norm(v) * R
        return dict(off=foot - gp[:2], bottom=H[:, 2].min() - gp[2], top=H[:, 2].max() - gp[2],
                    radius=float(np.max(np.linalg.norm(H[:, :2] - gp[:2], axis=1))))

    def held_offset(self, surf):
        """Where the held object really is, from the cameras, relative to its model (xyz shift), or None."""
        sc = self.look()
        O = sc.P
        if not len(O):
            return None
        Hm = self.held_points()
        O = O[O[:, 2] > max(surf + 0.012, Hm[:, 2].min() - 0.008)]      # only what hangs at the held object's height
        if not len(O):
            return None
        dd, _ = cKDTree(Hm).query(O, k=1, distance_upper_bound=0.04)
        near = O[np.isfinite(dd)]
        if len(near) < 25:
            return None
        tree = cKDTree(Hm)

        def score(t):
            d, _ = tree.query(near - t, k=1, distance_upper_bound=0.006)
            return int(np.isfinite(d).sum())
        base = score(np.zeros(3))
        best, bt = base, np.zeros(3)
        for dx in np.arange(-0.035, 0.0351, 0.007):
            for dy in np.arange(-0.035, 0.0351, 0.007):
                for dz in (-0.014, 0.0, 0.014):
                    t = np.array([dx, dy, dz])
                    sc_ = score(t)
                    if sc_ > best:
                        best, bt = sc_, t
        for step in (0.003, 0.0015):
            for _ in range(2):
                cands = [bt + np.array([i, j, k]) * step for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        if best < 1.25 * base + 5 or np.linalg.norm(bt[:2]) < 0.004:
            return None
        # keep the model in step with what was seen
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        self.held["local"] = self.held["local"] + bt @ Rz
        return bt

    # ---------------------------------------------------------------- motion
    def obstacle_top(self, a, b, width, exclude):
        S = self.others(exclude)
        if not len(S):
            return self.table_z
        ab = b - a
        L = np.linalg.norm(ab) + 1e-9
        q = S[:, :2] - a
        tt = np.clip(q @ ab / L ** 2, 0, 1)
        dist = np.linalg.norm(q - np.outer(tt, ab), axis=1)
        sel = dist < width
        return float(S[sel, 2].max()) if np.any(sel) else self.table_z

    SHOULDER_Z = 0.333            # the arm's shoulder above its base (Franka Panda)
    WRIST_UP = 0.21               # wrist centre above the grip site when the hand points down

    def reach(self, xy, z):
        """Distance from the arm's shoulder to its wrist when the hand points down with its grip site at (xy, z).
        Near 0.77 m the arm is straight and cannot steer well any more."""
        sh = np.array([self.base_xy[0], self.base_xy[1], self.base_z + self.SHOULDER_Z])
        return float(np.linalg.norm(np.array([xy[0], xy[1], z + self.WRIST_UP]) - sh))

    def transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        cur = arm.pos()
        if self.reach(xy, z_end) > 0.70 and np.linalg.norm(np.asarray(xy) - cur[:2]) > 0.08:
            # far out: come in low from closer to the base, so the arm never stands straight up high
            r = np.asarray(xy) - self.base_xy
            xy_in = self.base_xy + r * (1 - 0.10 / (np.linalg.norm(r) + 1e-9))
            hi_ = self.held_info()
            hang_ = -hi_["bottom"] if hi_ else 0.012
            width_ = (hi_["radius"] if hi_ else 0.04) + 0.03
            if self.obstacle_top(xy_in, np.asarray(xy), width_, exclude) + hang_ + clearance <= z_end:
                self._transit(xy_in, z_end, yaw, exclude, clearance)
                arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)
                return
        self._transit(xy, z_end, yaw, exclude, clearance)

    def _transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        cur = arm.pos()
        hi = self.held_info()
        hang = -hi["bottom"] if hi else 0.012
        width = (hi["radius"] if hi else 0.04) + 0.03
        top = self.obstacle_top(cur[:2], np.asarray(xy), width, exclude)
        z_safe = max(top + hang + clearance, z_end, cur[2])
        if os.environ.get("K9D_DEBUG_TRANSIT"):
            S_ = self.others(exclude)
            ab = np.asarray(xy) - cur[:2]
            L_ = np.linalg.norm(ab) + 1e-9
            q_ = S_[:, :2] - cur[:2]
            tt = np.clip(q_ @ ab / L_ ** 2, 0, 1)
            dd = np.linalg.norm(q_ - np.outer(tt, ab), axis=1)
            sel = S_[dd < width]
            hp = sel[np.argmax(sel[:, 2])] if len(sel) else None
            print(f"    transit: top {top:.3f} hang {hang:.3f} width {width:.3f} z_end {z_end:.3f} -> z_safe {z_safe:.3f} highest at {np.round(hp, 3) if hp is not None else None}")
        z_safe = min(z_safe, self.base_z + self.TRANSIT_MAX_Z_ABOVE_BASE)
        vm = 0.6 if hi and hi["top"] - hi["bottom"] > 0.1 else 1.0      # tall things held near the top: no jerks
        if hi and self.held and any(k in self.ent[self.held["name"]].kind.lower() for k in ("plate", "moka", "pot")):
            vm = 0.45              # a plate held by its rim, a moka pot held by its top: they swing out of the fingers if rushed
        if z_safe > cur[2] + 0.01:
            first = np.array([cur[0], cur[1], z_safe])
            if self.reach(cur[:2], cur[2]) < 0.38:           # folded close to the base: rise while moving out
                r = cur[:2] - self.base_xy
                first[:2] += r / (np.linalg.norm(r) + 1e-9) * min(0.08, np.linalg.norm(np.asarray(xy) - cur[:2]))
            arm.goto(first, yaw=yaw, tol=0.02, max_n=40, rtol=0.15, vmax=vm)
            cur = arm.pos()
        if z_safe - z_end > 0.03 and self._line_clear(cur[:2], z_safe, np.asarray(xy), z_end, hang + clearance, width, exclude):
            # nothing under the slanted way down: go across and down at once
            arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=80, rtol=0.06, vmax=vm)
            return
        arm.goto([xy[0], xy[1], z_safe], yaw=yaw, tol=0.025, max_n=70, rtol=0.12, vmax=vm)
        arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)

    def _line_clear(self, a, za, b, zb, below, width, exclude):
        """Does the straight way from (a, za) to (b, zb) keep `below` m above everything (within width sideways)?"""
        S = self.others(exclude)
        if not len(S):
            return True
        tree = cKDTree(S[:, :2])
        for f in np.linspace(0.0, 1.0, 13):
            q = a + (b - a) * f
            z = za + (zb - za) * f
            idx = tree.query_ball_point(q, width)
            if idx and float(S[idx, 2].max()) + below > z:
                if os.environ.get("K9D_DEBUG_LINE"):
                    k = idx[int(np.argmax(S[idx, 2]))]
                    print(f"    line blocked at f={f:.2f} q={np.round(q, 3)} z={z:.3f} by {np.round(S[k], 3)}")
                return False
        return True

    def survey(self, name):
        """Look down at a holder with compartments from straight above while the hand is still empty, so that all its
        walls are seen; these views are kept for finding its compartments later (holders stay put)."""
        from vfixtures import group_of
        T = self.ent[name].P
        C = group_of(self.S, T, box=0.3)
        C = C[C[:, 2] > self.table_z + 0.004]
        if len(C) < 50:
            return
        c = (C[:, :2].min(0) + C[:, :2].max(0)) / 2
        self.transit(c, float(C[:, 2].max()) + 0.28, self.arm.yaw())
        sc = self.look()
        self.seen_extra = np.vstack([getattr(self, "seen_extra", np.zeros((0, 3))), sc.P])
        self.refresh(sc)
        self.log(f"  looked down at {name} from above ({len(sc.P)} points)")

    # ---------------------------------------------------------------- pick
    def closeup(self, name):
        """Wrist-camera look from where the hand is now; refines the entity's points (no extra motion)."""
        e = self.ent[name]
        sc = self.look(cams=("robot0_eye_in_hand",))
        if len(sc.P) < 30:
            return
        tree = cKDTree(sc.P)
        d, j = tree.query(e.P, k=1, distance_upper_bound=0.01)
        j = np.unique(j[np.isfinite(d)])
        if len(j) < 10:
            return
        sc.segment()
        labs = sc.lab[j]
        keep = []
        for k in np.unique(labs[labs > 0]):
            inseg = np.where(sc.lab == k)[0]
            frac = np.isin(inseg, j).mean()
            if frac > 0.4:
                keep.append(k)
        if keep:
            newP = sc.P[np.isin(sc.lab, keep)]
            lo, hi = e.P.min(0) - 0.025, e.P.max(0) + 0.025
            newP = newP[np.all(newP > lo, axis=1) & np.all(newP < hi, axis=1)]
            if len(newP) > 10:
                e.P = np.unique(np.round(np.concatenate([e.P, newP]) / 0.003).astype(np.int64), axis=0) * 0.003

    def pick(self, name, tries=2, insert_side=None):
        arm = self.arm
        if self.held and self.held["name"] == name:
            return
        if self.held:
            raise SkillError(f"already holding {self.held['name']}")
        e = self.ent[name]
        blocked = []
        slipped = False
        for attempt in range(tries):
            self.relocate(name)
            S = self.others(exclude=(name,))
            g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
            p = g["p"].copy()
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            if arm.grip > 0 or arm.opening() < 0.07:
                arm.set_grip(False, 5)
            want = min(0.08, g.get("sweep", g["width"]) + 0.024) if g.get("kind") in ("pinch", "handle") and g.get("width") else None
            if want is not None:
                arm.set_opening(want)
            # hover above the object, look closely with the wrist camera, re-plan
            hover = max(p[2] + 0.12, g["top"] + 0.10)
            if self.reach(p[:2], hover) > 0.72:            # far out: hover low (the arm reaches farthest at shoulder height)
                hover = max(g["top"] + 0.04, p[2] + 0.06)
            self.transit(p[:2], hover, yaw, exclude=(name,))
            self.closeup(name)
            S = self.others(exclude=(name,))
            g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
            p = g["p"].copy()
            if g.get("tilt"):
                # the tipped pinch holds a plate longer, for a high lift onto something; for a short low carry the
                # plain rim pinch is surer to catch it
                nt = getattr(self, "next_target", None)
                high = nt in self.ent and float(np.percentile(self.ent[nt].P[:, 2], 90)) > self.table_z + 0.04
                if not high:
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=None)
                    g["tilt"] = 0.0
                    p = g["p"].copy()
            lo_, hi_ = e.P.min(0), e.P.max(0)
            if g.get("center") is not None:
                self.log(f"  rim centre ({g['center'][0]:.3f},{g['center'][1]:.3f}) R {g['R']:.3f}")
            self.log(f"  sweep {g.get('sweep')} want {want}") if g.get("kind") == "pinch" else None
            self.log(f"  grasp plan {name}: {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} "
                     f"w={g.get('width')} obj x {lo_[0]:.3f}..{hi_[0]:.3f} y {lo_[1]:.3f}..{hi_[1]:.3f} z {lo_[2]:.3f}..{hi_[2]:.3f} n={len(e.P)}")
            Q = self.wedged(name, g) if attempt == 0 and not getattr(self, "_slid", {}).get(name) else None
            if Q is not None:
                self._slid = getattr(self, "_slid", {})
                self._slid[name] = True
                if self.slide_free(name, Q):
                    S = self.others(exclude=(name,))
                    hover = max(g["p"][2] + 0.12, g["top"] + 0.10)
                    self.transit(footprint_centre(e.P), hover, arm.yaw(), exclude=(name,))
                    self.closeup(name)
                    S = self.others(exclude=(name,))
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
                    p = g["p"].copy()
                    self.log(f"  grasp plan {name} (after pushing it free): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} w={g.get('width')}")
            H = self.hand_hits(name, g) if (os.environ.get("K9D_MAKE_ROOM") and attempt == 0 and Q is None
                                            and not getattr(self, "_pushed", {}).get(name)) else None
            if H is not None and np.ptp(e.P[:, 2]) < 0.2 and float(np.max(np.ptp(e.P[:, :2], axis=0))) < 0.16:
                self._pushed = getattr(self, "_pushed", {})
                self._pushed[name] = True
                if self.push_away(name, H):
                    hover = max(g["p"][2] + 0.12, g["top"] + 0.10)
                    self.transit(footprint_centre(e.P), hover, arm.yaw(), exclude=(name,))
                    self.closeup(name)
                    S = self.others(exclude=(name,))
                    g = plan_grasp_v(e.P, e.kind, S, self.base_xy, insert_side=insert_side, avoid=blocked, lower=slipped, table_z=self.table_z)
                    p = g["p"].copy()
                    self.log(f"  grasp plan {name} (after making room): {g['kind']} p=({p[0]:.3f},{p[1]:.3f},{p[2]:.3f}) yaw={np.degrees(g['yaw']):.0f} w={g.get('width')}")
            if attempt == 1:
                p[2] -= 0.006
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            want = min(0.08, g.get("sweep", g["width"]) + 0.024) if g.get("kind") in ("pinch", "handle") and g.get("width") else None
            if abs((yaw - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > np.radians(10):
                cur = arm.pos()                   # turn the hand up here, clear of everything, before going down
                arm.goto([p[0], p[1], max(cur[2], p[2] + 0.08)], yaw=yaw, tol=0.01, max_n=25, rtol=0.05, open_to=want)
            arm.goto([p[0], p[1], p[2] + 0.05], yaw=yaw, tol=0.01, max_n=40, rtol=0.06, open_to=want, xy_first=True)
            tight = g.get("kind") == "pinch" and g.get("sweep") is not None and g["sweep"] > 0.052
            if g.get("kind") == "pinch":    # centre precisely just above it (the arm drifts at long reach), then go down
                zc = max(p[2] + 0.02, g["top"] + 0.037)
                arm.goto([p[0], p[1], zc], yaw=yaw, tol=0.002 if tight else 0.003, max_n=30 if tight else 25,
                         vmax=0.4, rtol=0.03, settle=3 if tight else 2, open_to=want)
            arm.goto(p, yaw=yaw, tol=0.004, max_n=50, vmax=0.3 if tight else 0.6, settle=2, open_to=want, xy_first=True)
            if g.get("kind") == "pinch" and 0.003 < np.linalg.norm(arm.pos()[:2] - p[:2]) < 0.012:
                arm.goto(p, yaw=yaw, tol=0.0025, max_n=10, vmax=0.25, open_to=want)

            dp = arm.pos() - p
            high_ok = 0.012 if g.get("kind") == "rim" else 0.026      # a rim needs the fingers well down its wall
            if (np.linalg.norm(dp[:2]) > 0.012 or dp[2] > high_ok) and np.linalg.norm(dp[:2]) < 0.025 and dp[2] < 0.05:
                # stopped a little short: often the controller's drift on the slow way down, not a block. Once more,
                # straight at it (this time the controller's integral action takes out the drift)
                arm.goto(p, yaw=yaw, tol=0.004, max_n=25, vmax=0.4, settle=2, open_to=want)
                dp = arm.pos() - p
            if np.linalg.norm(dp[:2]) > 0.012 or dp[2] > high_ok:     # really blocked (a little high is fine)
                self.log(f"  grasp of {name}: stopped {np.linalg.norm(arm.pos() - p):.3f} m short, trying another side")
                blocked.append(float(g["yaw"]))
                cur = arm.pos()
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                arm.tilt = 0.0
                continue
            if g.get("tilt"):
                # a plate's rim is a shallow slope: level fingers squeezing across it wedge it out of the hand. With the
                # fingers part closed (outer one outside the edge, inner one above the rim), tip the hand so the outer
                # finger goes low and the inner one high, then close: both then press inside their friction cones
                arm.set_opening(0.03)
                xa = np.array([np.cos(arm.yaw()), np.sin(arm.yaw())])
                tgt = -g["tilt"] if xa @ g["out"] > 0 else g["tilt"]
                hold_p, hold_yaw = arm.pos(), arm.yaw()
                for f in (0.34, 0.67, 1.0):
                    arm.tilt = tgt * f
                    arm.goto(hold_p, yaw=hold_yaw, tol=0.003, max_n=4, rtol=0.02, vmax=0.3)
            gp0 = arm.pos()
            arm.set_grip(True, 10, early=g.get("width") if g.get("kind") == "pinch" else None)
            # the object as seen just before closing, in the hand's frame
            c, s = np.cos(arm.yaw()), np.sin(arm.yaw())
            Rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
            P0 = e.P.copy()
            if g.get("center") is not None:     # a round thing: only what lies inside its rim (not what it stands on)
                dr = np.linalg.norm(P0[:, :2] - g["center"], axis=1)
                inside = dr < g["R"] + 0.012
                if inside.sum() > 20:
                    if any(k in e.kind.lower() for k in ("mug", "cup")):
                        zb = float(P0[inside, 2].min())    # a mug's handle sticks out of the rim well above its base: keep it
                        inside |= (dr < g["R"] + 0.05) & (P0[:, 2] > zb + 0.015)
                    P0 = P0[inside]
                    e.P = P0
            bottom = min(P0[:, 2].min(), self.support_z(P0))
            P0 = np.concatenate([P0, np.c_[P0[:, :2], np.full(len(P0), bottom)]])     # the underside rests on the support
            local = (P0 - gp0) @ Rz
            cur = arm.pos()
            flat = "plate" in e.kind.lower()
            h_obj = float(np.ptp(P0[:, 2]))
            # tall things go up farther before the check, so that much of where they stood is empty if they came along
            lift = 0.10 if flat else float(np.clip(0.045 + (h_obj - 0.06), 0.045, 0.10))
            up = np.array([cur[0], cur[1], cur[2] + lift])
            if self.reach(cur[:2], cur[2]) < 0.36:
                # right in front of the arm's base, the elbow is folded to its stop: lift away from the base, not straight up
                r = cur[:2] - self.base_xy
                up[:2] += r / (np.linalg.norm(r) + 1e-9) * 0.06
            arm.goto(up, yaw=yaw, tol=0.01, max_n=25, vmax=0.6 if not flat else 0.4)
            if arm.opening() > 0.003 and self.lifted(P0, local):     # fingers shut on nothing read below 3 mm
                self.held = dict(name=name, yaw=yaw, grasp=g, local=local)
                e.moved = True
                self.remodel_held(P0)
                arm.slip_watch = arm.opening() if arm.opening() > 0.006 else 0.0
                return
            self.log(f"  grasp of {name} failed (try {attempt + 1}): opening {arm.opening():.4f}")
            slipped = slipped or arm.opening() > 0.008       # it was between the fingers but did not come up
            arm.set_grip(False, 6)
            arm.tilt = 0.0
            self.refresh(moved=(name,))
        raise SkillError(f"could not grasp {name}")

    def lifted(self, P0, local):
        """After lifting: is the object gone from where it stood (cameras)? Fingers closed on air or on an edge that
        slipped leave it in place."""
        sc = self.look()
        self._lift_look = sc
        if len(sc.P) < 30:
            return True
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        now = local @ Rz.T + self.arm.pos()
        # if it came up, something hangs under the hand above where its top was (that space was empty before): count
        # what the cameras see there (the arm itself is already left out of the cloud)
        own = now[: len(now) // 2]
        z_hi = float(P0[:, 2].max())
        gp = self.arm.pos()
        lift_dz = float(np.median(now[:, 2] - P0[:, 2]))          # how far the hand came up since it closed
        rr = max(0.05, float(np.max(np.linalg.norm(own[:, :2] - gp[:2], axis=1))) + 0.03)
        col = sc.P[(np.linalg.norm(sc.P[:, :2] - gp[:2], axis=1) < rr) & (sc.P[:, 2] > z_hi + 0.01)
                   & (sc.P[:, 2] < z_hi + lift_dz + 0.02)]
        if len(col) and len(self.S):                 # not what stood there before (a taller neighbour)
            col = col[~np.isfinite(cKDTree(self.S).query(col, k=1, distance_upper_bound=0.006)[0])]
        if os.environ.get("K9D_DEBUG_LIFT"):
            near = sc.P[np.linalg.norm(sc.P[:, :2] - gp[:2], axis=1) < rr]
            print(f"    lift col dbg: sc {len(sc.P)} pts; within r={rr:.3f} of hand: {len(near)} z {near[:,2].min() if len(near) else 0:.3f}..{near[:,2].max() if len(near) else 0:.3f}; z_hi {z_hi:.3f} hand z {gp[2]:.3f}; col {len(col)}")
            np.save("/tmp/lift_sc.npy", sc.P)
            import perceive as pc_
            Rb = pc_.robot_cloud(self.sim)
            if len(col):
                dr_, _ = cKDTree(Rb).query(col, k=1)
                print(f"    lift col pts: z {col[:,2].min():.3f}..{col[:,2].max():.3f} dist to robot {np.percentile(dr_, [0, 50, 100]).round(3)} xy dist to hand {np.percentile(np.linalg.norm(col[:, :2] - gp[:2], axis=1), [0, 50, 100]).round(3)}")
        if len(col) >= 15:
            return True
        top = P0[P0[:, 2] > P0[:, 2].min() + 0.008]            # its visible body, not the underside it stood on
        d_now, _ = cKDTree(now).query(top, k=1) if len(top) else (np.zeros(0), None)
        top = top[d_now > 0.02]                               # parts that would have moved away if lifted
        # look along each camera ray: is the spot still filled (the object stayed), seen through (it came along),
        # or hidden behind the arm? Hidden spots do not count either way.
        import perceive as pc

        def filled(Pts):
            """Per point: seen filled (something there), seen empty (the camera sees past it), or neither (hidden)."""
            fil = np.zeros(len(Pts), bool)
            emp = np.zeros(len(Pts), bool)
            for v in sc.views:
                uv, z = pc.project(v, Pts)
                u = np.round(uv[:, 0]).astype(int)
                w = np.round(uv[:, 1]).astype(int)
                ok = (z > 0.05) & (u >= 0) & (u < v["W"]) & (w >= 0) & (w < v["H"])
                d = np.full(len(Pts), np.nan)
                d[ok] = v["depth"][w[ok], u[ok]]
                fil |= ok & (np.abs(d - z) < 0.012)
                emp |= ok & (d > z + 0.015)
            return fil, emp & ~fil
        # (hidden behind the hand) then: where it stood should now be empty, judged by its upper part (a support seen
        # inside a rim, like a stove under a bowl, stays put either way)
        z0 = P0[:, 2].min()
        hh = float(np.ptp(P0[:, 2]))
        for dz in (max(0.025, 0.45 * hh), 0.025, 0.012):
            tt = top[top[:, 2] > z0 + dz]
            if len(tt) >= 15:
                break
        still, gone = filled(tt)
        n = int(still.sum() + gone.sum())
        if n >= 10 and still.sum() > 0.6 * n:
            self.log(f"  {still.sum() / n:.0%} of the object is still where it stood: not lifted")
            return False
        if n >= 10:
            self.log(f"  nothing hangs under the hand ({len(col)} points) and where it stood is empty: pushed away, not lifted")
            return False
        self.log(f"  lift check: hidden from the cameras ({len(col)} points under the hand): taking it as lifted")
        return True

    def _slide_blocked(self, c, end, R, O):
        """Would pushing a flat thing of radius R from c to end sweep into anything (O: other points above the table)?
        The fingers go down behind it; the hand above them is wide, so only tall things matter there."""
        v = end - c
        dist = float(np.linalg.norm(v))
        if dist < 1e-6 or not len(O):
            return False
        u = v / dist
        start = c - u * (R + 0.03)
        q = O[:, :2] - start
        along = q @ u
        across = np.abs(q @ np.array([-u[1], u[0]]))
        plate = (along > -0.03) & (along < dist + 2 * R + 0.03) & (across < R + 0.01)
        hand = (along > -0.05) & (along < dist + 0.03) & (across < 0.11) & (O[:, 2] > self.table_z + 0.03)
        return bool(np.any(plate | hand))

    def _slide_waypoint(self, c, spot, R, O):
        """A point to push to first so that both straight pushes (c -> w -> spot) are clear, shortest first."""
        lo = np.minimum(c, spot) - 0.16
        hi = np.maximum(c, spot) + 0.16
        blo, bhi = self.scene.bounds
        best = None
        for x in np.arange(lo[0], hi[0] + 1e-9, 0.02):
            for y in np.arange(lo[1], hi[1] + 1e-9, 0.02):
                w = np.array([x, y])
                if np.any(w - R < blo) or np.any(w + R > bhi) or self.reach(w, self.table_z + 0.012) > 0.778 \
                        or np.linalg.norm(w - self.base_xy) < 0.30:
                    continue
                cost = np.linalg.norm(w - c) + np.linalg.norm(spot - w)
                if best is not None and cost >= best[0]:
                    continue
                if not self._slide_blocked(c, w, R, O) and not self._slide_blocked(w, spot, R, O):
                    best = (cost, w)
        return None if best is None else best[1]

    def _push_flat(self, name, c, end, R):
        arm = self.arm
        v = end - c
        dist = float(np.linalg.norm(v))
        u = v / dist
        start = c - u * (R + 0.03)
        yaw = arm.best_yaw(float(np.arctan2(u[1], u[0])) + np.pi / 2, at=start)
        z = self.table_z + 0.011
        arm.set_grip(False, 3)
        self.transit(start, z + 0.06, yaw, exclude=(name,))
        arm.set_opening(0.07)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.5, open_to=0.07, xy_first=True)
        stop = start + u * dist
        arm.goto([stop[0], stop[1], z], yaw=yaw, tol=0.006, max_n=60, vmax=0.4, open_to=0.07)
        cur = arm.pos()
        arm.goto([cur[0] - u[0] * 0.02, cur[1] - u[1] * 0.02, z + 0.08], yaw=yaw, tol=0.02, max_n=20)
        self.refresh(moved=(name,))
        self.ent[name].moved = True

    def _drag_blocked(self, c, end, R, O):
        """Would a plate of radius R dragged from c to end (the hand right above it) run into anything?"""
        v = end - c
        dist = float(np.linalg.norm(v))
        if dist < 1e-6 or not len(O):
            return False
        u = v / dist
        q = O[:, :2] - c
        along = q @ u
        across = np.abs(q @ np.array([-u[1], u[0]]))
        seg = np.linalg.norm(q - np.outer(np.clip(along, 0.0, dist), u), axis=1)      # distance to the way itself
        under = np.linalg.norm(q, axis=1) < R                     # under its rim now (what it leans on): moving off is fine
        plate = (seg < R + 0.006) & ~under
        return bool(np.any(plate)) or self._drag_hand(c, end, O) is None

    def _drag_hand(self, c, end, O):
        """Yaw for the hand while dragging from c to end (fingers in a line along the way, or side by side across
        it): one whose wide hand sweeps clear of everything tall; None if neither does."""
        v = end - c
        dist = float(np.linalg.norm(v))
        u = v / (dist + 1e-9)
        # the hand's wide housing starts about 4 cm above the fingertips, which press on the plate's floor
        T = O[O[:, 2] > self.table_z + 0.042] if len(O) else O
        q = T[:, :2] - c
        along = q @ u
        across = np.abs(q @ np.array([-u[1], u[0]]))
        yaw_along = float(np.arctan2(u[1], u[0]))
        for yaw, la, lc in ((yaw_along, 0.104, 0.042), (yaw_along + np.pi / 2, 0.042, 0.104)):
            if not np.any((along > -la) & (along < dist + la) & (across < lc)):
                return yaw
        return None

    def drag_to(self, name, ref, rel):
        """Move a plate along the table by pressing the closed fingertips down on its flat middle and moving: it
        follows the fingers (they grip it far better than the table does). Around anything in the way if needed."""
        arm = self.arm
        e = self.ent[name]
        self.relocate(name)

        def centre(P):
            return ring_center(P, rmin=0.04, rmax=0.15)[0]
        c = centre(e.P)
        R = float(np.percentile(np.linalg.norm(e.P[:, :2] - c, axis=1), 98))
        ctr, half, surf, walls = self.target_surface(ref, "on")
        T = self.ent[ref].P
        d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
        ext = float(np.max((T[:, :2] - ctr) @ d))
        spot = ctr + d * (ext + R + 0.025)
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.006]
        if len(O):                       # something already lies there: the nearest clear spot on that side
            pp = np.array([-d[1], d[0]])
            cands = sorted(((a, b) for a in (0.0, 0.01, -0.008, 0.02) for b in (0.0, 0.01, -0.01, 0.02, -0.02, 0.03, -0.03)),
                           key=lambda ab: abs(ab[0]) + abs(ab[1]))
            for a, b in cands:
                q = spot + d * a + pp * b
                if not np.any(np.linalg.norm(O[:, :2] - q, axis=1) < R + 0.004):
                    if a or b:
                        self.log(f"  dragging {name}: the spot is taken; ({q[0]:.3f},{q[1]:.3f}) instead")
                    spot = q
                    break
        for it in range(3):
            dist = float(np.linalg.norm(spot - c))
            if dist < 0.012:
                return True
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            path = [spot]
            if self._drag_blocked(c, spot, R, O):
                orig = self._slide_blocked
                self._slide_blocked = self._drag_blocked          # the same search, with the drag's own sweep
                try:
                    w = self._slide_waypoint(c, spot, R, O)
                finally:
                    self._slide_blocked = orig
                if w is None:
                    self.log(f"  dragging {name}: no clear way" + ("" if it else "; lifting it instead"))
                    return it > 0
                path = [w, spot]
                self.log(f"  dragging {name}: around, by ({w[0]:.3f},{w[1]:.3f})")
            self.log(f"  dragging {name} {dist * 100:.0f} cm toward the {rel} of {ref} (try {it + 1})")
            for q in path:
                P = e.P
                mid = P[np.linalg.norm(P[:, :2] - c, axis=1) < 0.025]
                zf = float(np.median(mid[:, 2])) if len(mid) >= 5 else self.table_z + 0.007
                zp = zf - 0.0015                               # pads 6 mm into the plate's floor: they press on it
                yh = self._drag_hand(c, q, O)
                yaw = arm.best_yaw(yh if yh is not None else float(np.arctan2(q[1] - c[1], q[0] - c[0])), at=c)
                if arm.grip < 0 or arm.opening() > 0.01:
                    arm.set_grip(True, 6)
                self.transit(c, max(zf + 0.05, float(P[:, 2].max()) + 0.03), yaw, exclude=(name,))
                arm.goto([c[0], c[1], zp + 0.012], yaw=yaw, tol=0.004, max_n=25, vmax=0.5, xy_first=True)
                arm.goto([c[0], c[1], zp], yaw=yaw, tol=0.003, max_n=12, vmax=0.3)
                h0 = arm.pos()
                arm.goto([q[0], q[1], zp], yaw=yaw, tol=0.005, max_n=70, vmax=0.4)
                cur = arm.pos()
                e.P = e.P + np.array([cur[0] - h0[0], cur[1] - h0[1], 0.0])     # it came along with the fingers
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                self.refresh(moved=(name,))
                e.moved = True
                self.relocate(name)
                c = centre(e.P)
        return True

    def slide_to(self, name, ref, rel):
        """Push a flat thing (a plate) along the table to the rel side of ref, with the open fingers side by side
        behind it, instead of lifting it (held by its rim it tips in the hand and lands off target). If the straight
        way is blocked, push it around (two straight pushes). Returns False (nothing done) when no way is clear."""
        e = self.ent[name]
        self.relocate(name)
        P = e.P

        def centre(P):
            return ring_center(P, rmin=0.04, rmax=0.15)[0] if "plate" in e.kind.lower() else footprint_centre(P, e.kind)
        c = centre(P)
        R = float(np.percentile(np.linalg.norm(P[:, :2] - c, axis=1), 98))
        ctr, half, surf, walls = self.target_surface(ref, "on")
        T = self.ent[ref].P
        d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
        ext = float(np.max((T[:, :2] - ctr) @ d))
        spot = ctr + d * (ext + R + 0.025)
        detoured = False
        for it in range(3):
            dist = float(np.linalg.norm(spot - c))
            if dist < 0.015:
                return True
            O = self.others(exclude=(name,))
            O = O[O[:, 2] > self.table_z + 0.006]
            if self._slide_blocked(c, spot, R, O):
                w = None if detoured else self._slide_waypoint(c, spot, R, O)
                if w is None:
                    self.log(f"  sliding {name}: something is in the way; lifting it instead")
                    return it > 0
                detoured = True
                self.log(f"  sliding {name}: the straight way is blocked; around it, first to ({w[0]:.3f},{w[1]:.3f})")
                self._push_flat(name, c, w, R)
            else:
                self.log(f"  sliding {name} {dist * 100:.0f} cm toward the {rel} of {ref} (push {it + 1})")
                self._push_flat(name, c, spot, R)
            self.relocate(name)
            c = centre(e.P)
        return True

    def wedged(self, name, g):
        """Points of other things between or right at the fingers at the planned grasp (they would be pinched too)."""
        if g.get("kind") not in ("pinch", "handle"):
            return None
        S = self.others(exclude=(name,))
        if not len(S):
            return None
        o = min(0.08, (g.get("sweep") or g.get("width") or 0.056) + 0.024)
        u = np.array([np.cos(g["yaw"]), np.sin(g["yaw"])])
        v = np.array([-u[1], u[0]])
        rel = S - g["p"]
        sel = (np.abs(rel[:, :2] @ u) < o / 2 + 0.012) & (np.abs(rel[:, :2] @ v) < 0.016) & (rel[:, 2] > -0.017) & (rel[:, 2] < 0.03)
        return S[sel] if sel.sum() >= 6 else None

    def hand_hits(self, name, g):
        """Points of other things the open hand itself (its wide housing or a finger) would hit at the planned grasp."""
        if g.get("kind") not in ("pinch", "handle", "rim"):
            return None
        S = self.others(exclude=(name,))
        if not len(S):
            return None
        o = min(0.08, (g.get("sweep") or g.get("width") or 0.056) + 0.024) if g.get("kind") != "rim" else 0.08
        u = np.array([np.cos(g["yaw"]), np.sin(g["yaw"])])
        v = np.array([-u[1], u[0]])
        rel = S - g["p"]
        a = np.abs(rel[:, :2] @ u)
        b = np.abs(rel[:, :2] @ v)
        z = rel[:, 2]
        hand = (a < 0.108) & (b < 0.038) & (z > 0.03) & (z < 0.3)
        fing = (a > o / 2 - 0.004) & (a < o / 2 + 0.02) & (b < 0.016) & (z > -0.012) & (z < 0.3)
        H = S[hand | fing]
        return H if len(H) >= 8 else None

    def push_away(self, name, Q, dist=0.05):
        """Push the object straight away from Q (points of a neighbour the hand would hit) with closed fingers."""
        arm = self.arm
        e = self.ent[name]
        P = e.P
        ctr = footprint_centre(P)
        d = ctr - Q[:, :2].mean(0)
        d /= np.linalg.norm(d) + 1e-9
        O = self.others(exclude=(name,))
        O = O[(O[:, 2] > self.table_z + 0.006) & (np.linalg.norm(O[:, :2] - ctr, axis=1) < 0.3)]
        r = float(np.max((ctr - P[:, :2]) @ d))
        start = ctr - d * (r + 0.025)
        F = P[:, :2] + d * dist
        if len(O):
            room = float(np.min(np.linalg.norm(O[:, :2] - start, axis=1)))
            ahead = float(np.min(np.linalg.norm(O[:, None, :2] - F[None, :: max(1, len(F) // 200)], axis=2)))
            if room < 0.015 or ahead < 0.01:
                self.log(f"  the hand would hit something next to {name}, and there is no room to push it away")
                return False
        self.log(f"  the hand would hit something next to {name}: pushing it {dist * 100:.0f} cm away first")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = max(self.table_z + 0.012, float(P[:, 2].min()) + 0.008)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(name,))
        zs = max(top + 0.05, float(P[:, 2].max()) + 0.05)
        arm.goto([start[0], start[1], max(zs, min(cur[2], zs + 0.1))], yaw=yaw, tol=0.02, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.6, xy_first=True)
        p0 = arm.pos()
        endp = start + d * (dist + 0.025)
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.006, max_n=40, vmax=0.5)
        moved = float((arm.pos() - p0)[:2] @ d) - 0.025
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.015, cur[1] - d[1] * 0.015, zs], yaw=yaw, tol=0.02, max_n=25)
        arm.set_grip(False, 4)
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(name,))
        return True

    def slide_free(self, name, Q):
        """The object is pressed against another (Q: the other's points where a finger must go): push it a few cm
        along its own length, away from that other thing, with closed fingers, so that a finger fits beside it."""
        arm = self.arm
        e = self.ent[name]
        P = e.P
        ctr = footprint_centre(P)
        Qc = Q[:, :2].mean(0)
        X = P[:, :2] - P[:, :2].mean(0)
        w, V = np.linalg.eigh(X.T @ X)
        d0 = V[:, 1] if w[1] > 1.5 * w[0] else (ctr - Qc) / (np.linalg.norm(ctr - Qc) + 1e-9)
        dist = 0.045
        O = self.others(exclude=(name,))
        O = O[(O[:, 2] > self.table_z + 0.006) & (np.linalg.norm(O[:, :2] - ctr, axis=1) < 0.25)]
        best = None
        for d in (d0, -d0):                    # the way that takes it farther from what it is pressed against
            r = float(np.max((ctr - P[:, :2]) @ d))
            start = ctr - d * (r + 0.025)
            room = float(np.min(np.linalg.norm(O[:, :2] - start, axis=1))) if len(O) else 1.0
            F = P[:, :2] + d * dist
            gap = float(np.min(np.linalg.norm(Q[:, None, :2] - F[None, :: max(1, len(F) // 200)], axis=2)))
            key = (room >= 0.015, gap)
            if best is None or key > best[0]:
                best = (key, d, r, start, room, gap)
        (ok, gap), d, r, start, room, _ = best
        if not ok:
            self.log(f"  {name} is pressed against something, and there is no room to push it free")
            return False
        self.log(f"  {name} is pressed against something where a finger must go: pushing it {dist*100:.0f} cm along its length first")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = max(self.table_z + 0.012, float(P[:, 2].min()) + 0.008)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(name,))
        zs = max(top + 0.05, float(P[:, 2].max()) + 0.05)
        arm.goto([start[0], start[1], max(zs, min(cur[2], zs + 0.1))], yaw=yaw, tol=0.02, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.6, xy_first=True)
        p0 = arm.pos()
        endp = start + d * (dist + 0.025)
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.006, max_n=40, vmax=0.5)
        moved = float((arm.pos() - p0)[:2] @ d) - 0.025
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.015, cur[1] - d[1] * 0.015, zs], yaw=yaw, tol=0.02, max_n=25)
        arm.set_grip(False, 4)
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(name,))
        return True

    def _hanging(self, sc, zmin, static=None):
        """Points of what the fingers hold, as seen in the look sc: the connected piece next to the grip site, inside
        the hand's column, above zmin (and not part of the static scene, when given)."""
        Hm = self.held_points()
        gp = self.arm.pos()
        r = float(np.max(np.linalg.norm(Hm[:, :2] - gp[:2], axis=1))) + 0.05
        Q = sc.P[(np.linalg.norm(sc.P[:, :2] - gp[:2], axis=1) < r) & (sc.P[:, 2] < gp[2] + 0.01) & (sc.P[:, 2] > zmin)]
        if static is not None and len(static) and len(Q):
            Q = Q[~np.isfinite(cKDTree(static).query(Q, k=1, distance_upper_bound=0.006)[0])]
        if len(Q) < 30:
            return None
        pairs = cKDTree(Q).query_pairs(0.012, output_type="ndarray")
        comp = vscene._components(len(Q), pairs)
        d, j = cKDTree(Q).query(Hm, k=1, distance_upper_bound=0.01)
        seed = set(comp[j[np.isfinite(d)]].tolist()) | set(comp[np.linalg.norm(Q - gp, axis=1) < 0.04].tolist())
        if not seed:
            return None
        New = Q[np.isin(comp, list(seed))]
        return New if len(New) >= 30 and np.ptp(New[:, 2]) < 0.25 else None

    def _set_model(self, Pw):
        gp = self.arm.pos()
        bottom = Pw[:, 2].min()
        Both = np.concatenate([Pw, np.c_[Pw[:, :2], np.full(len(Pw), bottom)]])
        c, s_ = np.cos(self.arm.yaw()), np.sin(self.arm.yaw())
        Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])
        self.held["local"] = (Both - gp) @ Rz

    def remodel_held(self, P0):
        """Right after lifting: what hangs under the hand, as the cameras see it now, becomes the held object's model
        when it shows more of the object than the first view did (a far or half-hidden object was seen only in part),
        or when it hangs lower than the model (a plate held by its rim tips down)."""
        sc = getattr(self, "_lift_look", None)
        if sc is None or len(sc.P) < 30:
            return
        Hm = self.held_points()
        own = Hm[: len(Hm) // 2]
        static = self.S[~np.isfinite(cKDTree(P0).query(self.S, k=1, distance_upper_bound=0.01)[0])]
        New = self._hanging(sc, self.support_z(P0) + 0.008, static)
        if New is None:
            return
        flat = np.ptp(own[:, 2]) < 0.03
        if New[:, 2].min() < Hm[:, 2].min() - (0.02 if flat else 0.035) and len(New) > 0.5 * len(own):
            self._set_model(New)
            self.log(f"  held {self.held['name']}: hangs {100 * (Hm[:, 2].min() - New[:, 2].min()):.1f} cm lower than it stood: model from the view after lifting")
            return
        if len(New) < 0.8 * len(own):
            return
        Both = np.unique(np.round(np.vstack([own, New]) / 0.004).astype(np.int64), axis=0) * 0.004
        if len(Both) < 1.15 * len(own):
            return
        self._set_model(np.vstack([Both, own[own[:, 2] < own[:, 2].min() + 0.002]]))
        self.log(f"  held {self.held['name']}: model rebuilt from the view after lifting ({len(own)} -> {len(Both)} points)")

    def rehang(self, surf):
        """Over the target, before letting go: does the held thing hang lower than its model? Then what the cameras
        see hanging from the fingers becomes the model."""
        sc = self.look()
        if len(sc.P) < 30:
            return False
        Hm = self.held_points()
        own = Hm[: len(Hm) // 2]
        New = self._hanging(sc, surf + 0.008)
        if New is None or New[:, 2].min() > Hm[:, 2].min() - (0.02 if np.ptp(own[:, 2]) < 0.03 else 0.035):
            return False
        self._set_model(New)
        self.log(f"  held {self.held['name']} hangs {100 * (Hm[:, 2].min() - New[:, 2].min()):.1f} cm lower than modelled: taking what is seen")
        return True

    def relocate(self, name, search=0.10):
        """Has this entity been pushed since it was last seen? If its points no longer match the current view, slide its
        shape over the view to where it fits now (an arm passing by can bump a light bowl)."""
        e = self.ent[name]
        if any(k in e.kind.lower() for k in ("basket", "tray", "caddy", "compartment", "cabinet", "drawer", "stove", "rack", "microwave")):
            return                                 # big things do not get bumped aside
        S = self.S
        if self.held and len(S):                   # everything in view but the held object itself
            S = S[~np.isfinite(cKDTree(self.held_points()).query(S, k=1, distance_upper_bound=0.015)[0])]
        if len(S) < 30 or len(e.P) < 20:
            return
        tree = cKDTree(S)
        R = e.P[:: max(1, len(e.P) // 400)]

        def score(t):
            return int(np.isfinite(tree.query(R + t, k=1, distance_upper_bound=0.008)[0]).sum())
        s0 = score(np.zeros(3))
        if os.environ.get("K9D_DEBUG_RELOC"):
            print(f"    relocate {name}: support {s0}/{len(R)}")
        if s0 > 0.8 * len(R):
            return
        best, bt = s0, np.zeros(3)
        for dx in np.arange(-search, search + 1e-9, 0.01):
            for dy in np.arange(-search, search + 1e-9, 0.01):
                t = np.array([dx, dy, 0.0])
                sc_ = score(t)
                if sc_ > best:
                    best, bt = sc_, t
        for step in (0.005, 0.0025):
            for _ in range(2):
                cands = [bt + np.array([i * step, j * step, 0.0]) for i in (-1, 0, 1) for j in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        if os.environ.get("K9D_DEBUG_RELOC"):
            print(f"    relocate {name}: best {best}/{len(R)} at {np.round(bt, 3)}")
        if best < 0.5 * len(R) or best < 1.6 * s0 + 10 or np.linalg.norm(bt) < 0.008:
            return
        moved = e.P + bt
        d, j = tree.query(moved, k=1, distance_upper_bound=0.008)
        core = S[np.unique(j[np.isfinite(d)])]
        d2, _ = cKDTree(core).query(S, k=1, distance_upper_bound=0.008)
        lo, hi = moved.min(0) - 0.02, moved.max(0) + 0.02
        newP = S[np.isfinite(d2) & np.all(S > lo, axis=1) & np.all(S < hi, axis=1)]
        e.P = newP if len(newP) >= 0.5 * len(e.P) else moved
        e.moved = True
        self.log(f"  {name} has moved by ({bt[0]*100:.1f},{bt[1]*100:.1f}) cm since it was seen: following it")

    def support_z(self, P):
        """Height of whatever an object stands on: the highest other point right under its footprint, or the table."""
        S = self.S
        if not len(S):
            return self.table_z
        lo = P[:, 2].min()
        foot = P[P[:, 2] < lo + 0.01][:, :2]
        if not len(foot):
            return self.table_z
        sel = (S[:, 2] < lo - 0.004) & (S[:, 2] > lo - 0.06)
        cand = S[sel]
        if not len(cand):
            return self.table_z
        d, _ = cKDTree(foot).query(cand[:, :2], k=1)
        under = cand[d < 0.01]
        return float(under[:, 2].max()) if len(under) else self.table_z

    # ---------------------------------------------------------------- place
    def target_surface(self, name, mode):
        """(centre xy, half extents, surface z, walls) for putting something on/in an entity."""
        T = self.ent[name].P
        kind = self.ent[name].kind.lower()
        if "drawer" in kind:
            ctr, half, floor, Q = self.drawer_inside(name)
            return ctr, half, floor, None
        if "cabinet" in kind:
            # the cabinet's lid: the highest big flat layer of the whole cabinet (whatever part of it the planner named)
            from vfixtures import group_of
            G = group_of(self.others(), T)
            if len(G) < 30:
                G = T
            z = G[:, 2]
            bins = np.arange(z.min(), z.max() + 0.012, 0.006)
            hh, e = np.histogram(z, bins=bins)
            big = np.where(hh > 0.3 * hh.max())[0]
            topz = (e[big[-1]] + e[big[-1] + 1]) / 2 if len(big) else float(np.percentile(T[:, 2], 95))
            # the lid is a wide flat layer: the highest layer covering at least 150 cm2 (not a rack's thin top bars)
            found = False
            for bi in np.where(hh > 0.1 * hh.max())[0][::-1]:
                zc = (e[bi] + e[bi + 1]) / 2
                Lp = G[np.abs(z - zc) < 0.008]
                if len(np.unique(np.floor(Lp[:, :2] / 0.01).astype(int), axis=0)) >= 150:
                    topz, found = zc, True
                    break
            if not found:
                # what was named has no lid (the planner pointed at something else standing by): the cabinet is the
                # nearby thing with a wide flat top, well above the table
                O = self.others()
                O = O[(O[:, 2] > self.table_z + 0.08) & (np.linalg.norm(O[:, :2] - T[:, :2].mean(0), axis=1) < 0.5)]
                if len(O) > 30:
                    zb = np.arange(O[:, 2].min(), O[:, 2].max() + 0.012, 0.006)
                    h2, e2 = np.histogram(O[:, 2], bins=zb)
                    best = None
                    for bi in np.where(h2 > 20)[0]:
                        zc = (e2[bi] + e2[bi + 1]) / 2
                        Lp = O[np.abs(O[:, 2] - zc) < 0.008]
                        cells = len(np.unique(np.floor(Lp[:, :2] / 0.01).astype(int), axis=0))
                        if cells >= 150 and (best is None or cells > best[0]):
                            best = (cells, zc)
                    if best is not None:
                        topz = best[1]
                        G = O
                        z = G[:, 2]
                        self.log(f"  cabinet top {name}: what was named has no lid; the wide flat top at z {topz:.3f} nearby instead")
            lid = G[np.abs(z - topz) < 0.008]
            if len(lid) > 30:                    # the lid itself: the biggest solid flat piece at that height
                from scipy import ndimage
                cell = 0.01
                l0 = lid[:, :2].min(0) - 0.02
                ij = ((lid[:, :2] - l0) / cell).astype(int)
                occ = np.zeros(ij.max(0) + 3, bool)
                occ[ij[:, 0], ij[:, 1]] = True
                occ = ndimage.binary_closing(occ, iterations=1)
                core = ndimage.binary_erosion(occ, iterations=2)      # thin joins and strips (a rack's edge) go
                labc, kc = ndimage.label(core)
                if kc:
                    bigc = np.argmax(ndimage.sum(core, labc, range(1, kc + 1))) + 1
                    keep = ndimage.binary_dilation(labc == bigc, iterations=2) & occ
                    sel = keep[ij[:, 0], ij[:, 1]]
                    if sel.sum() > 30:
                        lid = lid[sel]
            if len(lid) > 30:
                lo2, hi2 = lid[:, :2].min(0), lid[:, :2].max(0)
                self.log(f"  cabinet top {name}: lid z {topz:.3f} x {lo2[0]:.3f}..{hi2[0]:.3f} y {lo2[1]:.3f}..{hi2[1]:.3f}")
                return (lo2 + hi2) / 2, np.maximum((hi2 - lo2) / 2 - 0.05, 0.005), float(np.percentile(lid[:, 2], 90)), None
        if "compartment" in kind or ("caddy" in kind and mode == "in"):
            r = self.compartment(name)
            if r is not None:
                return r
        if "basket" in kind or "tray" in kind:
            # the whole basket (the planner may name only part of it): its rim's rectangle and its floor
            import cv2
            from vfixtures import group_of
            G = group_of(self.others(exclude=[n for n in self.ent if n != name]), T, box=0.2)
            lo_t, hi_t = T.min(0) - 0.04, T.max(0) + 0.04       # more of the basket, not things leaning on it
            G = G[np.all((G[:, :2] > lo_t[:2]) & (G[:, :2] < hi_t[:2]), axis=1)]
            if len(G) > len(T):
                T = G
            rimz = np.percentile(T[:, 2], 97)
            rim = T[T[:, 2] > rimz - 0.02]
            (cx, cy), (w, h), ang = cv2.minAreaRect((rim[:, :2] * 1000).astype(np.float32))
            c = np.array([cx, cy]) / 1000.0
            th = np.radians(ang)
            ax = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
            loc = (T[:, :2] - c) @ ax
            inner = np.all(np.abs(loc) < np.maximum(np.array([w, h]) / 2000.0 - 0.02, 0.01), axis=1)
            floor = float(np.percentile(T[inner, 2], 10)) if inner.sum() > 10 else T[:, 2].min()
            halfw = np.maximum(np.array([w, h]) / 2000.0 - 0.045, 0.005)
            self.log(f"  basket {name}: entity {len(self.ent[name].P)} group {len(G)} rim z {rimz:.3f} rect c ({c[0]:.3f},{c[1]:.3f}) {w:.0f}x{h:.0f} mm floor {floor:.3f}")
            half = np.abs(ax) @ halfw
            return c, half, floor, T[~inner]
        lo, hi = T.min(0), T.max(0)
        ctr = (lo[:2] + hi[:2]) / 2
        half = (hi[:2] - lo[:2]) / 2
        container = mode == "in" or any(k in kind for k in ("basket", "bowl", "tray", "caddy", "box", "drawer", "pan", "pot"))
        if container:
            c, top = ring_center(T) if any(k in kind for k in ("bowl", "pan", "pot")) else (ctr, None)
            inner = np.all(np.abs(T[:, :2] - c) < np.maximum(half - 0.025, 0.01), axis=1)
            floor = float(np.percentile(T[inner, 2], 15)) if inner.sum() > 10 else lo[2]
            walls = T[~inner]
            return c, np.maximum(half - 0.04, 0.005), floor, walls
        # a flat surface: its top layer
        topz = float(np.percentile(T[:, 2], 95))
        layer = T[T[:, 2] > topz - 0.012]
        lo2, hi2 = layer[:, :2].min(0), layer[:, :2].max(0)
        ctr2 = (lo2 + hi2) / 2
        if "burner" in kind or "stove" in kind:     # a burner: the middle of its own points
            ctr2 = np.median(T[:, :2], axis=0)
        if "plate" in kind:                         # a plate: the centre of its whole rim circle (as seen now)
            from vfixtures import group_of
            G = group_of(self.others(exclude=[n for n in self.ent if n != name]), T, box=0.12)
            G = G[(G[:, 2] < T[:, 2].max() + 0.008) & (np.linalg.norm(G[:, :2] - T[:, :2].mean(0), axis=1) < 0.13)]
            ctr2 = ring_center(np.vstack([T, G]) if len(G) else T, rmin=0.04, rmax=0.15)[0]
        return ctr2, np.maximum((hi2 - lo2) / 2 - 0.03, 0.005), topz, None

    def compartment(self, name):
        """A holder with compartments (a desk caddy): find its compartments from above (the low areas its walls
        enclose) and pick the one the instruction means ("back", "front", "left", "right": as the cameras look at the
        table, back = away from them, left = their left), else the one the planner's marks fall in."""
        import cv2
        from scipy import ndimage
        from vfixtures import group_of
        T = self.ent[name].P
        # what the cameras see now, plus the first view (the arm may hide part of the holder now; holders stay put)
        now = self.others()
        first = np.vstack([self.scene.P, getattr(self, "seen_extra", np.zeros((0, 3)))])
        if len(now):
            dd, _ = cKDTree(now).query(first, k=1, distance_upper_bound=0.006)
            first = first[~np.isfinite(dd)]
        C = group_of(np.vstack([now, first]), T, box=0.3)
        C = C[C[:, 2] > self.table_z + 0.004]
        if os.environ.get("K9D_DUMP_HOLDER"):
            np.save(os.environ["K9D_DUMP_HOLDER"], np.r_[C, [[self.table_z, 0, 0]]])
        if len(C) < 200:
            self.log(f"  compartments of {name}: holder not found ({len(C)} points)")
            return None
        (cx, cy), (w, h), ang = cv2.minAreaRect((C[:, :2] * 1000).astype(np.float32))
        c0 = np.array([cx, cy]) / 1000.0
        th = np.radians(ang)
        ax = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])    # columns: the holder's own axes
        uv = (C[:, :2] - c0) @ ax
        cell = 0.008
        lo = np.array([-w, -h]) / 2000.0
        n = np.maximum(np.ceil(np.array([w, h]) / 1000.0 / cell).astype(int), 1)
        ij = np.clip(((uv - lo) / cell).astype(int), 0, n - 1)
        top = np.full(n, -np.inf)
        np.maximum.at(top, (ij[:, 0], ij[:, 1]), C[:, 2])
        seen = np.isfinite(top)
        zf = float(np.percentile(top[seen], 10)) if seen.any() else self.table_z
        wall = top > max(self.table_z + 0.045, zf + 0.035)      # walls stand well above the compartments' floors
        wall = ndimage.binary_dilation(wall, iterations=1)       # close small gaps in thin walls
        lab, k = ndimage.label(~wall)
        comps = []
        for q in range(1, k + 1):
            cells = np.argwhere(lab == q)
            if len(cells) < 6:
                continue
            a0, a1 = cells.min(0), cells.max(0) + 1
            if a0[0] == 0 and a1[0] == n[0] and a0[1] == 0 and a1[1] == n[1]:
                continue
            if min(a1 - a0) * cell + 2 * cell < 0.035:                  # a gap along a wall, not a compartment
                continue
            ulo, uhi = lo + a0 * cell - cell, lo + a1 * cell + cell      # undo the wall growth
            inside = np.all((uv > ulo) & (uv < uhi), axis=1)
            fl = float(np.percentile(C[inside, 2], 15)) if inside.sum() > 10 else self.table_z + 0.01
            cu = (ulo + uhi) / 2
            corners = np.array([[ulo[0], ulo[1]], [ulo[0], uhi[1]], [uhi[0], ulo[1]], [uhi[0], uhi[1]]]) @ ax.T + c0
            comps.append(dict(c=cu @ ax.T + c0, half_uv=(uhi - ulo) / 2, lo=corners.min(0), hi=corners.max(0),
                              floor=fl, inside=inside, n=len(cells)))
        if not comps:
            self.log(f"  compartments of {name}: none found in a {w/10:.0f}x{h/10:.0f} cm holder ({k} open areas)")
            return None
        words = (getattr(self, "instruction", "") or "").lower().replace(",", " ").split()
        pick = None
        rules = {"back": lambda m: -m["hi"][0], "front": lambda m: m["lo"][0],
                 "left": lambda m: -m["hi"][1], "right": lambda m: m["lo"][1]}
        for wd in ("back", "front", "left", "right"):
            if wd in words or wd + "most" in words:
                pick = max(comps, key=rules[wd])
                why = wd
                break
        if pick is None:                      # no side named: where the planner's marks lie (or the biggest)
            d, j = cKDTree(C).query(T, k=1)
            mine = np.zeros(len(C), bool)
            mine[j[d < 0.01]] = True
            pick = max(comps, key=lambda m: (int(np.sum(m["inside"] & mine)), m["n"]))
            why = "marks"
        for m in comps:
            self.log(f"  compartment of {name}: centre ({m['c'][0]:.3f},{m['c'][1]:.3f}) size {m['half_uv'][0]*200:.0f}x{m['half_uv'][1]*200:.0f} cm floor {m['floor']:.3f}" + ("  <- " + why if m is pick else ""))
        hw = np.maximum(pick["half_uv"] - 0.012, 0.004)
        half = np.abs(ax) @ hw
        long_ax = ax[:, int(np.argmax(pick["half_uv"]))]
        self._opening = getattr(self, "_opening", {})
        self._opening[name] = (float(np.arctan2(long_ax[1], long_ax[0])), float(pick["half_uv"].max() / max(pick["half_uv"].min(), 1e-3)),
                               float(pick["half_uv"].max()), float(pick["half_uv"].min()))
        return pick["c"], half, pick["floor"], C[~pick["inside"]]

    def find_again(self, name):
        """Where did it go? Its shape, set down on the table, slid over the whole current view to where it fits best."""
        e = self.ent[name]
        S = self.S
        if len(S) < 30 or len(e.P) < 20:
            return False
        R = e.P[:: max(1, len(e.P) // 300)].copy()
        R[:, 2] += (self.table_z + 0.002) - R[:, 2].min()
        R[:, :2] -= R[:, :2].mean(0)
        tree = cKDTree(S)

        def score(t):
            return int(np.isfinite(tree.query(R + t, k=1, distance_upper_bound=0.01)[0]).sum())
        lo, hi = self.scene.bounds
        best, bt = 0, None
        for x in np.arange(lo[0], hi[0], 0.02):
            for y in np.arange(lo[1], hi[1], 0.02):
                t = np.array([x, y, 0.0])
                sc_ = score(t)
                if sc_ > best:
                    best, bt = sc_, t
        if bt is None or best < 0.45 * len(R):
            return False
        for step in (0.01, 0.005, 0.0025):
            for _ in range(2):
                cands = [bt + np.array([i * step, j * step, 0.0]) for i in (-1, 0, 1) for j in (-1, 0, 1)]
                scs = [score(t) for t in cands]
                if max(scs) > best:
                    best, bt = max(scs), cands[int(np.argmax(scs))]
        moved = e.P - np.r_[e.P[:, :2].mean(0), 0.0] + np.r_[bt[:2], (self.table_z + 0.002) - e.P[:, 2].min()]
        d, j = tree.query(moved, k=1, distance_upper_bound=0.01)
        core = S[np.unique(j[np.isfinite(d)])]
        d2, _ = cKDTree(core).query(S, k=1, distance_upper_bound=0.008)
        lo2, hi2 = moved.min(0) - 0.02, moved.max(0) + 0.03
        newP = S[np.isfinite(d2) & np.all(S > lo2, axis=1) & np.all(S < hi2, axis=1)]
        e.P = newP if len(newP) >= 0.5 * len(e.P) else moved
        e.moved = True
        self.log(f"  {name} found again at ({bt[0]:.3f},{bt[1]:.3f}) on the table ({best}/{len(R)} points fit)")
        return True

    def placed_ok(self, name, target, mode):
        """After letting go: does the object now rest on/in the target, as the cameras see it?"""
        self.refresh(moved=(name,))
        self.relocate(name)
        P = self.ent[name].P
        if len(P) < 10:
            return True                       # not seen: no grounds to redo anything
        c = footprint_centre(P, self.ent[name].kind)
        try:
            ctr, half, surf, walls = self.target_surface(target, mode)
        except Exception:
            return True
        # is anything really there now, where the object is thought to be? (its parts standing above the surface:
        # the surface itself would match a thin object's underside)
        up = P[P[:, 2] > surf + 0.012]
        if len(up) >= 10 and len(self.S):
            sup = float(np.mean(np.isfinite(cKDTree(self.S).query(up, k=1, distance_upper_bound=0.01)[0])))
            if sup < 0.35:
                self.log(f"  check {name} {mode} {target}: nothing there where it should be ({sup:.0%} of it seen): MISSED")
                self.find_again(name)
                return False
        off = np.abs(c - ctr) - (np.asarray(half) + 0.03)
        zb = float(np.percentile(P[:, 2], 5))
        inside = bool(np.all(off <= 0))
        height = (zb > surf - 0.03) and (zb < surf + (0.06 if mode == "in" else 0.04))
        self.log(f"  check {name} {mode} {target}: centre ({c[0]:.3f},{c[1]:.3f}) vs ({ctr[0]:.3f},{ctr[1]:.3f}) +-({half[0]:.3f},{half[1]:.3f}), "
                 f"bottom {zb:.3f} vs surface {surf:.3f}: {'looks right' if inside and height else 'MISSED'}")
        return inside and height

    def free_spot(self, center, half, surf, exclude, walls=None, rot=0.0):
        """Where to put the held object's centre near center (within half) so that its footprint (turned by rot, as
        it will be put down) keeps clear of everything else."""
        H = self.held_points()
        foot = H[:, :2] - footprint_centre(H, self.ent[self.held["name"]].kind)
        if rot:
            cr, sr = np.cos(rot), np.sin(rot)
            foot = foot @ np.array([[cr, -sr], [sr, cr]]).T
        hh = float(np.ptp(H[:, 2]))
        O = self.others(exclude=exclude)
        O = O[(O[:, 2] > surf + 0.006) & (O[:, 2] < surf + 0.25)]
        if walls is not None and len(walls):
            O = np.concatenate([O, walls[(walls[:, 2] > surf + 0.004) & (walls[:, 2] < surf + hh + 0.02)]])
        O = O[np.all(np.abs(O[:, :2] - center) < half + 0.15, axis=1)][:, :2] if len(O) else O
        if not len(O):
            return center
        tree = cKDTree(O)
        fs = foot[:: max(1, len(foot) // 300)]
        best, bkey = center, None
        for dx in np.linspace(-half[0], half[0], 9):
            for dy in np.linspace(-half[1], half[1], 9):
                c = center + np.array([dx, dy])
                clear = float(np.min(tree.query(fs + c, k=1)[0]))
                key = (clear > 0.012, -np.hypot(dx, dy) if clear > 0.012 else clear)
                if bkey is None or key > bkey:
                    best, bkey = c, key
        return best

    def place(self, target, mode="on", drop=0.012, slot=None, rel=None):
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        hname = self.held["name"]
        kind_t = self.ent[target].kind.lower()
        movable_t = "drawer" not in kind_t and "cabinet" not in kind_t and "compartment" not in kind_t
        ctr, half, surf, walls = self.target_surface(target, mode)
        if rel is None and any(k in kind_t for k in ("basket", "tray", "plate", "bowl")):
            # look at the whole container from above it first (the first view may have seen only part of it, and an
            # arm passing by may have pushed it since)
            hi0 = self.held_info()
            Tt0 = self.ent[target].P                 # the held thing must hang clear above the container's rim
            z_look = max(surf + 0.18, float(Tt0[:, 2].max()) - hi0["bottom"] + 0.04)
            self.transit(ctr - hi0["off"], max(z_look, arm.pos()[2]), arm.yaw())
            self.refresh()
            self.relocate(target)
            ctr, half, surf, walls = self.target_surface(target, mode)
        elif movable_t:
            self.relocate(target)
            ctr, half, surf, walls = self.target_surface(target, mode)
        if rel is not None:                     # next to the target, on the same support
            T = self.ent[target].P
            d = {"left": np.array([0, -1.0]), "right": np.array([0, 1.0]), "front": np.array([1.0, 0]), "back": np.array([-1.0, 0])}[rel]
            ext = float(np.max((T[:, :2] - ctr) @ d))
            H = self.held_points()
            reach_back = float(np.max((footprint_centre(H, self.ent[hname].kind) - H[:, :2]) @ d))   # held part toward the target
            ctr = ctr + d * (ext + max(reach_back, 0.01) + 0.018)
            surf = self.support_z(T)
            half = np.array([0.02, 0.02])
            walls = None
        kt = self.ent[target].kind.lower()
        half_orig = np.array(half, float)
        single = rel is None and mode == "on" and any(k in kt for k in ("burner", "stove", "plate"))
        far_out = False
        if rel is None and any(k in kt for k in ("burner", "stove")) and self.reach(ctr, surf + 0.15) > 0.72:
            # the target is at the edge of what the arm can reach: use its near side
            r = ctr - self.base_xy
            r = r / (np.linalg.norm(r) + 1e-9)
            room = float(np.abs(r) @ half_orig) * (0.6 if single else 0.8)
            sh = min(room, self.reach(ctr, surf + 0.15) - 0.72)
            if sh > 0.005:
                ctr = ctr - r * sh
                far_out = True
                self.log(f"  {target} is far out: aiming {sh * 100:.1f} cm nearer the arm")
        if single:
            half = np.minimum(half, 0.015)
        if slot is not None and slot[1] > 1:
            ax = int(np.argmax(half_orig))
            off = np.zeros(2)
            sp = min(2 * half_orig[ax] / slot[1], 0.08)
            slot_turn = None
            if single:                            # two things on one burner or plate: side by side, not on top of each other,
                Hh = self.held_points()[:, :2]    # each turned so that its narrow side lies along the same line
                (_, _), (rw, rh), ra = cv2.minAreaRect(Hh.astype(np.float32))
                th = np.radians(ra)
                narrow_dir = th if rw <= rh else th + np.pi / 2       # direction across the held thing's narrow side
                wn = float(min(rw, rh))
                if not hasattr(self, "_slot_axis"):
                    self._slot_axis = {}
                if far_out:                       # far out: side by side across the reach, both on the near side
                    r = ctr - self.base_xy
                    self._slot_axis.setdefault(target, int(np.argmin(np.abs(r))))
                ax = self._slot_axis.setdefault(target, int(np.argmin(np.ptp(Hh, axis=0))))
                slot_turn = ((ax * np.pi / 2 - narrow_dir) + np.pi / 2) % np.pi - np.pi / 2
                self._slot_w = max(getattr(self, "_slot_w", 0.0), wn)
                sp = self._slot_w + 0.008
            off[ax] = (slot[0] - (slot[1] - 1) / 2) * sp
            ctr = ctr + off
            half = np.minimum(half, half_orig / slot[1])
        else:
            slot_turn = None
        hi = self.held_info()
        yaw = arm.yaw()
        rots = [0.0, np.pi / 2, -np.pi / 2]
        align = None
        if mode == "in" and rel is None and any(k in kind_t for k in ("compartment", "caddy", "drawer", "rack", "slot")):
            # a long narrow opening (a caddy slot, a drawer): turn the held object's long side along it
            T = self.ent[target].P
            topz = np.percentile(T[:, 2], 90)
            rim = T[T[:, 2] > topz - 0.02][:, :2]
            H = self.held_points()[:, :2]
            def axis(Q):
                Q = Q - Q.mean(0)
                w, v = np.linalg.eigh(Q.T @ Q)
                return float(np.arctan2(v[1, 1], v[0, 1])), float(np.sqrt(w[1] / max(w[0], 1e-9)))
            if len(rim) > 10 and len(H) > 10:
                at, rt = axis(rim)
                if target in getattr(self, "_opening", {}):     # a compartment found from above: its own long side
                    at, rt = self._opening[target][:2]
                ah, rh = axis(H)
                if rt > 1.5 and rh > 1.4:
                    d = (at - ah + np.pi / 2) % np.pi - np.pi / 2
                    rots = [d, d + np.pi, d - np.pi]
                    align = d
        if align is not None and target in getattr(self, "_opening", {}):
            # a snug compartment: the held thing (turned to fit) may move only as far as it still fits
            at, _, hl, hs = self._opening[target]
            H = self.held_points()
            fp = H[:, :2] - footprint_centre(H, self.ent[hname].kind)
            ca, sa = np.cos(align), np.sin(align)
            fp = fp @ np.array([[ca, -sa], [sa, ca]]).T
            u = np.array([np.cos(at), np.sin(at)])
            v = np.array([-u[1], u[0]])
            el, es = float(np.ptp(fp @ u)) / 2, float(np.ptp(fp @ v)) / 2
            al, as_ = max(hl - el - 0.004, 0.002), max(hs - es - 0.004, 0.002)
            half = np.abs(np.c_[u, v]) @ np.array([al, as_])
            self.log(f"  snug fit in {target}: opening {hl*200:.0f}x{hs*200:.0f} cm, held {el*200:.0f}x{es*200:.0f} cm -> room {al*100:.1f},{as_*100:.1f} cm")
        if slot_turn is not None and align is None and abs(slot_turn) > np.radians(8):
            rots = [slot_turn, slot_turn + np.pi, slot_turn - np.pi]
            align = slot_turn
            self.log(f"  turning {hname} by {np.degrees(slot_turn):.0f} deg so it stands narrow side by side")
        xy = self.free_spot(ctr, half, surf, exclude=(target,), walls=walls, rot=align or 0.0)
        best = None
        for rot in rots:
            cr, sr = np.cos(rot), np.sin(rot)
            off = np.array([[cr, -sr], [sr, cr]]) @ hi["off"]
            q = abs(arm.q7_pred(yaw + rot, xy - off))
            key = (q > arm.Q7_LIM, abs(rot) > 0 if align is None else 0, q)
            if best is None or key < best[0]:
                best = (key, rot, off)
        _, rot, off = best
        if align is not None:
            self.log(f"  turning {hname} by {np.degrees(rot):.0f} deg to line it up with {target}")
        yaw = yaw + rot
        goal_xy = xy - off
        z_release = surf + drop - hi["bottom"]
        # nothing under the held object's outline may be higher than planned
        H = self.held_points()
        gp = arm.pos()
        cr, sr = np.cos(rot), np.sin(rot)
        F = (H[:, :2] - gp[:2]) @ np.array([[cr, -sr], [sr, cr]]).T + goal_xy
        if mode == "in":                   # into a container: its walls may come close to the outline, its floor may not
            F = goal_xy + 0.7 * (F - goal_xy)
        T = self.others(exclude=() if mode == "on" else ())
        T = T[T[:, 2] < gp[2] + hi["bottom"] - 0.04]       # only what is well below the held object (it may hang tilted)
        if len(T):
            dd, _ = cKDTree(F).query(T[:, :2], k=1)
            under = T[dd < 0.007]
            if len(under):
                zu = float(np.percentile(under[:, 2], 98))
                if zu + 0.006 - hi["bottom"] > z_release + 0.01:
                    top_u = under[np.argmax(under[:, 2])]
                    self.log(f"  under the held outline: {len(under)} pts up to z {zu:.3f}, highest at ({top_u[0]:.3f},{top_u[1]:.3f},{top_u[2]:.3f})")
                z_release = max(z_release, zu + 0.006 - hi["bottom"])
        self.log(f"  place {hname} {mode} {target}: spot ({xy[0]:.3f},{xy[1]:.3f}) surf {surf:.3f} hand ({goal_xy[0]:.3f},{goal_xy[1]:.3f},{z_release:.3f}) off ({off[0]:.3f},{off[1]:.3f}) bottom {hi['bottom']:.3f}")
        Tt = self.ent[target].P if target in self.ent else None
        z_hover = z_release + 0.05
        if Tt is not None and rel is None:
            near_t = Tt[np.linalg.norm(Tt[:, :2] - xy, axis=1) < 0.15]
            if len(near_t):                       # the held object must hang clear above the target's rim when looked at
                z_hover = max(z_hover, float(near_t[:, 2].max()) - hi["bottom"] + 0.025)
        self.transit(goal_xy, z_hover, yaw, exclude=(target,), clearance=0.025 if mode == "in" else 0.035)
        if self.rehang(surf):                  # it hangs differently than modelled: aim again with the new model
            hi = self.held_info()
            goal_xy = xy - hi["off"]
            z_release = max(z_release, surf + drop - hi["bottom"])
            z_hover = max(z_hover, z_release + 0.03)
            arm.goto([goal_xy[0], goal_xy[1], z_hover], yaw=yaw, tol=0.008, max_n=30, vmax=0.5)
        cur = arm.pos()
        if np.linalg.norm(cur[:2] - goal_xy) > 0.006:     # line up over the spot first: then the way down is quick
            arm.goto([goal_xy[0], goal_xy[1], max(cur[2], z_hover)], yaw=yaw, tol=0.005, max_n=12, vmax=0.5)
        # look at the held object itself before letting go: it may hang off where the grasp predicted
        d = self.held_offset(surf)
        if d is not None:
            goal_xy = goal_xy - d[:2]
            z_release = z_release - d[2]
            self.log(f"  held {hname} sits ({d[0]*100:.1f},{d[1]*100:.1f},{d[2]*100:.1f}) cm off its model: correcting")
            arm.goto([goal_xy[0], goal_xy[1], z_release + 0.03], yaw=yaw, tol=0.006, max_n=30, vmax=0.5)
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.004, max_n=45, vmax=0.5, settle=2, xy_first=True)
        arm.set_grip(False, 7)
        e = self.ent[hname]
        e.P = self.held_points() - np.array([0, 0, max(0.0, z_release + hi["bottom"] - surf)])
        self.held = None
        arm.tilt = 0.0
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.07], yaw=yaw, tol=0.012, max_n=25)
        self.refresh(moved=(hname,))
        return hname
'''

# ---- vfixtures.py -----------------------------------------------------------------------------------------------------
_V1["vfixtures"] = r'''"""K9D-V skills for fixtures, from perceived points only: drawers (open, close, put into), stove knob, burner.
The way a drawer opens is read from the handle: it sticks out of the cabinet face along the opening direction."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as Rot

from skills import SkillError, rdown
import vscene


def group_of(S, seed, eps=0.012, box=0.6):
    """Scene points connected to the seed points (the fixture the seed belongs to)."""
    lo, hi = seed.min(0) - box, seed.max(0) + box
    W = S[np.all(S > lo, axis=1) & np.all(S < hi, axis=1)]
    if not len(W):
        return seed
    pairs = cKDTree(W).query_pairs(eps, output_type="ndarray")
    comp = vscene._components(len(W), pairs)
    d, j = cKDTree(W).query(seed, k=1, distance_upper_bound=eps)
    ids = np.unique(comp[j[np.isfinite(d)]])
    return W[np.isin(comp, ids)] if len(ids) else seed


class FixtureSkills:
    # ---------------------------------------------------------------- drawers
    def drawer_geom(self, name):
        e = self.ent[name]
        c, n, face, vertical, bar = self._drawer_geom(name)
        if getattr(e, "face", None) is not None:          # face and direction as first seen (before any pulling)
            n, face = e.normal, e.face
            proj = e.P[:, :2] @ n
            bar = e.P[proj > proj.max() - 0.012]
            c = bar.mean(0)
        return c, n, face, vertical, bar

    def _drawer_geom(self, name):
        """(handle centre, outward unit normal (xy), cabinet face position along n, handle bar is vertical, bar points).
        The cabinet's lid (its highest big flat layer) gives the cabinet's axes and front face; the handle sticks out
        of the face along the opening direction (by more than 12 cm when the drawer is open)."""
        D = self.ent[name].P
        G = group_of(self.S, D)
        z = G[:, 2]
        bins = np.arange(z.min(), z.max() + 0.012, 0.006)
        h, e = np.histogram(z, bins=bins)
        big = np.where(h > 0.3 * h.max())[0]
        topz = (e[big[-1]] + e[big[-1] + 1]) / 2 if len(big) else z.max()
        lid = G[np.abs(z - topz) < 0.008]
        if len(lid) < 30:
            lid = G
        import cv2
        (_, _), (_, _), ang = cv2.minAreaRect((lid[:, :2] * 1000).astype(np.float32))   # the lid's rectangle
        th = np.radians(ang)
        ev = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        best = None
        for col in (0, 1):
            for sg in (1.0, -1.0):
                a = ev[:, col] * sg
                out = np.max(D[:, :2] @ a) - np.percentile(lid[:, :2] @ a, 99)
                if best is None or out > best[0]:
                    best = (out, a)
        n = best[1] / np.linalg.norm(best[1])
        projD = D[:, :2] @ n
        bar0 = D[projD > projD.max() - 0.012]
        if len(bar0) > 10:
            Q = bar0[:, :2] - bar0[:, :2].mean(0)
            w, v = np.linalg.eigh(Q.T @ Q)
            if w[1] > 6.0 * max(w[0], 1e-9) and np.ptp(bar0[:, 2]) < np.sqrt(w[1]) * 2:
                nb = np.array([-v[1, 1], v[0, 1]])
                nb = nb if nb @ n > 0 else -nb
                if nb @ n > np.cos(np.radians(35)):
                    n = nb
        face = float(np.percentile(lid[:, :2] @ n, 99))
        proj = D[:, :2] @ n
        bar = D[proj > proj.max() - 0.012]
        if len(bar) > 6:                       # several handles in the outer layer: the one nearest the entity's middle
            pairs = cKDTree(bar).query_pairs(0.012, output_type="ndarray")
            comp = vscene._components(len(bar), pairs)
            ids, cnt = np.unique(comp, return_counts=True)
            ids = ids[cnt >= max(4, 0.15 * cnt.max())]
            if len(ids) > 1:
                zc = D[:, 2].mean()
                k = min(ids, key=lambda i: abs(bar[comp == i, 2].mean() - zc))
                bar = bar[comp == k]
        t = np.array([-n[1], n[0]])
        vertical = np.ptp(bar[:, 2]) > np.ptp(bar[:, :2] @ t)
        return bar.mean(0), n, face, vertical, bar

    def _side_R(self, dopen, vertical=False):
        dopen = np.array([dopen[0], dopen[1], 0.0])
        zx = -dopen
        xx = np.array([0.0, 0.0, 1.0]) if not vertical else np.array([-dopen[1], dopen[0], 0.0])
        R = np.stack([xx, np.cross(zx, xx), zx], axis=1)
        return self._twin(R, 1)[0] if not vertical else R

    def _twin(self, R, axis_keep):
        arm = self.arm
        T = R @ np.diag([-1.0, -1.0, 1.0])

        def parent_yaw(Q):
            v = Q[:, axis_keep]
            return np.arctan2(v[1], v[0]) if axis_keep == 0 else np.arctan2(v[0], -v[1])
        cy = arm.yaw()

        def dist(a):
            return abs((a - cy + np.pi) % (2 * np.pi) - np.pi)
        yR, yT = parent_yaw(R), parent_yaw(T)
        return (R, yR) if dist(yR) <= dist(yT) else (T, yT)

    def _side_approach(self, c, dopen, R, back=0.07):
        arm = self.arm
        d3 = np.array([dopen[0], dopen[1], 0.0])
        start = c + d3 * back
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start[:2], 0.06, exclude=())
        zs = max(c[2] + 0.06, min(top + 0.05, c[2] + 0.12))
        v = R[:, 1]
        yaw0 = np.arctan2(v[0], -v[1])
        if cur[2] < zs - 0.01 and not self._line_clear(cur[:2], cur[2] + 0.02, start[:2], zs, 0.03, 0.06, ()):
            arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
        if abs((yaw0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > 1.0:
            arm.goto([start[0], start[1], zs], R=rdown(yaw0), tol=0.05, max_n=25, rtol=0.35)
        arm.goto([start[0], start[1], zs], R=R, tol=0.03, max_n=50, rtol=0.28)
        arm.goto(start, R=R, tol=0.012, max_n=25, rtol=0.08)

    def _side_leave(self, dopen, R):
        arm = self.arm
        d3 = np.array([dopen[0], dopen[1], 0.0])
        cur = arm.pos()
        arm.goto(cur + d3 * 0.03 + np.array([0, 0, 0.03]), R=R, tol=0.015, max_n=8)
        cur = arm.pos()
        yaw = np.arctan2(-dopen[1], -dopen[0]) + np.pi / 2
        arm.goto(cur + np.array([-0.05, 0.0, 0.05]), R=rdown(arm.best_yaw(yaw)), tol=0.04, rtol=0.4, max_n=12)

    def open(self, name):
        if self.held:
            raise SkillError("hands are full")
        e = self.ent[name]
        if "microwave" in e.kind:
            raise SkillError("microwave doors are not supported")
        if getattr(e, "opened", 0) > 0.12:
            return
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(name)
        e.face, e.normal = face, n                 # the cabinet face does not move: keep it from this first look
        already = float(c[:2] @ n - face)          # how far the handle stands out of the cabinet face
        self.log(f"  drawer {name}: handle ({c[0]:.3f},{c[1]:.3f},{c[2]:.3f}) n=({n[0]:.2f},{n[1]:.2f}) out {already:.3f} bar n={len(bar)} ext {np.ptp(bar, axis=0).round(3)}")
        if already > 0.12:
            e.opened = already
            return
        d3 = np.array([n[0], n[1], 0.0])
        bar0, c0 = bar.copy(), c.copy()
        moved = 0.0
        # come at the handle from straight in front, or slanted if something stands in the way of the hand
        S = self.others(exclude=(name,))
        cab = group_of(self.S, self.ent[name].P, box=0.4)
        if len(S) and len(cab):
            S = S[~np.isfinite(cKDTree(cab).query(S, k=1, distance_upper_bound=0.01)[0])]
        best = None
        for th in (0.0, 0.5, -0.5, 0.8, -0.8):
            nt = np.array([np.cos(th) * n[0] - np.sin(th) * n[1], np.sin(th) * n[0] + np.cos(th) * n[1]])
            k = 0
            if len(S):
                q = S[:, :2] - c[:2]
                along = q @ nt
                across = np.abs(q @ np.array([-nt[1], nt[0]]))
                # only things standing up to near the handle's height block the hand (a plate on the table does not)
                k = int(np.sum((along > 0.01) & (along < 0.32) & (across < 0.06) & (S[:, 2] > c[2] - 0.07) & (S[:, 2] < c[2] + 0.12)
                               & (S[:, 2] > self.table_z + 0.03)))    # a plate lying flat in front is under the hand
                k = k if k >= 15 else 0
            if best is None or (k, abs(th)) < best[0]:
                best = ((k, abs(th)), th, nt)
        (_, _), th_app, n_app = best
        if th_app:
            self.log(f"    open: something stands in front of {name}: coming in at {np.degrees(th_app):.0f} deg")
        R = self._side_R(n_app, vertical)
        for attempt in range(3):
            if attempt == 1 and moved < 0.02 and th_app:
                # coming in slanted did not catch the handle: straight in this time
                self.log(f"    open: the slanted way did not move {name}; straight in now")
                th_app, n_app = 0.0, n.copy()
                R = self._side_R(n_app, vertical)
            c = c0 + d3 * moved
            arm.set_grip(False, 3)
            self.log(f"    open: approach from t={arm.t}")
            self._side_approach(c, n_app, R, back=0.055)
            self.log(f"    open: at handle t={arm.t}")
            arm.goto(c + np.array([n_app[0], n_app[1], 0.0]) * 0.004, R=R, tol=0.007, max_n=30, vmax=0.7, settle=1)
            arm.set_grip(True, 8)
            cur = arm.pos()
            arm.goto(cur + d3 * max(0.03, 0.175 - moved), R=R, tol=0.012, max_n=40, vmax=0.8)
            arm.set_grip(False, 5)
            self.log(f"    open: pulled t={arm.t}")
            self._side_leave(n, R)
            self.refresh()
            moved = self.handle_shift(bar0, n)          # where the handle really is now (cameras)
            self.log(f"  open {name}: handle now {moved:.3f} out (attempt {attempt + 1})")
            if moved > 0.13:
                break
        e.P = e.P + d3 * moved
        e.opened = moved
        e.normal = n
        if moved < 0.10:
            raise SkillError(f"could not open {name} (moved {moved:.3f})")

    def handle_shift(self, bar0, n):
        """How far a drawer handle has slid out along n since bar0 was seen (best fit of its points in the new view)."""
        d3 = np.array([n[0], n[1], 0.0])
        S = self.S
        lo, hi = bar0.min(0) - 0.03, bar0.max(0) + 0.03 + np.abs(d3) * 0.25
        W = S[np.all(S > np.minimum(lo, lo + d3 * 0.25), axis=1) & np.all(S < np.maximum(hi, hi + d3 * 0.25), axis=1)]
        if len(W) < 5:
            return 0.0
        tree = cKDTree(W)
        best = (0, 0.0)
        for sft in np.arange(0.0, 0.23, 0.005):
            d, _ = tree.query(bar0 + d3 * sft, k=1, distance_upper_bound=0.006)
            k = int(np.isfinite(d).sum())
            if k > best[0]:
                best = (k, float(sft))
        return best[1]

    def _pitched_R(self, dopen, theta):
        din = -np.array([dopen[0], dopen[1], 0.0])
        din /= np.linalg.norm(din) + 1e-9
        zc = np.array([din[0] * np.sin(theta), din[1] * np.sin(theta), -np.cos(theta)])
        xc = np.array([-din[1], din[0], 0.0])
        R = np.stack([xc, np.cross(zc, xc), zc], axis=1)
        if np.linalg.det(R) < 0:
            xc = -xc
            R = np.stack([xc, np.cross(zc, xc), zc], axis=1)
        return R

    def close(self, name):
        if self.held:
            raise SkillError("hands are full")
        e = self.ent[name]
        if "microwave" in e.kind:
            return self.close_door(name)
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(name)
        out = float(c[:2] @ n - face) - 0.03         # the handle itself stands ~3 cm out of a closed drawer
        if getattr(e, "opened", None) is not None:
            out = max(out, e.opened)
        self.log(f"  close {name}: handle stands out {out:.3f}")
        if out < 0.025:
            return
        d3 = np.array([n[0], n[1], 0.0])
        # closed fingers in front of the handle, tilted 30 deg so the hand leans away from the drawers above it,
        # then push the drawer home along the face normal
        yaw = arm.best_yaw(float(np.arctan2(n[1], n[0])) + np.pi / 2)
        R = self._pitched_R(n, np.radians(30))
        T = R @ np.diag([-1.0, -1.0, 1.0])
        if abs((np.arctan2(T[1, 0], T[0, 0]) - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) < abs((np.arctan2(R[1, 0], R[0, 0]) - arm.yaw() + np.pi) % (2 * np.pi) - np.pi):
            R = T
        arm.set_grip(True, 4)
        zp = c[2] + 0.004
        start = c + d3 * 0.05
        self.transit(start[:2], zp + 0.06, yaw, exclude=(name,))
        arm.goto([start[0], start[1], zp + 0.06], R=R, tol=0.01, max_n=40, rtol=0.08)
        arm.goto([start[0], start[1], zp], R=R, tol=0.006, max_n=40, vmax=0.6, rtol=0.08)
        p0 = arm.pos()
        tgt = c - d3 * (out + 0.01)
        tgt[2] = zp
        for _ in range(3):
            arm.goto(tgt, R=R, tol=0.006, max_n=50, vmax=0.5, rtol=0.1)
            arm.hold(2)
            if float((p0 - arm.pos())[:2] @ n) > out + 0.01:
                break
        pushed = float((p0 - arm.pos())[:2] @ n) - 0.05 + 0.012
        self.log(f"  close {name}: start {np.round(p0, 3)} target {np.round(tgt, 3)} reached {np.round(arm.pos(), 3)} pushed {pushed:.3f}")
        cur = arm.pos()
        arm.goto(cur + d3 * 0.04 + np.array([0, 0, 0.05]), R=R, tol=0.012, max_n=20)
        cur = arm.pos()
        arm.goto(cur, yaw=yaw, tol=0.03, rtol=0.1, max_n=20)
        arm.set_grip(False, 3)
        e.P = e.P - d3 * min(pushed, out)
        e.opened = max(0.0, out - pushed)
        self.refresh()

    def drawer_inside(self, name):
        """Centre, half extents and floor height of the open part of a drawer (in front of the cabinet face)."""
        c, n, face, vertical, bar = self.drawer_geom(name)
        t = np.array([-n[1], n[0]])
        S = self.S
        rel = S[:, :2] - c[:2]
        along = S[:, :2] @ n
        lat = rel @ t
        box = (along > face + 0.005) & (along < c[:2] @ n - 0.02) & (np.abs(lat) < 0.14) & (S[:, 2] < c[2] + 0.08) & (S[:, 2] > c[2] - 0.15)
        Q = S[box]
        if len(Q) > 20:
            floor = float(np.percentile(Q[:, 2], 10))
            lw = np.percentile(Q[:, :2] @ t, [5, 95])
        else:
            floor, lw = c[2] - 0.05, np.array([c[:2] @ t - 0.08, c[:2] @ t + 0.08])
        inner = float(c[:2] @ n) - 0.045                 # inside of the drawer front (behind the handle)
        mid_along = (face + inner) / 2
        ctr = n * mid_along + t * float(c[:2] @ t)        # drawers are centred on their handle
        half_along = 0.008
        half_lat = 0.02
        half = np.abs(n) * half_along + np.abs(t) * half_lat
        self.log(f"  drawer inside: face {face:.3f} handle {float(c[:2] @ n):.3f} centre ({ctr[0]:.3f},{ctr[1]:.3f}) floor {floor:.3f} n=({n[0]:.2f},{n[1]:.2f})")
        return ctr, half, floor, Q

    def sweep_blocked(self, dname, oname):
        """Does object oname lie under where drawer dname will slide out?"""
        if dname not in self.ent or oname not in self.ent or "drawer" not in self.ent[dname].kind:
            return False
        c, n, face, vertical, bar = self.drawer_geom(dname)
        if float(c[:2] @ n - face) > 0.12:                 # already open: it will not move
            return False
        P = self.ent[oname].P
        t = np.array([-n[1], n[0]])
        along = P[:, :2] @ n
        lat = (P[:, :2] - c[:2]) @ t
        # how wide the drawer is: the cabinet's front at the handle's height, as far out to either side as it is seen
        band = 0.16
        cab = group_of(self.S, self.ent[dname].P, box=0.4)
        if len(cab):
            q = cab[np.abs(cab[:, 2] - c[2]) < 0.04]
            q = q[np.abs(q[:, :2] @ n - face) < 0.05]
            if len(q) > 30:
                lq = (q[:, :2] - c[:2]) @ t
                band = min(0.16, max(abs(float(np.percentile(lq, 2))), abs(float(np.percentile(lq, 98)))) + 0.025)
        under = (along > face - 0.01) & (along < face + 0.23) & (np.abs(lat) < band) & (P[:, 2] < c[2] - 0.02)
        return bool(under.mean() > 0.05)

    def set_aside(self, oname, dname):
        """Slide an object sideways along the table, out from under a drawer's path (closed fingers push it)."""
        arm = self.arm
        c, n, face, vertical, bar = self.drawer_geom(dname)
        t = np.array([-n[1], n[0]])
        e = self.ent[oname]
        P = e.P
        ctr = P[:, :2].mean(0)
        r = float(np.percentile(np.linalg.norm(P[:, :2] - ctr, axis=1), 95))
        lat0 = float((ctr - c[:2]) @ t)
        best = None
        for side in (1.0, -1.0):
            d = t * side
            dist = 0.16 + r + 0.02 - side * lat0
            end = ctr + d * dist
            reach = np.linalg.norm(end - self.base_xy)
            O = self.others(exclude=(oname, dname))
            O = O[O[:, 2] > self.table_z + 0.006]
            seg = np.linspace(0.0, 1.0, 12)[:, None] * (end - ctr) + ctr
            blocked = len(O) and np.min(np.linalg.norm(O[:, None, :2] - seg[None], axis=2)) < r + 0.01
            key = (bool(blocked), reach > 0.8, dist)
            if best is None or key < best[0]:
                best = (key, d, dist)
        _, d, dist = best
        self.log(f"  {oname} lies under {dname}'s path: sliding it {dist:.2f} m aside")
        yaw = arm.best_yaw(float(np.arctan2(d[1], d[0])) + np.pi / 2)
        z = self.table_z + 0.022
        start = ctr - d * (r + 0.03)
        arm.set_grip(True, 3)
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start, 0.05, exclude=(oname,))
        zs = max(top + 0.05, z + 0.04)
        zs2 = max(zs, min(cur[2], zs + 0.1))
        z_over = max(z + 0.02, float(P[:, 2].max()) + 0.03)     # just above the object's top, beside it
        if self._line_clear(cur[:2], cur[2], start, z_over, 0.03, 0.05, (oname,)):
            arm.goto([start[0], start[1], z_over], yaw=yaw, tol=0.015, max_n=50, rtol=0.2)     # straight there
        else:
            arm.goto([start[0], start[1], zs2], yaw=yaw, tol=0.03, max_n=40, rtol=0.2)
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.008, max_n=30, vmax=0.8)
        self.log(f"    slide: at start t={arm.t}")
        p0 = arm.pos()
        endp = start + d * (dist + 0.005)
        arm.goto([endp[0], endp[1], z], yaw=yaw, tol=0.008, max_n=50, vmax=0.7)
        moved = float((arm.pos() - p0)[:2] @ d)
        cur = arm.pos()
        arm.goto([cur[0] - d[0] * 0.02, cur[1] - d[1] * 0.02, cur[2] + 0.05], yaw=yaw, tol=0.02, max_n=12)
        arm.set_grip(False, 3)
        e.P = e.P + np.array([d[0], d[1], 0.0]) * max(0.0, moved)
        e.moved = True
        self.refresh(moved=(oname,))
        self.log(f"    slide: done t={arm.t}")

    # ---------------------------------------------------------------- stove knob
    TURN_ON_DYAW = 1.0           # the knob turns on counter-clockwise seen from above (hand yaw +, radians)

    def turn(self, name, on=True):
        if self.held:
            raise SkillError("hands are full")
        arm = self.arm
        K = self.ent[name].P
        top = K[K[:, 2] > K[:, 2].max() - 0.02]
        c = top[:, :2].mean(0)
        best = None
        for ang in np.linspace(0, np.pi, 18, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            w = np.ptp((top[:, :2] - c) @ u)
            if best is None or w < best[0]:
                best = (w, ang)
        zg = K[:, 2].max() - 0.01
        yaw0 = arm.best_yaw(best[1])
        arm.set_grip(False, 3)
        self.transit(c, zg + 0.06, yaw0, exclude=(name,))
        arm.goto([c[0], c[1], zg], yaw=yaw0, tol=0.004, max_n=40, vmax=0.5, settle=2)
        arm.set_grip(True, 8)
        dy = self.TURN_ON_DYAW if on else -self.TURN_ON_DYAW
        yaw1 = arm.yaw() + dy
        arm.goto([c[0], c[1], zg], yaw=yaw1, tol=0.006, max_n=30, rtol=0.03)
        arm.set_grip(False, 6)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=arm.yaw(), tol=0.015, max_n=20)

    def turn_on(self, name):
        return self.turn(name, True)

    def turn_off(self, name):
        return self.turn(name, False)

    def close_door(self, name):
        raise SkillError("microwave doors are not supported yet")
'''

# ---- vrack.py ---------------------------------------------------------------------------------------------------------
_V1["vrack"] = r'''"""K9D-V rack skills, from the cameras only: a wine rack holds bottles lying on a tilted top shelf, against a small lip
along the shelf's lower edge. A bottle is taken by its neck from the side (hand level, pointing up the slope), lifted,
tipped over by the shelf's slope and laid on the shelf, bottom first near the lip. A flat box is held from above,
tipped by the slope and set down flat on the shelf."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as Rot

from skills import SkillError, rdown


def _tilt_planes(Q, rng, iters=700, tol=0.005, tilt=(15.0, 55.0)):
    """Best plane through Q (RANSAC) whose normal leans tilt[0]..tilt[1] degrees from vertical: (normal up, centre, inliers)."""
    best = (0, None)
    if len(Q) < 30:
        return None
    for _ in range(iters):
        i = rng.choice(len(Q), 3, replace=False)
        nv = np.cross(Q[i[1]] - Q[i[0]], Q[i[2]] - Q[i[0]])
        L = np.linalg.norm(nv)
        if L < 1e-7:
            continue
        nv /= L
        if nv[2] < 0:
            nv = -nv
        ang = np.degrees(np.arccos(np.clip(nv[2], -1, 1)))
        if not tilt[0] < ang < tilt[1]:
            continue
        inl = np.abs((Q - Q[i[0]]) @ nv) < tol
        k = int(inl.sum())
        if k > best[0]:
            best = (k, inl)
    if best[1] is None:
        return None
    X = Q[best[1]]
    c = X.mean(0)
    _, _, vt = np.linalg.svd(X - c)
    nv = vt[2] if vt[2][2] > 0 else -vt[2]
    inl = np.abs((Q - c) @ nv) < tol + 0.002
    return nv, c, inl


class RackSkills:
    def rack_shelf(self, rack):
        """The rack's top shelf: a board tilted 15..55 degrees (its boards are parallel; the top one holds the bottle).
        Returns the board's upward normal n, its in-plane up-slope direction u, its level edge direction e, the middle
        of its lower edge, its half length along e, or None."""
        from vfixtures import group_of
        T = self.ent[rack].P
        S = np.vstack([self.scene.P, self.S])
        lo, hi = T.min(0) - 0.35, T.max(0) + 0.35
        W = S[np.all(S > lo, axis=1) & np.all(S < hi, axis=1) & (S[:, 2] > self.table_z + 0.012)]
        oth = [e.P for k, e in self.ent.items() if k != rack and len(e.P)]
        if oth and len(W):
            d, _ = cKDTree(np.vstack(oth)).query(W, k=1, distance_upper_bound=0.012)
            W = W[~np.isfinite(d)]
        if len(W) < 60:
            return None
        G = group_of(W, T, eps=0.02, box=0.35)
        rng = np.random.default_rng(7)
        planes, Q = [], G.copy()
        for _ in range(4):
            r = _tilt_planes(Q, rng)
            if r is None:
                break
            nv, c, inl = r
            if inl.sum() < 40:
                break
            if not planes or np.degrees(np.arccos(np.clip(nv @ planes[0][0], -1, 1))) < 12:
                planes.append((nv, c, Q[inl]))
            far = np.abs((Q - c) @ nv) > 0.012
            Q = Q[far]
        if not planes:
            return None
        n0 = planes[0][0]
        # the top board: highest along the shared normal, among boards wide enough to hold a bottle
        good = [p for p in planes if np.ptp(p[2] @ np.cross(n0, [0, 0, 1.0]) / max(np.linalg.norm(np.cross(n0, [0, 0, 1.0])), 1e-6)) > 0.08]
        nv, c, X = max(good or planes, key=lambda p: p[1] @ n0)
        import vscene
        lab = vscene._components(len(X), cKDTree(X).query_pairs(0.025, output_type="ndarray"))
        big = np.bincount(lab).argmax()
        if np.sum(lab == big) >= 0.5 * len(X):
            X = X[lab == big]                          # the board itself, not stray points on its plane
        h = -nv[:2] / (np.linalg.norm(nv[:2]) + 1e-9)
        h3 = np.array([h[0], h[1], 0.0])
        u = h3 - (h3 @ nv) * nv
        u /= np.linalg.norm(u)
        e = np.cross(nv, u)
        a = (X - c) @ u
        ee = (X - c) @ e
        a_lo, a_hi = np.percentile(a, 2), np.percentile(a, 98)
        e_lo, e_hi = np.percentile(ee, 2), np.percentile(ee, 98)
        edge = c + a_lo * u + 0.5 * (e_lo + e_hi) * e
        tilt = float(np.degrees(np.arccos(np.clip(nv[2], -1, 1))))
        self.log(f"  rack {rack}: top shelf tilt {tilt:.0f} deg, lower edge ({edge[0]:.3f},{edge[1]:.3f},{edge[2]:.3f}) "
                 f"up-slope ({u[0]:.2f},{u[1]:.2f},{u[2]:.2f}) length {e_hi - e_lo:.2f} depth {a_hi - a_lo:.2f} m, {len(X)} points")
        return dict(n=nv, u=u, e=e, edge=edge, half=0.5 * (e_hi - e_lo), depth=a_hi - a_lo, tilt=tilt)

    def _rack_side(self, sh, along):
        """Offset along the shelf's edge for the bottle: off the middle (racks have a post there), toward the arm."""
        c = sh["edge"][:2]
        e = sh["e"][:2]
        d1 = np.linalg.norm(c + along * e - self.base_xy)
        d2 = np.linalg.norm(c - along * e - self.base_xy)
        return along if d1 < d2 else -along

    def rack_place(self, name, rack):
        sh = self.rack_shelf(rack)
        if sh is None:
            self.log(f"  rack {rack}: no tilted shelf seen; plain pick and place")
            self.pick(name)
            return self.place(rack, mode="on")
        P = self.ent[name].P
        top = float(P[:, 2].max())
        h = top - self.table_z
        w = float(np.max(np.ptp(P[:, :2], axis=0)))
        if h > 0.10 and h > 2.0 * w:
            return self._rack_bottle(name, sh)
        self.pick(name)
        return self._rack_flat(name, sh)

    # ---------------------------------------------------------------- a bottle, laid down
    def _rack_bottle(self, name, sh):
        from vskills import circle_fit
        arm = self.arm
        P = self.ent[name].P
        top = float(P[:, 2].max())
        bot = float(self.table_z)
        body = P[(P[:, 2] > bot + 0.015) & (P[:, 2] < bot + 0.065)]
        neck = P[(P[:, 2] > top - 0.05) & (P[:, 2] < top - 0.012)]
        rb = 0.021
        if len(body) >= 12:
            cb, rb = circle_fit(body[:, :2])
            if not 0.012 < rb < 0.05 or (len(neck) >= 5 and np.linalg.norm(cb - np.median(neck[:, :2], axis=0)) > 0.02):
                cb = np.median(neck[:, :2], axis=0) if len(neck) >= 5 else P[:, :2].mean(0)
                rb = float(np.clip(np.median(np.linalg.norm(body[:, :2] - cb, axis=1)) + 0.004, 0.015, 0.04))
        else:
            cb = np.median(neck[:, :2], axis=0) if len(neck) >= 5 else P[:, :2].mean(0)
        rb = float(np.clip(rb, 0.015, 0.04))
        zg = top - 0.032                               # the neck, a little below the top
        gz = zg - bot                                  # grip height above the bottle's bottom
        u, nv, e = sh["u"], sh["n"], sh["e"]
        hz = np.array([u[0], u[1], 0.0])
        hz /= np.linalg.norm(hz)
        ydn = np.array([0.0, 0.0, -1.0])
        Rs = np.stack([np.cross(ydn, hz), ydn, hz], axis=1)          # hand level, pointing up the slope, closing sideways
        k = np.cross([0.0, 0.0, 1.0], u)
        k /= np.linalg.norm(k)
        Rk = Rot.from_rotvec(k * np.arccos(np.clip(u[2], -1, 1))).as_matrix()   # turns upright into up-slope
        Rt = Rk @ Rs
        g = np.array([cb[0], cb[1], zg])
        # the hand comes in level from the downhill side: anything in its way there?
        O = self.others(exclude=(name,))
        rel = O - g
        along = rel @ hz
        side = rel @ Rs[:, 0]
        hit = (along > -0.24) & (along < -0.02) & (np.abs(side) < 0.11) & (np.abs(rel[:, 2]) < 0.045)
        self.log(f"  lay {name} on the rack: neck grip at ({g[0]:.3f},{g[1]:.3f},{g[2]:.3f}) body r {rb:.3f}, "
                 f"hand from ({-hz[0]:.2f},{-hz[1]:.2f}) side" + (f", {int(hit.sum())} points in its way" if hit.sum() else ""))
        pre = g - hz * 0.13
        arm.set_grip(False, 4)
        z_hi = max(zg + 0.07, top + 0.04)
        cur = arm.pos()
        if cur[2] < z_hi - 0.01:
            arm.goto([cur[0], cur[1], z_hi], tol=0.02, max_n=25, rtol=0.3)
        yaw0 = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        arm.goto([pre[0], pre[1], z_hi], R=rdown(yaw0), tol=0.03, max_n=45, rtol=0.3)
        arm.goto([pre[0], pre[1], z_hi], R=Rs, tol=0.02, max_n=60, rtol=0.1)
        arm.goto([pre[0], pre[1], zg], R=Rs, tol=0.01, max_n=40, rtol=0.06)
        arm.goto(g + hz * 0.003, R=Rs, tol=0.006, max_n=45, rtol=0.05, vmax=0.6)
        arm.set_grip(True, 10)
        if arm.opening() < 0.004:
            raise SkillError(f"could not grasp {name}'s neck")
        self.held = dict(name=name, local=np.zeros((1, 3)), side=True)
        cur = arm.pos()
        arm.goto(cur + np.array([0.0, 0.0, 0.17]), R=Rs, tol=0.02, max_n=40, rtol=0.1)
        arm.goto(arm.pos(), R=Rt, tol=0.02, max_n=60, rtol=0.06)
        e_off = self._rack_side(sh, min(0.05, max(0.0, sh["half"] - rb - 0.02)))
        bottom_t = sh["edge"] + 0.045 * u + (rb + 0.003) * nv + e_off * e
        grip_t = bottom_t + gz * u
        self.log(f"  lay {name}: bottom to ({bottom_t[0]:.3f},{bottom_t[1]:.3f},{bottom_t[2]:.3f}), grip ({grip_t[0]:.3f},{grip_t[1]:.3f},{grip_t[2]:.3f})")
        arm.goto(grip_t + 0.09 * nv + np.array([0, 0, 0.03]), R=Rt, tol=0.015, max_n=80, rtol=0.06)
        arm.goto(grip_t + 0.015 * nv, R=Rt, tol=0.008, max_n=50, rtol=0.05, vmax=0.5)
        arm.goto(grip_t, R=Rt, tol=0.006, max_n=20, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.held = None
        self.ent[name].moved = True
        arm.goto(arm.pos() + 0.08 * nv, R=Rt, tol=0.02, max_n=30)
        arm.hold(10)

    # ---------------------------------------------------------------- a flat thing, set down tilted
    def _rack_flat(self, name, sh):
        arm = self.arm
        u, nv, e = sh["u"], sh["n"], sh["e"]
        hz = np.array([u[0], u[1], 0.0])
        hz /= np.linalg.norm(hz)
        yaw = arm.best_yaw(float(np.arctan2(e[1], e[0])))           # fingers along the shelf's edge: clear of the board
        cur = arm.pos()
        z0 = max(cur[2], sh["edge"][2] + 0.16)
        arm.goto([cur[0], cur[1], z0], yaw=yaw, tol=0.02, max_n=35, rtol=0.08)
        hi = self.held_info()
        H = self.held_points()
        g = arm.pos()
        au = (H - g)[:, :2] @ hz[:2]
        half_u = 0.5 * float(au.max() - au.min())
        v0 = np.array([hi["off"][0], hi["off"][1], hi["bottom"]])
        k = np.cross([0.0, 0.0, 1.0], nv)
        k /= np.linalg.norm(k)
        Rk = Rot.from_rotvec(k * np.arccos(np.clip(nv[2], -1, 1))).as_matrix()
        Rt = Rk @ rdown(yaw)
        e_off = self._rack_side(sh, min(0.04, max(0.0, sh["half"] - 0.06)))
        target_b = sh["edge"] + (half_u + 0.015) * u + 0.004 * nv + e_off * e
        grip_t = target_b - Rk @ v0
        self.log(f"  set {name} on the rack shelf: bottom centre to ({target_b[0]:.3f},{target_b[1]:.3f},{target_b[2]:.3f}), half length {half_u:.3f}")
        above = grip_t + 0.10 * nv + np.array([0, 0, 0.03])
        arm.goto([above[0], above[1], max(above[2], z0)], yaw=yaw, tol=0.02, max_n=70, rtol=0.08)
        arm.goto(above, R=Rt, tol=0.015, max_n=50, rtol=0.06)
        arm.goto(grip_t + 0.012 * nv, R=Rt, tol=0.008, max_n=50, rtol=0.05, vmax=0.5)
        arm.goto(grip_t + 0.002 * nv, R=Rt, tol=0.006, max_n=20, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.held = None
        self.ent[name].moved = True
        arm.goto(arm.pos() + 0.08 * nv, R=Rt, tol=0.02, max_n=30)
        arm.hold(10)
'''

# ---- vmicro.py --------------------------------------------------------------------------------------------------------
_V1["vmicro"] = r'''"""K9D-V microwave skills, from the cameras only. A microwave is a box open on one side, with a door hinged at one
front edge. A mug goes in body first: the hand holds the mug's handle from the side (level, pointing at the mug), so it
stays outside the box while the mug slides in over the floor. The door is then swung shut by pushing its outer face
along its arc with the closed fingers, near its top edge (the hand stays above the door)."""
import os
import numpy as np
from scipy.spatial import cKDTree

from skills import SkillError, rdown


def _side_R(approach, pitch=0.0):
    """Hand pointing along `approach` (horizontal), tipped down by `pitch`, fingers closing sideways (level)."""
    from scipy.spatial.transform import Rotation as Rot
    z = np.array([approach[0], approach[1], 0.0])
    z /= np.linalg.norm(z)
    y = np.array([0.0, 0.0, -1.0])
    R = np.stack([np.cross(y, z), y, z], axis=1)
    if pitch:
        for sgn in (1.0, -1.0):
            Rp = Rot.from_rotvec(R[:, 0] * sgn * pitch).as_matrix() @ R
            if Rp[2, 2] < 0:
                return Rp
    return R


class MicrowaveSkills:
    def micro_geom(self, mw, door=None, fresh=False):
        """The microwave's opening from the cameras: outward normal n (xy), the opening plane (offset along n), its
        side edges along t, the floor and ceiling heights, the door's hinge and free end."""
        from vfixtures import group_of
        T = self.ent[mw].P
        seeds = [T] + ([self.ent[door].P] if door and door in self.ent else [])
        src = self.S if fresh else np.vstack([self.scene.P, self.S])     # fresh: only what the last look saw
        G = group_of(src, np.vstack(seeds), eps=0.015, box=0.45)
        G = G[G[:, 2] > self.table_z + 0.01]
        # the roof: the highest densely seen flat layer (a few stray points above it, e.g. from the arm, do not count)
        hz, ez = np.histogram(G[:, 2], bins=np.arange(G[:, 2].min(), G[:, 2].max() + 0.006, 0.003))
        dense = np.where(hz >= max(20, 0.12 * hz.max()))[0]
        top = float(min(np.percentile(G[:, 2], 99.5), ez[dense.max() + 1] if len(dense) else 9.0))
        G = G[G[:, 2] < top + 0.006]
        # the door: an upright panel standing out of the box (when open). The box: the part with the wide flat top
        roof = G[G[:, 2] > top - 0.012]
        # the box's roof is wide; the open door's top edge is a thin strip at about the same height: wear it away
        from scipy import ndimage
        cell = 0.01
        lo_r = roof[:, :2].min(0) - 0.02
        ij = ((roof[:, :2] - lo_r) / cell).astype(int)
        occ = np.zeros(ij.max(0) + 3, bool)
        occ[ij[:, 0], ij[:, 1]] = True
        occ = ndimage.binary_closing(occ, iterations=1)
        core = ndimage.binary_erosion(occ, iterations=2)
        labr, kr = ndimage.label(core)
        if kr:
            big = np.argmax(ndimage.sum(core, labr, range(1, kr + 1))) + 1
            keep = ndimage.binary_dilation(labr == big, iterations=2) & occ
            roof = roof[keep[ij[:, 0], ij[:, 1]]]
        rtree = cKDTree(roof[:, :2])
        bc = roof[:, :2].mean(0)
        outside = rtree.query(G[:, :2], k=1)[0] > 0.025          # not under the box's roof (as far as it is seen)
        D = G[outside & (G[:, 2] > self.table_z + 0.03)]
        if len(D) > 30:                                           # the door: the biggest connected piece out there
            import vscene
            labd = vscene._components(len(D), cKDTree(D).query_pairs(0.02, output_type="ndarray"))
            D = D[labd == np.bincount(labd).argmax()]
        if len(D) < 30:
            raise SkillError("microwave: door not seen")
        door_top = float(np.percentile(D[:, 2], 97))
        # the door panel seen from above is a thin straight strip: the line through most of its points (RANSAC)
        rng = np.random.default_rng(3)
        xy = D[:, :2]
        best = (0, None)
        for _ in range(300):
            i, j = rng.choice(len(xy), 2, replace=False)
            v = xy[j] - xy[i]
            L = np.linalg.norm(v)
            if L < 0.05:
                continue
            v /= L
            nrm = np.array([-v[1], v[0]])
            k = int(np.sum(np.abs((xy - xy[i]) @ nrm) < 0.015))
            if k > best[0]:
                best = (k, (xy[i].copy(), v))
        if best[1] is not None:
            p0, v = best[1]
            inl = np.abs((xy - p0) @ np.array([-v[1], v[0]])) < 0.015
            D = D[inl]
        dc = D[:, :2].mean(0)
        Xd = D[:, :2] - dc
        w, V = np.linalg.eigh(Xd.T @ Xd)
        dd = V[:, 1]                                    # the door panel's horizontal direction
        s = Xd @ dd
        e1, e2 = dc + dd * s.min(), dc + dd * s.max()
        # the hinge is the panel end nearer the box
        def box_dist(p):
            return float(rtree.query(p, k=1)[0])
        hinge, free = (e1, e2) if box_dist(e1) < box_dist(e2) else (e2, e1)
        ndoor = free - hinge
        ndoor /= np.linalg.norm(ndoor)                  # the opening faces roughly where the open door points
        n = ndoor
        # the box's front face itself: the upright plane of the box (not the door) facing most nearly that way
        Bw = G[~outside & (G[:, 2] > self.table_z + 0.07) & (G[:, 2] < top - 0.03)]
        if len(Bw) > 40:
            rng2 = np.random.default_rng(5)
            bxy = Bw[:, :2]
            bestf = (0, None)
            # the front face runs through the hinge corner: lines through the hinge and one box point each
            near = np.linalg.norm(bxy - hinge, axis=1)
            cand = np.where((near > 0.06) & (near < 0.40))[0]
            for i in (rng2.choice(cand, min(400, len(cand)), replace=False) if len(cand) else []):
                v = bxy[i] - hinge
                v /= np.linalg.norm(v)
                nrm = np.array([v[1], -v[0]])
                if nrm @ ndoor < 0:
                    nrm = -nrm
                if nrm @ ndoor < np.cos(np.radians(35)):
                    continue
                k = int(np.sum(np.abs((bxy - hinge) @ nrm) < 0.008))
                if k > bestf[0]:
                    bestf = (k, nrm)
            if bestf[1] is not None and bestf[0] >= 15:
                n = bestf[1]
                fpts = bxy[np.abs((bxy - hinge) @ n) < 0.008]
                plane_f = float(np.median((fpts - hinge) @ n)) if len(fpts) else None
        # no front face seen (a steep view from above): the roof's front edge gives the box's turn. Among directions
        # near the open door's, the one whose front slab of the roof holds the most points is square to that edge
        if n is ndoor and len(roof) > 40:
            base = float(np.arctan2(ndoor[1], ndoor[0]))
            bestr = (0, None)
            for dth in np.radians(np.arange(-40, 41, 1.0)):
                nr = np.array([np.cos(base + dth), np.sin(base + dth)])
                pr = roof[:, :2] @ nr
                k = int(np.sum(pr > np.percentile(pr, 99.5) - 0.01))
                if k > bestr[0]:
                    bestr = (k, nr)
            if bestr[1] is not None:
                n = bestr[1]
                self.log(f"  microwave {mw}: no front face seen; roof's front edge faces ({n[0]:.2f},{n[1]:.2f})")
        tvec = np.array([-n[1], n[0]])
        # the box's face along n: its extent along n, from the roof
        ext_n = (roof[:, :2] - hinge) @ n
        plane = float(np.percentile(ext_n, 98))         # front face of the box along n (relative to the hinge)
        if locals().get("plane_f") is not None and abs(locals()["plane_f"] - plane) < 0.03:
            plane = locals()["plane_f"]
        B = G[~outside]
        lat = (B[:, :2] - hinge) @ tvec
        dep = (B[:, :2] - hinge) @ n
        front = B[(dep > plane - 0.03) & (dep < plane + 0.01) & (B[:, 2] < top - 0.03) & (B[:, 2] > self.table_z + 0.075)]
        # the opening: the widest gap along t in the front face (its frame: wall at the hinge side, panel at the other)
        latf = np.sort((front[:, :2] - hinge) @ tvec) if len(front) else np.array([])
        lo_box, hi_box = float(np.percentile(lat, 1)), float(np.percentile(lat, 99))
        gap = (lo_box, hi_box)
        if len(latf) > 10:
            pts = np.concatenate([[lo_box], latf, [hi_box]])
            k = int(np.argmax(np.diff(pts)))
            if pts[k + 1] - pts[k] > 0.10:
                gap = (float(pts[k]), float(pts[k + 1]))
        inside = B[(dep < plane - 0.03) & (lat > gap[0] + 0.02) & (lat < gap[1] - 0.02) & (B[:, 2] < top - 0.04)]
        floor = float(np.percentile(inside[:, 2], 50)) if len(inside) > 20 else self.table_z + 0.045
        ceiling = top - 0.021
        g = dict(n=n, t=tvec, hinge=hinge, free=free, plane=plane, gap=gap, floor=floor, ceiling=ceiling, top=top,
                 door_len=float(np.linalg.norm(free - hinge)), box_c=bc, door_top=door_top, roof_xy=roof[:, :2].copy())
        self.log(f"  microwave {mw}: opening faces ({n[0]:.2f},{n[1]:.2f}), hinge ({hinge[0]:.3f},{hinge[1]:.3f}), "
                 f"free end ({free[0]:.3f},{free[1]:.3f}), front {plane:.3f} m out, gap {gap[0]:.3f}..{gap[1]:.3f} along the face, "
                 f"floor {floor:.3f} ceiling {ceiling:.3f}, roof {top:.3f}, door top {door_top:.3f}")
        return g

    def mug_handle(self, name):
        from vskills import circle_fit
        P = self.ent[name].P
        top, bot = float(P[:, 2].max()), float(P[:, 2].min())
        rim = P[P[:, 2] > top - 0.012]
        cb, R = circle_fit(rim[:, :2])
        if not 0.02 < R < 0.08:
            raise SkillError(f"{name}: rim not round")
        r = np.linalg.norm(P[:, :2] - cb, axis=1)
        H = P[(r > R + 0.008) & (P[:, 2] > bot + 0.012) & (P[:, 2] < top - 0.004)]
        if len(H) < 8:
            raise SkillError(f"{name}: handle not seen")
        hdir = np.median(H[:, :2], axis=0) - cb
        hdir /= np.linalg.norm(hdir)
        along = (H[:, :2] - cb) @ hdir
        r_out = float(np.percentile(along, 97))
        Hb = H[along > r_out - 0.015]
        zlo, zhi = float(Hb[:, 2].min()), float(Hb[:, 2].max())
        return dict(c=cb, R=float(R), dir=hdir, r_out=r_out, zlo=zlo, zhi=zhi, top=top, bottom=bot)

    def mug_turn(self, name, want, to=None):
        """Turn a mug in place about its own upright axis so that its handle points along `want` (xy): pinch its
        rim from above (one finger inside the cup, one outside), lift it a little, carry the pinched rim point around
        the cup's middle while the hand turns with it, and set it down."""
        from skills import gripper_hits
        arm = self.arm
        h = self.mug_handle(name)
        c, R, hd = h["c"], h["R"], h["dir"]
        turn = float((np.arctan2(want[1], want[0]) - np.arctan2(hd[1], hd[0]) + np.pi) % (2 * np.pi) - np.pi)
        zg = h["top"] - 0.016                            # finger pads 1.6 cm down over the rim
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.006] if len(O) else O
        b = np.asarray(arm.E.robots[0].base_pos[:2], float)
        q7_now = float(arm.d.qpos[arm.E.robots[0]._ref_joint_pos_indexes[6]])
        p_now = arm.pos()[:2]

        def q7_at(total_turn, at):
            da = np.arctan2(at[1] - b[1], at[0] - b[0]) - np.arctan2(p_now[1] - b[1], p_now[0] - b[0])
            return q7_now + da - total_turn

        def rot(v, a):
            ca, sa = np.cos(a), np.sin(a)
            return np.array([ca * v[0] - sa * v[1], sa * v[0] + ca * v[1]])

        # the hand's turn for the grasp by the handle that follows (from outside, toward the cup's middle)
        Rn = _side_R(-np.asarray(want, float), np.radians(float(os.environ.get("K9D_MUG_PITCH", "40"))))
        y_next = float(np.arctan2(Rn[1, 0], Rn[0, 0]))
        best = None
        for side in (1.0, -1.0, 0.0):                    # rim point a quarter turn from the handle (either way) or opposite
            u = rot(hd, np.pi / 2 * side) if side else -hd
            p = c + u * R
            for s0 in (float(np.arctan2(u[1], u[0])), float(np.arctan2(u[1], u[0])) + np.pi):
                for tr in (turn, turn - np.sign(turn) * 2 * np.pi):
                    y0 = (s0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi
                    c_to0 = c if to is None else np.asarray(to, float)
                    qs = [abs(q7_at(y0 + tr * f, c + (c_to0 - c) * f + rot(p - c, tr * f))) for f in (0.0, 0.5, 1.0)]
                    nh = gripper_hits(O, np.array([p[0], p[1], zg]), s0, opening=0.04) if len(O) else 0
                    yend = abs((s0 + tr - y_next + np.pi) % (2 * np.pi) - np.pi)
                    cost = 10.0 * (max(qs) > arm.Q7_LIM) + 5.0 * (nh > 0) + 0.3 * abs(tr) + 0.1 * max(qs) + 0.5 * yend
                    if best is None or cost < best[0]:
                        best = (cost, p, s0, tr, max(qs), nh)
        _, p, s0, tr, qmax, nh = best
        self.log(f"  turn {name}: handle ({hd[0]:.2f},{hd[1]:.2f}) to ({want[0]:.2f},{want[1]:.2f}): "
                 f"{np.degrees(tr):.0f} deg, holding the rim at ({p[0]:.3f},{p[1]:.3f}), wrist up to {qmax:.2f}")
        arm.set_grip(False, 3)
        cur = arm.pos()
        z_hi = max(h["top"] + 0.07, cur[2])
        arm.goto([cur[0], cur[1], z_hi], tol=0.02, max_n=20, rtol=0.4)
        arm.goto([p[0], p[1], z_hi], yaw=s0, tol=0.012, max_n=50, rtol=0.08)
        arm.set_opening(0.036)
        arm.goto([p[0], p[1], zg], yaw=s0, tol=0.005, max_n=35, rtol=0.05, vmax=0.5, open_to=0.036, xy_first=True)
        arm.set_grip(True, 8)
        self.log(f"    turn: rim pinched t={arm.t}")
        if arm.opening() < 0.002:
            arm.set_grip(False, 3)
            raise SkillError(f"could not pinch {name}'s rim to turn it")
        zl = zg + 0.015
        c_to = c if to is None else np.asarray(to, float)
        if to is not None and len(O):                  # carried over to `to`: high enough to pass over what is between
            seg = c_to - c
            L2 = float(seg @ seg) + 1e-9
            f = np.clip(((O[:, :2] - c) @ seg) / L2, 0.0, 1.0)
            dd = np.linalg.norm(O[:, :2] - (c + f[:, None] * seg), axis=1)
            on = O[dd < R + 0.05]
            if len(on):
                zl = max(zl, float(on[:, 2].max()) + 0.02 + (zg - h["bottom"]))
        arm.goto([p[0], p[1], zl], yaw=s0, tol=0.008, max_n=20, rtol=0.06, vmax=0.5)
        k = max(3, int(np.ceil(abs(tr) / np.radians(30))))
        for i in range(1, k + 1):
            th = tr * i / k
            q = c + (c_to - c) * (i / k) + rot(p - c, th)
            arm.goto([q[0], q[1], zl], yaw=s0 + th, tol=0.008, max_n=8 if i < k else 12, rtol=0.08, vmax=0.6)
        q = c_to + rot(p - c, tr)
        arm.goto([q[0], q[1], zg + 0.003], yaw=s0 + tr, tol=0.005, max_n=20, rtol=0.06, vmax=0.4)
        arm.set_grip(False, 5)
        self.log(f"    turn: set down t={arm.t}")
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.07]), tol=0.02, max_n=15, rtol=0.3)
        # the cup is where it was, turned: read its points anew around its middle (its handle is elsewhere now)
        self.refresh()
        S = self.S
        E = [e.P for k2, e in self.ent.items() if k2 != name and len(e.P)]
        sel = ((np.linalg.norm(S[:, :2] - c_to, axis=1) < h["r_out"] + 0.02) & (S[:, 2] > self.table_z + 0.004)
               & (S[:, 2] < h["top"] + 0.012))
        P = S[sel]
        if E and len(P):
            P = P[~np.isfinite(cKDTree(np.vstack(E)).query(P, k=1, distance_upper_bound=0.008)[0])]
        if len(P) > 60:
            self.ent[name].P = P
        self.ent[name].moved = True

    def _mug_spot(self, mg, h, name):
        """A free spot on the table in front of the microwave's opening, within easy reach, to set a mug down at after
        turning it (so the grasp by its handle and the way in are short). None: no such spot, turn it where it is."""
        n, tv = mg["n"], mg["t"]
        lat_c = 0.5 * (mg["gap"][0] + mg["gap"][1])
        O = self.others(exclude=(name,))
        O = O[O[:, 2] > self.table_z + 0.01] if len(O) else O
        tree = cKDTree(O[:, :2]) if len(O) else None
        b = np.asarray(self.arm.E.robots[0].base_pos[:2], float)
        cands = []
        for d in (0.22, 0.28, 0.34, 0.40):
            for off in (0.0, -0.08, 0.08, -0.16, 0.16, -0.24, 0.24):
                q = mg["hinge"] + tv * (lat_c + off) + n * (mg["plane"] + d)
                if np.linalg.norm(q - mg["hinge"]) < mg["door_len"] + h["r_out"] + 0.03:
                    continue                               # where the door swings
                r = float(np.linalg.norm(q - b))
                if not 0.30 < r < 0.68:
                    continue
                if tree is not None and tree.query(q, k=1)[0] < h["r_out"] + 0.025:
                    continue
                cands.append((d + 0.6 * abs(off), q))
        if not cands:
            self.log(f"  {name}: no free spot in front of the opening: turning it where it is")
            return None
        q = min(cands, key=lambda x: x[0])[1]
        self.log(f"  {name}: will set it down turned at ({q[0]:.3f},{q[1]:.3f}), in front of the opening")
        return q

    def microwave_put(self, name, mw, door=None):
        arm = self.arm
        mg = self.micro_geom(mw, door)
        h = self.mug_handle(name)
        n, tv = mg["n"], mg["t"]
        self.log(f"  {name}: body ({h['c'][0]:.3f},{h['c'][1]:.3f}) r {h['R']:.3f}, handle toward ({h['dir'][0]:.2f},{h['dir'][1]:.2f}) "
                 f"out to {h['r_out']:.3f}, z {h['zlo']:.3f}..{h['zhi']:.3f}")
        if h["dir"] @ n < 0.6 and getattr(self, "_micro_in", 0):
            raise SkillError(f"{name}'s handle does not face out of the microwave (one thing is in already: not turning it)")
        if h["dir"] @ n < 0.6:
            self.log(f"  {name}: its handle faces ({h['dir'][0]:.2f},{h['dir'][1]:.2f}), not out of the opening: turning it first")
            self.mug_turn(name, n, to=self._mug_spot(mg, h, name))
            h = self.mug_handle(name)
            self.log(f"  {name}: body ({h['c'][0]:.3f},{h['c'][1]:.3f}) r {h['R']:.3f}, handle toward ({h['dir'][0]:.2f},{h['dir'][1]:.2f}) "
                     f"out to {h['r_out']:.3f}, z {h['zlo']:.3f}..{h['zhi']:.3f}")
            if h["dir"] @ n < 0.6:
                raise SkillError(f"{name}'s handle does not face out of the microwave (turning it did not work)")
        # grasp the handle's outer bar from outside, hand level
        gin = h["r_out"] - 0.006
        g = np.array([*(h["c"] + h["dir"] * gin), 0.5 * (h["zlo"] + h["zhi"])])
        pitch = np.radians(float(os.environ.get("K9D_MUG_PITCH", "40")))     # the wrist rides high, over things behind
        Rs = _side_R(-h["dir"], pitch)
        back = -Rs[:, 2]                               # from the grip back toward the hand
        pre = g + back * 0.12
        arm.set_grip(False, 4)
        z_hi = max(h["top"] + 0.06, g[2] + 0.08)
        cur = arm.pos()
        if cur[2] < z_hi - 0.01:
            arm.goto([cur[0], cur[1], z_hi], tol=0.02, max_n=25, rtol=0.3)
        yaw0 = float(np.arctan2(Rs[1, 0], Rs[0, 0]))
        arm.goto([pre[0], pre[1], max(z_hi, pre[2])], R=rdown(yaw0), tol=0.03, max_n=45, rtol=0.3)
        arm.goto([pre[0], pre[1], max(z_hi, pre[2])], R=Rs, tol=0.02, max_n=60, rtol=0.1)
        arm.set_opening(0.045)
        arm.goto(pre, R=Rs, tol=0.01, max_n=40, rtol=0.06, open_to=0.045)
        arm.goto(g - back * 0.002, R=Rs, tol=0.005, max_n=45, rtol=0.05, vmax=0.5, open_to=0.045)
        arm.set_grip(True, 10)
        self.log(f"    put: handle grasped t={arm.t}")
        if arm.opening() < 0.003:
            raise SkillError(f"could not grasp {name}'s handle")
        self.held = dict(name=name, local=np.zeros((1, 3)), side=True)
        hang = g[2] - h["bottom"]                      # how far the mug's bottom hangs below the grip
        gp = arm.pos()
        lift = max(0.07, mg["floor"] + 0.02 - h["bottom"])
        arm.goto(gp + np.array([0, 0, lift]), R=Rs, tol=0.015, max_n=35, rtol=0.08, vmax=0.6)
        # where the mug's body goes: in the middle of the opening, well inside its front
        lat_c = 0.5 * (mg["gap"][0] + mg["gap"][1]) + 0.012
        # deep enough that the handle is inside the front too (the door must shut in front of it), short of the back
        depth_in = min(max(h["r_out"] + 0.018, h["R"] + 0.03), 0.165 - h["R"] - 0.012)
        body_t = mg["hinge"] + tv * lat_c + n * (mg["plane"] - depth_in)
        grip_t = body_t + n * gin
        z_in = mg["floor"] + 0.012 + hang
        if z_in - hang + (h["top"] - h["bottom"]) > mg["ceiling"] - 0.004:
            raise SkillError(f"{name} is too tall for the microwave")
        Ri = _side_R(-n, pitch)
        pre_in = grip_t + n * 0.13
        self.log(f"  {name} into {mw}: body to ({body_t[0]:.3f},{body_t[1]:.3f}), grip ({grip_t[0]:.3f},{grip_t[1]:.3f},{z_in:.3f})")
        cur = arm.pos()
        arm.goto([pre_in[0], pre_in[1], max(cur[2], z_in + 0.01)], R=Ri, tol=0.015, max_n=70, rtol=0.06, vmax=0.6)
        arm.goto([pre_in[0], pre_in[1], z_in + 0.006], R=Ri, tol=0.008, max_n=30, rtol=0.05, vmax=0.5)
        arm.goto([grip_t[0], grip_t[1], z_in + 0.006], R=Ri, tol=0.007, max_n=60, rtol=0.05, vmax=0.4)
        arm.goto([grip_t[0], grip_t[1], z_in - 0.008], R=Ri, tol=0.005, max_n=15, rtol=0.05, vmax=0.3)
        arm.set_grip(False, 8)
        self.log(f"    put: let go inside t={arm.t}")
        self.held = None
        self.ent[name].moved = True
        cur = arm.pos()
        arm.goto(cur + np.array([*n, 0.0]) * 0.10, R=Ri, tol=0.015, max_n=25, rtol=0.1)
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.06]), R=Ri, tol=0.02, max_n=15, rtol=0.2)
        cur = arm.pos()                       # hand back to pointing down, here in the open, before anything else
        arm.goto(cur, R=rdown(float(np.arctan2(Ri[1, 0], Ri[0, 0]))), tol=0.02, max_n=30, rtol=0.15)

    def microwave_close(self, door, mw=None, retry=True):
        """Swing the door shut: closed fingers press its outer face near the top edge and follow its arc."""
        arm = self.arm
        mwn = mw or next((k for k, e in self.ent.items() if e.kind.lower() == "microwave"), None)
        if retry or getattr(self, "_mg_close", None) is None:
            self._mg_close = self.micro_geom(mwn if mwn else door, door)   # the box from every view so far (it does not move)
        mg = self._mg_close
        hinge, free, n = mg["hinge"], mg["free"], mg["n"]
        L = mg["door_len"]
        a0 = float(np.arctan2(*(free - hinge)[::-1]))
        # the door may have moved since it was seen (putting something in can nudge it): where it is now
        a_now = self._door_now(mg, mwn if mwn else door, door, a0)
        if a_now is not None:
            if abs((a_now - a0 + np.pi) % (2 * np.pi) - np.pi) > np.radians(4):
                self.log(f"  close {door}: the door has moved to {np.degrees(a_now):.0f} deg")
            a0 = a_now
        # closed: the door lies along the box's front, pointing from the hinge across the opening
        tv = mg["t"]
        side = 1.0 if (np.array([np.mean(mg["gap"]), 0.0]) @ np.array([1.0, 0.0])) >= 0 else -1.0
        across = tv if np.mean(mg["gap"]) >= 0 else -tv
        a1 = float(np.arctan2(across[1], across[0]))
        da = (a1 - a0 + np.pi) % (2 * np.pi) - np.pi
        r = 0.62 * L
        zt = min(mg["top"], mg["door_top"]) - 0.03            # fingers well onto the door panel, below its top edge
        def at(a, off):
            d = np.array([np.cos(a), np.sin(a)])
            o = np.array([d[1], -d[0]]) * np.sign(da)          # the door's outer face (the side the push comes from)
            return hinge + d * r + o * off
        self.log(f"  close {door}: door at {np.degrees(a0):.0f} deg, shut at {np.degrees(a1):.0f} deg; pushing at {r:.2f} m from the hinge")
        arm.set_grip(True, 5)
        yaw = arm.yaw()                       # keep the hand's turn as it is: the hand rides above the door's top
        p0 = at(a0, 0.035)
        cur = arm.pos()
        zs = max(zt + 0.06, mg["top"] + 0.05)
        arm.goto([cur[0], cur[1], max(cur[2], zs)], yaw=yaw, tol=0.02, max_n=25)
        arm.goto([p0[0], p0[1], zs], yaw=yaw, tol=0.012, max_n=60, rtol=0.08)
        arm.goto([p0[0], p0[1], zt], yaw=yaw, tol=0.008, max_n=30, rtol=0.06)
        # follow the arc past where the door should shut (the face estimate may be a little off): a shut door stops
        # the fingers, and then this stops
        stp = np.radians(8)
        steps = max(4, int(abs(da) / stp))
        extra = int(np.radians(40) / stp)
        stuck = 0
        for k in range(1, steps + extra + 1):
            a = a0 + da * min(1.0, k / steps) + np.sign(da) * stp * max(0, k - steps)
            q = at(a, 0.012)
            before = arm.pos()
            arm.goto([q[0], q[1], zt], yaw=yaw, tol=0.008, max_n=10, rtol=0.1, vmax=0.6)
            moved = float(np.linalg.norm((arm.pos() - before)[:2]))
            stuck = stuck + 1 if (k > steps and moved < 0.004) else 0
            if stuck >= 3:                     # the door is shut against the box: nothing more moves
                break
        # a last firm press straight at the box's front, near the door's free end: the latch needs it fully home
        dfin = np.array([np.cos(a1), np.sin(a1)])
        ofin = np.array([dfin[1], -dfin[0]]) * np.sign(da)
        for rr in (0.85 * L, 0.6 * L):
            q = hinge + dfin * rr + ofin * 0.03
            arm.goto([q[0], q[1], zt], yaw=yaw, tol=0.01, max_n=12, rtol=0.1, vmax=0.5)
            q2 = hinge + dfin * rr - ofin * 0.02
            arm.goto([q2[0], q2[1], zt], yaw=yaw, tol=0.006, max_n=10, rtol=0.1, vmax=0.4)
        cur = arm.pos()
        arm.goto(cur + np.array([0, 0, 0.06]), yaw=arm.yaw(), tol=0.02, max_n=15)
        arm.hold(8)
        # check with a fresh look: a door still standing out of the box gets one more go
        if retry and arm.max_steps - arm.t > 110:
            a_end = self._door_now(mg, mwn if mwn else door, door, a0)
            if a_end is not None:
                left = abs((a_end - a1 + np.pi) % (2 * np.pi) - np.pi)
                if left > np.radians(8):
                    self.log(f"  close {door}: door still {np.degrees(left):.0f} deg open, once more")
                    return self.microwave_close(door, mw, retry=False)

    def _door_now(self, mg, mw, door, a_prev):
        """The door's angle about its hinge in a fresh look, or None when it is not seen standing out of the box.
        The box does not move, so its roof and the hinge come from all views; only the door is read anew."""
        from vfixtures import group_of
        try:
            self.refresh()
            seeds = [self.ent[mw].P] + ([self.ent[door].P] if door and door in self.ent else [])
            G = group_of(self.S, np.vstack(seeds), eps=0.015, box=0.45)
        except Exception:
            return None
        if len(G) < 30:
            return None
        hinge, L = mg["hinge"], mg["door_len"]
        G = G[(G[:, 2] > self.table_z + 0.03) & (G[:, 2] < mg["top"] + 0.006)]
        D = G[cKDTree(mg["roof_xy"]).query(G[:, :2], k=1)[0] > 0.025]
        rel = D[:, :2] - hinge
        r = np.linalg.norm(rel, axis=1)
        rel = rel[(r > 0.3 * L) & (r < 1.1 * L)]
        if len(rel) < 25:
            return None
        d = (np.arctan2(rel[:, 1], rel[:, 0]) - a_prev + np.pi) % (2 * np.pi) - np.pi
        d = d[np.abs(d) < np.radians(70)]
        if len(d) < 25:
            return None
        hist, edges = np.histogram(d, bins=np.radians(np.arange(-70, 71, 4)))
        k = int(np.argmax(hist))
        if hist[k] < 15:
            return None
        mid = (edges[k] + edges[k + 1]) / 2
        return float(a_prev + np.median(d[np.abs(d - mid) < np.radians(6)]))
'''

# ---- skills.py --------------------------------------------------------------------------------------------------------
_V1["skills"] = r'''"""K9D skills for the real LIBERO / LIBERO-Pro simulator (robosuite + MuJoCo, Panda arm, OSC_POSE controller).

The planner (gpt-6-luna) only chooses the steps. These skills turn each step into arm motions, using the
simulator's object poses and collision boxes (privileged state, no camera)."""
import numpy as np
from scipy.spatial import cKDTree
import mujoco
from scipy.spatial.transform import Rotation as Rot

from lpscene import body_subtree, object_geoms, geom_points


class Done(Exception):
    """The benchmark's own success check fired."""


class OutOfTime(Exception):
    pass


class SkillError(Exception):
    pass


def rdown(yaw):
    c, s = np.cos(yaw), np.sin(yaw)
    return np.array([[c, s, 0.0], [s, -c, 0.0], [0.0, 0.0, -1.0]])


class Arm:
    POS_SCALE, ROT_SCALE = 0.05, 0.5

    def __init__(self, env, max_steps, log=None):
        self.env, self.E = env, env.env
        self.sim = self.E.sim
        self.m, self.d = self.sim.model._model, self.sim.data._data
        self.grip_sid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_SITE, "gripper0_grip_site")
        self.t, self.max_steps = 0, max_steps
        self.grip = -1.0
        self.log = log or (lambda *a: None)
        self.held = None                      # (name, offset of body origin from grip site, bottom offset)
        self.gq = self.E.robots[0]._ref_gripper_joint_pos_indexes

    # ---- state
    def pos(self):
        return self.d.site_xpos[self.grip_sid].copy()

    def rot(self):
        return self.d.site_xmat[self.grip_sid].reshape(3, 3).copy()

    def yaw(self):
        x = self.rot()[:, 0]
        return float(np.arctan2(x[1], x[0]))

    def opening(self):
        q = self.sim.data.qpos[self.gq]
        return float(q[0] - q[1])

    def body(self, name):
        return self.d.xpos[self.E.obj_body_id[name]].copy()

    # ---- stepping
    frame_cb = None
    GAIN = 1.0
    RGAIN = 1.0
    KI = 0.35

    def step(self, a):
        obs, _, done, _ = self.env.step(np.clip(np.asarray(a, dtype=float), -1, 1))
        self.obs = obs
        self.t += 1
        if Arm.frame_cb is not None:
            Arm.frame_cb(self, obs)
        if done:
            raise Done()
        if self.t >= self.max_steps:
            raise OutOfTime()
        if self.slip_watch and self.opening() < min(0.004, 0.4 * self.slip_watch):
            self.slip_watch = 0.0
            raise Slipped()

    def hold(self, n, grip=None):
        g = self.grip if grip is None else grip
        for _ in range(n):
            self.step([0, 0, 0, 0, 0, 0, g])

    Q7_LIM = 2.55

    def q7_pred(self, yaw_t, at_xy):
        """Predicted wrist joint (q7) once the hand is top-down at yaw_t above at_xy: q7 tracks the direction
        from the arm's base to the hand minus the hand's yaw (measured: q7 = 2.36 + atan - yaw, mod turns)."""
        b = np.asarray(self.E.robots[0].base_pos[:2], float)
        p = self.pos()[:2]
        da = np.arctan2(at_xy[1] - b[1], at_xy[0] - b[0]) - np.arctan2(p[1] - b[1], p[0] - b[0])
        r = (yaw_t - self.yaw() + np.pi) % (2 * np.pi) - np.pi          # the controller turns the short way
        return float(self.d.qpos[self.E.robots[0]._ref_joint_pos_indexes[6]] + da - r)

    def best_yaw(self, yaw, at=None):
        """The gripper is symmetric: pick yaw or yaw+pi, whichever is closer to the current yaw
        (or, given the target spot, whichever keeps the wrist joint inside its range there)."""
        cur = self.yaw()
        cands = [yaw + k * np.pi for k in (-2, -1, 0, 1, 2)]
        if at is None:
            return min(cands, key=lambda y: abs((y - cur + np.pi) % (2 * np.pi) - np.pi) + 0 * y)
        def cost(y):
            r = abs((y - cur + np.pi) % (2 * np.pi) - np.pi)
            q = abs(self.q7_pred(y, at))
            return r + (10.0 if q > self.Q7_LIM else 0.0) + max(0.0, q - 2.0) * 2
        return min(cands, key=cost)

    def _finger_cmd(self, target, prev):
        o = self.opening()
        pred = o + 2.5 * (o - prev)
        return (1.0 if pred > target + 0.003 else (-1.0 if pred < target - 0.003 else 0.0)), o

    slip_watch = 0.0           # while carrying: the grip's opening when it closed on the thing (0: not watching)
    tilt = 0.0                 # hand tipped about its own y axis (radians), kept while carrying (a plate held by its rim)

    def goto(self, p, yaw=None, R=None, tol=0.005, max_n=70, vmax=1.0, rtol=0.04, grip=None, settle=0, open_to=None,
             xy_first=False):
        p = np.asarray(p, dtype=float)
        if R is None:
            R = rdown(self.yaw() if yaw is None else yaw)
            if self.tilt:
                c_, s_ = np.cos(self.tilt), np.sin(self.tilt)
                R = R @ np.array([[c_, 0.0, s_], [0.0, 1.0, 0.0], [-s_, 0.0, c_]])
        g = self.grip if grip is None else grip
        prev_o = self.opening()
        best, stall = 1e9, 0
        I = np.zeros(3)
        was_slow = False
        for k in range(max_n):
            e = p - self.pos()
            if np.linalg.norm(e) < 0.03:
                I = np.clip(I + e, -0.04, 0.04)              # integral action removes the controller's steady offset
            else:
                I[:] = 0
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            # going down onto something: while well off the spot sideways, mostly fix that, and descend slowly
            slow = xy_first and e[2] < -0.004 and np.linalg.norm(e[:2]) > 0.006
            if slow != was_slow:
                best, stall, was_slow = 1e9, 0, slow
            err = (np.linalg.norm(e[:2]) + 0.3 * abs(e[2]) if slow else np.linalg.norm(e)) + 0.05 * np.linalg.norm(rv)
            far = err > 0.03
            if err < best - (0.001 if far else 0.0007):
                best, stall = err, 0
            else:
                stall += 1
                if stall >= (10 if far else 4):    # blocked, or at the controller's steady-state error
                    break
            a = (self.GAIN * e + self.KI * I) / self.POS_SCALE
            if slow:
                a[2] *= 0.35
            mx = np.max(np.abs(a))
            if mx > vmax:
                a = a * vmax / mx
            ar = self.RGAIN * rv / self.ROT_SCALE
            mr = np.max(np.abs(ar))
            if mr > 1.0:
                ar = ar / mr
            if np.linalg.norm(e) < tol and np.linalg.norm(rv) < rtol:
                break
            if open_to is not None:
                g, prev_o = self._finger_cmd(open_to, prev_o)
            self.step(list(a) + list(ar) + [g])
        for _ in range(settle):
            e = p - self.pos()
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            if open_to is not None:
                g, prev_o = self._finger_cmd(open_to, prev_o)
            self.step(list(np.clip(e / self.POS_SCALE, -1, 1)) + list(np.clip(rv / self.ROT_SCALE, -1, 1)) + [g])
        if open_to is not None:
            self.grip = 0.0
        return np.linalg.norm(p - self.pos())

    def set_opening(self, target, max_n=14):
        """Bring the fingers to about `target` (m) apart and hold them there. The finger command runs ahead of
        the fingers, so this nudges it both ways until the opening settles inside a small band."""
        R = self.rot()
        p = self.pos()
        prev = self.opening()
        for _ in range(max_n):
            o = self.opening()
            moving = o - prev
            prev = o
            pred = o + 2.5 * moving                     # where the fingers are heading
            g = 1.0 if pred > target + 0.003 else (-1.0 if pred < target - 0.003 else 0.0)
            if g == 0.0 and abs(moving) < 0.0008:
                break
            e = p - self.pos()
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            self.step(list(np.clip(e / self.POS_SCALE, -1, 1)) + list(np.clip(rv / self.ROT_SCALE, -1, 1)) + [g])
        self.grip = 0.0

    def set_grip(self, close, n=None, early=None):
        self.grip = 1.0 if close else -1.0
        if not close:
            self.slip_watch = 0.0
        n = n if n is not None else (9 if close else 6)
        R = self.rot()
        p = self.pos()
        still = 0
        prev = self.opening()
        for k in range(n):
            e = p - self.pos()
            rv = Rot.from_matrix(R @ self.rot().T).as_rotvec()
            self.step(list(np.clip(e / self.POS_SCALE, -1, 1)) + list(np.clip(rv / self.ROT_SCALE, -1, 1)) + [self.grip])
            o = self.opening()
            still = still + 1 if abs(o - prev) < 0.0006 else 0
            prev = o
            if early is not None and k >= 3 and still >= 2 and abs(o - early) < 0.006:
                break                                     # fingers rest on the object at its expected width
            if close and k >= 5 and still >= 2:
                break                                     # fingers stopped: on the object (the squeeze goes on) or shut
            if not close and k >= 3 and (o > 0.07 or still >= 2):
                break                                     # open (the fingers keep opening on their own)


# ---------------------------------------------------------------- geometry
class Geo:
    def __init__(self, env):
        self.env, self.E = env, env.env
        self.m, self.d = self.E.sim.model._model, self.E.sim.data._data
        self.names = list(self.E.objects_dict) + list(self.E.fixtures_dict)

    def kind(self, name):
        o = self.E.objects_dict.get(name) or self.E.fixtures_dict.get(name)
        return type(o).__name__ if o is not None else "Site"

    def points(self, name):
        gs = object_geoms(self.env, name)
        return np.concatenate([geom_points(self.m, self.d, g) for g in gs]) if gs else np.zeros((1, 3))

    def boxes(self, name):
        """(center, R, half sizes) for every collision box of an object."""
        out = []
        for g in object_geoms(self.env, name):
            out.append((self.d.geom_xpos[g].copy(), self.d.geom_xmat[g].reshape(3, 3).copy(), self.m.geom_size[g].copy()))
        return out

    def aabb(self, name):
        p = self.points(name)
        return p.min(0), p.max(0)

    def site(self, name):
        sid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_SITE, name)
        so = self.E.object_sites_dict[name]
        mat = self.d.site_xmat[sid].reshape(3, 3)
        return self.d.site_xpos[sid].copy(), mat.copy(), np.abs(mat @ np.asarray(so.size, dtype=float)), np.asarray(so.size, dtype=float)

    def site_parent(self, name):
        so = self.E.object_sites_dict.get(name)
        return getattr(so, "parent_name", None) if so is not None else None

    def all_points(self, exclude=()):
        pts = [self.points(n) for n in self.names if n not in exclude]
        return np.concatenate(pts) if pts else np.zeros((0, 3))

    def dense(self, name, step=0.02):
        """Surface points of an object's collision boxes, at most `step` apart (corners alone miss big faces)."""
        bx = self.boxes(name)
        if not bx:
            return self.points(name)
        out = []
        for c, R, sz in bx:
            k = int(np.clip(np.ceil(2 * np.max(sz) / step) + 1, 2, 16))
            out.append(box_cloud(c, R, sz, k))
        return np.concatenate(out)

    def surface_z(self, xy, r, exclude=(), zmax=None):
        """Highest collision point of the scene inside a disc (used to clear obstacles and find surfaces)."""
        best = None
        for n in self.names:
            if n in exclude:
                continue
            p = self.dense(n)
            sel = np.linalg.norm(p[:, :2] - xy, axis=1) < r
            if zmax is not None:
                sel &= p[:, 2] < zmax
            if np.any(sel):
                z = p[sel, 2].max()
                best = z if best is None else max(best, z)
        return best


def box_cloud(c, R, s, n=4):
    """Points on the surface of a box (center c, rotation R, half sizes s)."""
    g = np.linspace(-1, 1, n)
    pts = []
    for ax in range(3):
        for sign in (-1, 1):
            o = [i for i in range(3) if i != ax]
            uu, vv = np.meshgrid(g, g)
            p = np.zeros((uu.size, 3))
            p[:, ax] = sign
            p[:, o[0]] = uu.ravel()
            p[:, o[1]] = vv.ravel()
            pts.append(p)
    pts = np.concatenate(pts) * s
    return pts @ R.T + c


def cloud(geo, name, n=4):
    bx = geo.boxes(name)
    if not bx:
        return geo.points(name)
    return np.concatenate([box_cloud(c, R, s, n) for c, R, s in bx])


ROBOT_SIDE = np.array([-1.0, 0.0])          # the arm stands on the -x side of every LIBERO scene


def pinch_width(P, c, n, zlo, zhi, half_w=0.011):
    """Opening needed to pinch the points of cloud P across axis n (xy unit) at center c, inside a z band."""
    t = np.array([-n[1], n[0]])
    sel = (P[:, 2] > zlo) & (P[:, 2] < zhi) & (np.abs((P[:, :2] - c) @ t) < half_w)
    if not np.any(sel):
        return None, None
    proj = (P[sel, :2] - c) @ n
    return proj.max() - proj.min(), (proj.max() + proj.min()) / 2


def overhead(geo, xy, z_from, exclude=(), r=0.04, height=0.2):
    """True if some scene part is above xy (within r) between z_from and z_from + height."""
    for n in geo.names:
        if n in exclude:
            continue
        P = geo.points(n)
        sel = (np.linalg.norm(P[:, :2] - xy, axis=1) < r) & (P[:, 2] > z_from) & (P[:, 2] < z_from + height)
        if np.any(sel):
            return True
    return False


def scene_cloud(geo, exclude=(), step=0.012):
    """Dense surface points of every scene part except the excluded ones (for gripper collision checks)."""
    out = []
    for n in geo.names:
        if n in exclude:
            continue
        bx = geo.boxes(n)
        if not bx:
            out.append(geo.points(n))
            continue
        for c, R, sz in bx:
            k = int(np.clip(np.ceil(2 * np.max(sz) / step) + 1, 2, 14))
            out.append(box_cloud(c, R, sz, k))
    return np.concatenate(out) if out else np.zeros((0, 3))


def gripper_hits(S, p, yaw, opening=0.08, zcol=0.30):
    """How many scene points the open top-down gripper (and the column it descends through) would touch
    when its grip site goes to p with closing axis at angle yaw. Hand ~0.21 x 0.07 m, fingers below it."""
    if not len(S):
        return 0
    u = np.array([np.cos(yaw), np.sin(yaw)])
    v = np.array([-u[1], u[0]])
    rel = S - p
    a = np.abs(rel[:, :2] @ u)
    b = np.abs(rel[:, :2] @ v)
    z = rel[:, 2]
    hand = (a < 0.108) & (b < 0.038) & (z > 0.025) & (z < zcol)
    fing = (a > opening / 2 - 0.004) & (a < opening / 2 + 0.02) & (b < 0.016) & (z > -0.017) & (z < zcol)
    gap = (a < opening / 2 - 0.004) & (b < 0.016) & (z > -0.017) & (z < 0.03)
    return int(hand.sum() + fing.sum() + gap.sum())


def handle_grasp(geo, name, P):
    """Pinch a mug's handle bar (closing across the bar): the hand then stays outside the mug's footprint,
    which is what lets a mug go into a box with a roof (microwave) by hand from the outside."""
    lo, hi = P.min(0), P.max(0)
    top = P[P[:, 2] > hi[2] - 0.012]
    c = top[:, :2].mean(0)
    Rr = np.percentile(np.linalg.norm(top[:, :2] - c, axis=1), 60)
    rall = np.linalg.norm(P[:, :2] - c, axis=1)
    H = P[rall > Rr + 0.02]
    if len(H) < 4:
        return None
    hdir = H[:, :2].mean(0) - c
    hdir /= np.linalg.norm(hdir) + 1e-9
    rh = (H[:, :2] - c) @ hdir
    bar = H[rh > rh.max() - 0.012]
    bc = bar[:, :2].mean(0)
    zlo, zhi = bar[:, 2].min(), bar[:, 2].max()
    if zhi - zlo < 0.02:
        return None
    zg = max((zlo + zhi) / 2, lo[2] + 0.022)
    yaw = float(np.arctan2(-hdir[0], hdir[1]))           # closing axis across the bar (tangential)
    return dict(p=np.array([bc[0], bc[1], zg]), yaw=yaw, kind="mug-handle", top=hi[2], bottom=lo[2], hdir=hdir)


def plan_grasp(geo, name, arm=None, insert_side=None, avoid=()):
    """Top-down grasp for an object: returns dict(p=grip site target, yaw, kind, approach)."""
    kind = geo.kind(name)
    P = cloud(geo, name)
    lo, hi = P.min(0), P.max(0)
    h = hi[2] - lo[2]
    body = geo.d.xpos[geo.E.obj_body_id[name]].copy()
    low = kind.lower()
    if insert_side is not None and "mug" in low:
        hg = handle_grasp(geo, name, P)
        if hg is not None:
            return hg
    if insert_side is not None and any(k in low for k in ("mug", "bowl", "ramekin")):
        # going into a box with a roof: grasp the wall deep down, on a side across the way in, so the hand stays low and narrow
        c = body[:2].copy()
        top = P[P[:, 2] > hi[2] - 0.012]
        R = np.percentile(np.linalg.norm(top[:, :2] - c, axis=1), 60)
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else np.zeros(2)
        # grip the wall that faces the way in (closing axis along the way in keeps the hand narrow across it);
        # turn away from the handle when it sits there
        a0 = np.arctan2(insert_side[1], insert_side[0])
        u = np.asarray(insert_side, float)
        for da in (0, 0.5, -0.5, 1.0, -1.0, 1.5, -1.5):
            cand = np.array([np.cos(a0 + da), np.sin(a0 + da)])
            if not np.any(hdir) or float(cand @ hdir) < 0.35:
                u = cand
                break
        g = c + u * (R - 0.004)
        zg = max(hi[2] - 0.016, lo[2] + 0.025)
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim-deep", top=hi[2], bottom=lo[2])
    # hollow round things: grasp the rim wall
    base_xy = np.asarray(geo.E.robots[0].base_pos[:2], float)
    if any(k in low for k in ("bowl", "mug", "ramekin", "plate", "basket")):
        S = scene_cloud(geo, exclude=(name,))
        c = body[:2].copy()
        top = P[P[:, 2] > hi[2] - 0.012]
        rr = np.linalg.norm(top[:, :2] - c, axis=1)
        R = np.percentile(rr, 60) if len(rr) else (hi[0] - lo[0]) / 2
        # handle direction (mugs): where the footprint sticks out farthest
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2] - c
        hdir = far / (np.linalg.norm(far) + 1e-9) if rall.max() > R + 0.015 else None
        best, bscore = None, -1e9
        for ang in np.linspace(0, 2 * np.pi, 24, endpoint=False):
            u = np.array([np.cos(ang), np.sin(ang)])
            score = 2.0 * float(u @ ROBOT_SIDE)                     # prefer the side facing the arm
            gb = np.linalg.norm(c + u * R - base_xy)
            if gb < 0.43:                                           # ...unless that is cramped against the arm's base
                score -= (0.43 - gb) * 60.0
            if hdir is not None:
                score -= 3.0 * max(0.0, float(u @ hdir)) ** 2 * 3   # stay away from a handle
            g = c + u * R
            # free space around the outer finger
            others = geo.surface_z(g + u * 0.02, 0.025, exclude=(name,), zmax=hi[2] + 0.05)
            if others is not None and others > lo[2] + 0.01:
                score -= 4.0
            # nothing above the gripper (the hand comes straight down)
            if overhead(geo, g, hi[2] - 0.02, exclude=(name,)):
                score -= 20.0
            nh = gripper_hits(S, np.array([g[0], g[1], hi[2] - 0.012]), ang)
            if nh:
                score -= 12.0 + min(nh, 40) * 0.1
            for av in avoid:                                         # the arm could not get there last time
                if np.cos(ang - av) > 0.5:
                    score -= 30.0
            if score > bscore:
                best, bscore = u, score
        u = best
        wall = 0.004 if "plate" not in low else 0.008
        g = c + u * (R - wall)
        zg = hi[2] - (0.012 if "plate" not in low else 0.006)
        if "plate" in low:
            zg = max(zg, lo[2] + 0.012)
        return dict(p=np.array([g[0], g[1], zg]), yaw=float(np.arctan2(u[1], u[0])), kind="rim", top=hi[2], bottom=lo[2])
    if "frypan" in low:
        c = body[:2]
        rall = np.linalg.norm(P[:, :2] - c, axis=1)
        far = P[np.argmax(rall), :2]
        hv = (far - c) / np.linalg.norm(far - c)
        L = rall.max()
        S = scene_cloud(geo, exclude=(name,))
        n = np.array([-hv[1], hv[0]])
        best = None
        for k, back in enumerate((0.05, 0.035, 0.065, 0.08)):
            g = c + hv * (L - back)
            near = P[np.linalg.norm(P[:, :2] - g, axis=1) < 0.03]
            zg = near[:, 2].max() - 0.008 if len(near) else hi[2] - 0.01
            for j, dy in enumerate((0.0, 0.3, -0.3, 0.6, -0.6)):
                yaw = float(np.arctan2(n[1], n[0])) + dy
                nh = gripper_hits(S, np.array([g[0], g[1], zg]), yaw)
                key = (nh > 0, nh, k + j)
                if best is None or key < best[0]:
                    best = (key, g, zg, yaw)
        _, g, zg, yaw = best
        return dict(p=np.array([g[0], g[1], zg]), yaw=yaw, kind="handle", top=hi[2], bottom=lo[2])
    # compact things (boxes, cans, bottles, cartons, books, moka pots): pinch across the thinnest direction
    P = geo.dense(name, 0.005)           # widths need closely spaced surface points (corner samples alone mislead)
    c = (lo[:2] + hi[:2]) / 2
    if "moka" in low:
        # the pot body, not the handle: center of the densest part of the footprint
        mid = P[(P[:, 2] > lo[2] + 0.3 * h) & (P[:, 2] < lo[2] + 0.7 * h)]
        c = np.median(mid[:, :2], axis=0)
    exy = sorted([np.ptp(P[:, 0]), np.ptp(P[:, 1])])
    thin, wide = exy[0], exy[1]
    if h > 0.09 and thin < 0.35 * h and wide > 2.5 * thin and "bottle" not in low and "moka" not in low:
        # tall and thin (a book on its edge): a high pinch tips it over before the second finger arrives
        cands_z = [lo[2] + 0.4 * h, lo[2] + 0.5 * h, hi[2] - 0.045]
    elif h > 0.09:
        cands_z = [hi[2] - 0.03, hi[2] - 0.045, hi[2] - 0.06, lo[2] + 0.5 * h]
    elif h > 0.04:
        cands_z = [hi[2] - min(0.022, h / 2), lo[2] + 0.5 * h]
    else:
        cands_z = [max(lo[2] + h / 2, lo[2] + 0.011)]
    S = scene_cloud(geo, exclude=(name,))
    cands = []
    angs = list(np.linspace(0, np.pi, 24, endpoint=False))
    for bc, bR, bs in geo.boxes(name):                   # the object's own face directions, exactly
        for col in (0, 1):
            v = bR[:2, col]
            if np.linalg.norm(v) > 0.7:
                angs.append(float(np.arctan2(v[1], v[0]) % np.pi))
    for zi, zg in enumerate(cands_z):
        w0 = {}
        for ang in angs:
            n = np.array([np.cos(ang), np.sin(ang)])
            w, _ = pinch_width(P, c, n, zg - 0.006, zg + 0.014)
            w0[ang] = w if w is not None else 9.0
        wmin = min(w0.values())
        for ang in angs:
            if w0[ang] > 0.068 or w0[ang] > wmin * 1.15 + 0.002:
                continue                                         # only axes square to the object's faces
            n = np.array([np.cos(ang), np.sin(ang)])
            tv = np.array([-n[1], n[0]])
            span = (P[:, :2] - c) @ tv
            for sh in (0.0, 0.015, -0.015, 0.025, -0.025, 0.035, -0.035):   # also off-centre, for tight spots
                if sh and (sh > span.max() - 0.009 or sh < span.min() + 0.009):
                    continue
                c2 = c + tv * sh
                w, off = pinch_width(P, c2, n, zg - 0.006, zg + 0.014)
                if w is None or w > 0.068 or w < 0.85 * w0[ang]:
                    continue
                cc = c2 + n * off
                nh = gripper_hits(S, np.array([cc[0], cc[1], zg]), ang, opening=min(0.08, w + 0.024))
                cands.append((w, ang, zg, cc, nh, zi, abs(sh)))
    if not cands:
        return dict(p=np.array([c[0], c[1], hi[2] - 0.02]), yaw=0.0, kind="pinch", top=hi[2], bottom=lo[2], width=None)
    # the body's own thickness at each height (thin necks and caps make poor grasps)
    wz = {}
    for w, ang, zg, cc, nh, zi, sh in cands:
        wz[zi] = min(wz.get(zi, 9), w)
    Wb = max(wz.values())
    def score(cd):
        w, ang, zg, cc, nh, zi, sh = cd
        sc = -100.0 * (nh > 0) - 0.3 * min(nh, 50)
        if Wb > 0.03 and wz[zi] < 0.55 * Wb:
            sc -= 20.0
        sc -= 2.0 * zi + 40.0 * (w - wz[zi]) + 30.0 * sh
        return sc
    w, ang, zg, cc, nh, zi, sh = max(cands, key=score)
    return dict(p=np.array([cc[0], cc[1], zg]), yaw=float(ang), kind="pinch", top=hi[2], bottom=lo[2], width=float(w))


# ---------------------------------------------------------------- skills
class Skills:
    TRANSIT_MAX_Z_ABOVE_BASE = 0.62

    def __init__(self, env, max_steps, log=None):
        self.env = env
        self.arm = Arm(env, max_steps, log)
        self.geo = Geo(env)
        self.E = env.env
        self.held = None
        self.log = log or (lambda *a: None)
        self.base_z = float(self.E.robots[0].base_pos[2])

    # -------- helpers
    def held_info(self):
        if not self.held:
            return None
        name = self.held["name"]
        P = cloud(self.geo, name, 3)
        gp = self.arm.pos()
        body = self.arm.body(name)
        return dict(off=body[:2] - gp[:2], bottom=P[:, 2].min() - gp[2], top=P[:, 2].max() - gp[2],
                    radius=float(np.max(np.linalg.norm(P[:, :2] - gp[:2], axis=1))), body_dz=body[2] - P[:, 2].min())

    def obstacle_top(self, a, b, width, exclude):
        """Highest scene point in the corridor between xy a and xy b."""
        exclude = set(exclude) | ({self.held["name"]} if self.held else set())
        best = None
        ab = b - a
        L = np.linalg.norm(ab) + 1e-9
        for n in self.geo.names:
            if n in exclude:
                continue
            P = self.geo.points(n)
            q = P[:, :2] - a
            tt = np.clip(q @ ab / L ** 2, 0, 1)
            dist = np.linalg.norm(q - np.outer(tt, ab), axis=1)
            sel = dist < width
            if np.any(sel):
                z = P[sel, 2].max()
                best = z if best is None else max(best, z)
        return best if best is not None else self.base_z

    def transit(self, xy, z_end, yaw, exclude=(), clearance=0.035):
        arm = self.arm
        cur = arm.pos()
        hi = self.held_info()
        hang = -hi["bottom"] if hi else 0.012
        width = (hi["radius"] if hi else 0.04) + 0.03
        top = self.obstacle_top(cur[:2], np.asarray(xy), width, exclude)
        z_safe = max(top + hang + clearance, z_end, cur[2])
        z_safe = min(z_safe, self.base_z + self.TRANSIT_MAX_Z_ABOVE_BASE)
        if z_safe > cur[2] + 0.01:
            arm.goto([cur[0], cur[1], z_safe], yaw=yaw, tol=0.02, max_n=40, rtol=0.15)
        arm.goto([xy[0], xy[1], z_safe], yaw=yaw, tol=0.025, max_n=60, rtol=0.12)
        arm.goto([xy[0], xy[1], z_end], yaw=yaw, tol=0.012, max_n=50, rtol=0.06)   # callers finish precisely

    # -------- pick
    def pick(self, name, tries=2, insert_side=None):
        arm, geo = self.arm, self.geo
        if self.held and self.held["name"] == name:
            return
        if self.held:
            raise SkillError(f"already holding {self.held['name']}")
        blocked = []
        for attempt in range(tries):
            g = plan_grasp(geo, name, insert_side=insert_side, avoid=blocked)
            p = g["p"].copy()
            if attempt == 1 and not blocked:
                p[2] -= 0.008
            yaw = arm.best_yaw(g["yaw"], at=p[:2])
            if arm.grip > 0 or arm.opening() < 0.07:
                arm.set_grip(False, 5)
            want = None
            if g.get("kind") == "pinch" and g.get("width"):
                want = min(0.08, g["width"] + 0.024)              # fingers no wider than needed near neighbours
            elif g.get("kind") in ("rim",):
                want = 0.05                                       # a thin wall: no need to open fully
            if want is not None and g.get("kind") == "pinch":
                arm.set_opening(want)                         # narrow the fingers before going down among neighbours
            self.transit(p[:2], p[2] + 0.05, yaw, exclude=(name,))
            arm.goto(p, yaw=yaw, tol=0.004, max_n=40, vmax=0.6, settle=2, open_to=want)
            if g.get("kind") == "pinch" and 0.003 < np.linalg.norm(arm.pos()[:2] - p[:2]) < 0.012:
                arm.goto(p, yaw=yaw, tol=0.0025, max_n=10, vmax=0.25, open_to=want)   # centre before closing
            if np.linalg.norm(arm.pos() - p) > 0.012 and self.arm_contact():
                # the arm itself (not the hand) is pressing on something: come back up and try another side
                self.log(f"  grasp of {name}: arm blocked {np.linalg.norm(arm.pos() - p):.3f} m short, trying another side")
                blocked.append(float(g["yaw"]) if g.get("kind") == "rim" else float(g["yaw"]))
                cur = arm.pos()
                arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)
                continue
            arm.set_grip(True, 10, early=g.get("width") if g.get("kind") == "pinch" else None)
            z0 = arm.body(name)[2]
            cur = arm.pos()
            flat = "plate" in geo.kind(name).lower()
            lift = 0.10 if flat else 0.045
            arm.goto([cur[0], cur[1], cur[2] + lift], yaw=yaw, tol=0.01, max_n=25, vmax=0.6 if not flat else 0.4)
            need = 0.012 if flat else (0.017 if g.get("kind") == "rim" else 0.025)  # held by the rim, a bowl tilts a little
            if arm.body(name)[2] - z0 > need and arm.opening() > 0.0015:
                self.held = dict(name=name, yaw=yaw, grasp=g)
                return
            self.log(f"  grasp of {name} failed (try {attempt + 1}): rise {arm.body(name)[2] - z0:.3f} opening {arm.opening():.3f}")
            arm.set_grip(False, 6)
        raise SkillError(f"could not grasp {name}")

    def arm_contact(self):
        m, d = self.arm.m, self.arm.d
        for k in range(d.ncon):
            c = d.contact[k]
            b1 = m.body(m.geom_bodyid[c.geom1]).name
            b2 = m.body(m.geom_bodyid[c.geom2]).name
            if (b1.startswith("robot0_") or b2.startswith("robot0_")) and not (b1.startswith("robot0_") and b2.startswith("robot0_")):
                return True
        return False

    # -------- place
    def free_spot(self, center, half, surf, exclude, walls=None):
        """A spot for the held object's origin inside a box (center, half sizes) clear of what already stands there
        (and, for a container, of its walls)."""
        geo = self.geo
        hname = self.held["name"]
        H = cloud(geo, hname, 3)
        hb = self.arm.body(hname)
        foot = H[:, :2] - hb[:2]
        others = [geo.points(n) for n in self.E.objects_dict if n not in exclude and n != hname]
        hh = float(np.ptp(H[:, 2]))
        others = [P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.25)] for P in others]
        if walls is not None:          # fixtures only matter up to the held object's own height
            others.append(walls[(walls[:, 2] > surf + 0.004) & (walls[:, 2] < surf + hh + 0.02)])
        others = [P for P in others if len(P)]
        if not others:
            return center
        O = np.concatenate(others)[:, :2]
        O = O[np.all(np.abs(O - center) < half + 0.15, axis=1)]
        if not len(O):
            return center
        best, bkey = center, None
        tree = cKDTree(O)
        fs = foot[:: max(1, len(foot) // 400)]
        for dx in np.linspace(-half[0], half[0], 9):
            for dy in np.linspace(-half[1], half[1], 9):
                c = center + np.array([dx, dy])
                F = fs + c
                clear = float(np.min(tree.query(F, k=1)[0]))
                key = (clear > 0.012, -np.linalg.norm([dx, dy]) if clear > 0.012 else clear)
                if bkey is None or key > bkey:
                    best, bkey = c, key
        return best

    def enclosure(self, target):
        """For a place with a roof (microwave): the open side direction (xy), else None."""
        so = self.E.object_sites_dict.get(target)
        parent = getattr(so, "parent_name", None)
        if not parent or parent not in self.geo.names:
            return None
        pos, mat, tsize, size = self.geo.site(target)
        P = cloud(self.geo, parent, 9)
        inbox = np.all(np.abs(P[:, :2] - pos[:2]) < tsize[:2] * 0.8, axis=1)
        roof = P[inbox & (P[:, 2] > pos[2] + tsize[2] - 0.02)]
        if not len(roof) or "drawer" in target or target.endswith(("top_region", "middle_region", "bottom_region")):
            return None
        best, bcount = None, None
        for d in (np.array([1.0, 0]), np.array([-1.0, 0]), np.array([0, 1.0]), np.array([0, -1.0])):
            ax = 0 if d[0] else 1
            slab_c = pos[:2] + d * (tsize[ax] + 0.03)
            sel = np.all(np.abs(P[:, :2] - slab_c) < np.where(np.arange(2) == ax, 0.03, tsize[:2] * 0.7), axis=1) & (np.abs(P[:, 2] - pos[2]) < tsize[2] * 0.6)
            cnt = int(np.sum(sel))
            if bcount is None or cnt < bcount:
                best, bcount = d, cnt
        return best

    def target_spot(self, target, mode, slot=None):
        """xy where the held object's body origin should go, and the surface height under it."""
        geo = self.geo
        hname = self.held["name"]
        if target in self.E.object_sites_dict and slot is not None and slot[1] > 1 and mode == "on":
            pos, mat, tsize, size = geo.site(target)
            j, n = slot
            H = cloud(geo, hname, 3)
            ext = np.ptp(H[:, :2], axis=0)
            ax = int(np.argmin(ext))                          # line the objects up along their narrow side
            narrow = float(np.min(ext))
            a = max(min(tsize[ax] - 0.012, (narrow + 0.012) * (n - 1) / 2 / max(n - 1, 1)), 0.0)  # side by side, a gap between
            xy = pos[:2].copy()
            xy[ax] += np.linspace(-a, a, n)[j]
            surf = geo.surface_z(xy, 0.03, exclude=(hname,))
            return xy, (surf if surf is not None else pos[2]), pos, tsize
        if target in self.E.object_sites_dict:
            pos, mat, tsize, size = geo.site(target)
            xy = pos[:2].copy()
            if mode == "in":
                floor = pos[2] - tsize[2]
                surf = geo.surface_z(xy, 0.03, exclude=(hname,), zmax=pos[2] + tsize[2] - 0.01)
                surf = max(floor, surf if surf is not None else floor)
                par = getattr(self.E.object_sites_dict.get(target), "parent_name", None)
                walls = geo.dense(par, 0.012) if par in geo.names else None
                if walls is not None:
                    walls = walls[np.all(np.abs(walls[:, :2] - pos[:2]) < tsize[:2] + 0.06, axis=1)]
                xy = self.free_spot(xy, np.maximum(tsize[:2] - 0.02, 0.0), surf, exclude=(), walls=walls)
                return xy, surf, pos, tsize
            # the surface is the place's own owner (a stove's top, the table), not whatever stands next to it
            par = getattr(self.E.object_sites_dict.get(target), "parent_name", None)
            owners = [par] if par in geo.names else [n for n in geo.names if "table" in n.lower()]
            others_ex = tuple(n for n in geo.names if n not in owners) + (hname,)
            surf = geo.surface_z(xy, 0.03, exclude=others_ex) if owners else None
            if surf is None:
                surf = geo.surface_z(xy, 0.03, exclude=(hname,))
            surf = surf if surf is not None else pos[2]
            fx = [geo.dense(n, 0.012) for n in self.E.fixtures_dict if n not in owners and n in geo.names]
            walls = np.concatenate(fx) if fx else None
            if walls is not None:
                walls = walls[np.all(np.abs(walls[:, :2] - pos[:2]) < tsize[:2] + 0.15, axis=1)]
            xy = self.free_spot(xy, np.maximum(tsize[:2] - 0.012, 0.0), surf, exclude=(), walls=walls)
            return xy, surf, pos, tsize
        if target in self.E.objects_dict or target in self.E.fixtures_dict:
            body = self.arm.body(target)
            P = cloud(geo, target, 3)
            xy = body[:2].copy()
            near = P[np.linalg.norm(P[:, :2] - xy, axis=1) < 0.025]
            surf = near[:, 2].max() if len(near) else P[:, 2].max()
            return xy, surf, None, None
        raise SkillError(f"unknown target {target}")

    def turn_held(self, delta):
        """Turn the hand (and what it holds) about the vertical by delta, in place and high enough to swing
        freely, going round whichever way keeps the wrist joint inside its range."""
        arm = self.arm
        q7 = float(arm.d.qpos[self.E.robots[0]._ref_joint_pos_indexes[6]])
        alts = [delta, delta - np.sign(delta) * 2 * np.pi]
        rot = min(alts, key=lambda r: (abs(q7 - r) > arm.Q7_LIM, abs(r)))
        cur = arm.pos()
        hi = self.held_info()
        top = self.obstacle_top(cur[:2] - hi["radius"], cur[:2] + hi["radius"], hi["radius"] + 0.03, exclude=()) if hi else None
        z = max(cur[2], (top if top is not None else cur[2]) + (-hi["bottom"] if hi else 0) + 0.03)
        z = min(z, self.base_z + self.TRANSIT_MAX_Z_ABOVE_BASE)
        if z > cur[2] + 0.01:
            arm.goto([cur[0], cur[1], z], yaw=arm.yaw(), tol=0.02, max_n=30)
        n = int(np.ceil(abs(rot) / 0.9))
        y0 = arm.yaw()
        p = arm.pos()
        for k in range(1, n + 1):
            arm.goto(p, yaw=y0 + rot * k / n, tol=0.02, rtol=0.08 if k == n else 0.25, max_n=25)
        if self.held:
            self.held["yaw"] = arm.yaw()

    def insert(self, target, side):
        """Slide the held object into an enclosed place (microwave) through its open side and let go there.
        The held object is turned so the hand trails behind it, and the hand is kept clear of the box."""
        arm, geo = self.arm, self.geo
        name = self.held["name"]
        pos, mat, tsize, size = geo.site(target)
        floor = pos[2] - tsize[2]
        surf = geo.surface_z(pos[:2], 0.03, exclude=(name,), zmax=pos[2] + tsize[2] - 0.01)
        surf = max(floor, surf if surf is not None else floor)
        hi = self.held_info()
        side = np.asarray(side, float)
        din = -side
        ax = 0 if side[0] else 1
        lat = 1 - ax
        off = hi["off"]
        delta = np.arctan2(din[1], din[0]) - np.arctan2(off[1], off[0])
        delta = (delta + np.pi) % (2 * np.pi) - np.pi
        yaw = arm.yaw() + delta
        cd, sd = np.cos(delta), np.sin(delta)
        Rz = np.array([[cd, -sd], [sd, cd]])
        off2 = Rz @ off
        H = cloud(geo, name, 3)
        gp = arm.pos()
        foot = (H[:, :2] - gp[:2]) @ Rz.T                     # held footprint around the grip point after the turn
        hb_rel, ht_rel = hi["bottom"], hi["top"]
        S = scene_cloud(geo, exclude=(name,))
        S = S[np.linalg.norm(S[:, :2] - pos[:2], axis=1) < 0.55]
        # carry height: a little above the floor (a mug held by its handle sags a few mm), but under the roof
        inside = S[np.all(np.abs(S[:, :2] - pos[:2]) < 0.035, axis=1) & (S[:, 2] > surf + 0.01)]
        ceil = float(inside[:, 2].min()) if len(inside) else surf + 1.0
        room = ceil - surf - (ht_rel - hb_rel)
        clear = float(np.clip(room / 2, 0.004, 0.02))
        z = surf + clear - hb_rel
        self.log(f"  insert: floor {surf:.3f} roof {ceil:.3f} object {ht_rel - hb_rel:.3f} tall, carry {clear * 1000:.0f} mm up")
        u = np.array([np.cos(yaw), np.sin(yaw)])
        v = np.array([-u[1], u[0]])
        lv = np.array([-din[1], din[0]])
        Fd, Fl = foot @ din, foot @ lv
        vols = [  # (points, axis1, centre1, half1, axis2, centre2, half2) relative to the grip point
            (S[(S[:, 2] > z + 0.025) & (S[:, 2] < z + 0.13)], u, 0.0, 0.108, v, 0.0, 0.036),        # hand
            (S[(S[:, 2] > z - 0.016) & (S[:, 2] < z + 0.03)], u, 0.0, 0.056, v, 0.0, 0.014),        # fingers
            (S[(S[:, 2] > z + hb_rel + 0.003) & (S[:, 2] < z + ht_rel + 0.005)], din,
             (Fd.max() + Fd.min()) / 2, (Fd.max() - Fd.min()) / 2 + 0.006,
             lv, (Fl.max() + Fl.min()) / 2, (Fl.max() - Fl.min()) / 2 + 0.006),                    # held object
        ]
        front = float(pos @ np.append(din, 0)) - tsize[ax]                         # region box entry face (depth)
        def first_hit(bxy, t0):
            """Depth t (grip point = bxy + din * t) of the first contact when sliding in from t0."""
            tc = np.inf
            for Pv, a1, c1, h1, a2, c2, h2 in vols:
                if not len(Pv):
                    continue
                r = Pv[:, :2] - bxy
                lo = np.full(len(Pv), -np.inf)
                hi_ = np.full(len(Pv), np.inf)
                for axv, cc, hh in ((a1, c1, h1), (a2, c2, h2)):
                    av = r @ axv - cc
                    sv = float(din @ axv)
                    if abs(sv) < 1e-9:
                        bad = np.abs(av) >= hh
                        lo[bad], hi_[bad] = np.inf, -np.inf
                    else:
                        t1, t2 = (av - hh) / sv, (av + hh) / sv
                        lo = np.maximum(lo, np.minimum(t1, t2))
                        hi_ = np.minimum(hi_, np.maximum(t1, t2))
                live = (hi_ > lo) & (hi_ > t0)
                if np.any(live):
                    tc = min(tc, float(np.min(np.maximum(lo[live], t0))))
            return tc
        best = None
        for dl in np.arange(-0.12, 0.1201, 0.01):
            bxy = np.zeros(2)
            bxy[lat] = pos[lat] + dl
            t0 = front - float(Fd.max()) - 0.05                  # object (and hand behind it) just outside
            tc = first_hit(bxy, t0)
            if tc <= t0 + 0.01:
                continue
            tmax = min(tc - 0.004, front + 0.5)
            dep = bxy + din * tmax
            o = dep + off2
            o_depth = float(o @ din)
            ok = (o_depth > front + 0.004) and abs(o[lat] - pos[lat]) < tsize[lat] - 0.004
            # not deeper than needed: aim the origin ~3 cm past the entry face when there is room
            want = front + 0.03 - float(off2 @ din)
            if ok and tmax > want:
                dep = bxy + din * max(want, t0)
                o = dep + off2
                o_depth = float(o @ din)
            key = (ok, min(o_depth - front, 0.03) - 0.15 * abs(dl))
            if best is None or key > best[0]:
                best = (key, dep, o)
        if best is None:
            raise SkillError(f"no way into {target}")
        (ok, _), eg, o = best
        self.log(f"  insert {name}: hand to {np.round(eg, 3)}, object origin {np.round(o, 3)} (inside={ok}), turn {np.degrees(delta):.0f} deg")
        if abs(delta) > 0.3:
            self.turn_held(delta)
        stage = eg - din * 0.14
        self.transit(stage, z, yaw, exclude=(target,))
        arm.goto([stage[0], stage[1], z], yaw=yaw, tol=0.005, max_n=20, vmax=0.4)
        arm.goto([eg[0], eg[1], z], yaw=yaw, tol=0.004, max_n=60, vmax=0.4)
        arm.goto([eg[0], eg[1], z - clear + 0.004], yaw=yaw, tol=0.004, max_n=12, vmax=0.3)
        arm.set_grip(False, 7)
        self.held = None
        cur = arm.pos()
        out = cur[:2] - din * 0.14
        arm.goto([out[0], out[1], cur[2]], yaw=yaw, tol=0.012, max_n=30, vmax=0.5)
        # not far enough in (short handle, tall object)? push it the rest of the way with the end of the hand,
        # held low enough to pass under the roof
        o_depth = float(arm.body(name)[:2] @ din)
        Hc = cloud(geo, name, 3)
        rear = float(np.min(Hc[:, :2] @ din))
        # the box's own entry face (a door has to close in front of everything)
        par = getattr(self.E.object_sites_dict.get(target), "parent_name", None)
        face = None
        if par in geo.names:
            Pp = geo.dense(par)
            sel = (np.abs(Pp[:, :2] @ lv - float(pos[:2] @ lv)) < tsize[lat]) & (Pp[:, 2] > surf - 0.01) & (Pp[:, 2] < ceil + 0.03)
            if np.any(sel):
                face = float(np.min(Pp[sel, :2] @ din))
        need = front + 0.012 - o_depth
        if face is not None:
            need = max(need, face + 0.01 - rear)
        if need > 0:
            latc = float(np.mean(Hc[:, :2] @ lv))
            zp = surf + 0.016
            if ceil - (zp + 0.123) > 0.002:
                yawp = arm.best_yaw(np.arctan2(din[1], din[0]))
                e0 = din * (rear - 0.03 - 0.104) + lv * latc
                self.log(f"  pushing {name} {need * 100:.1f} cm further in")
                arm.set_grip(True, 3)
                cur = arm.pos()
                arm.goto([e0[0], e0[1], max(cur[2], zp + 0.06)], yaw=yawp, tol=0.01, max_n=30, rtol=0.1)
                arm.goto([e0[0], e0[1], zp], yaw=yawp, tol=0.005, max_n=25)
                e1 = e0 + din * (0.03 + need + 0.008)
                arm.goto([e1[0], e1[1], zp], yaw=yawp, tol=0.004, max_n=40, vmax=0.3)
                arm.goto([e0[0], e0[1], zp], yaw=yawp, tol=0.01, max_n=25)
                arm.set_grip(False, 3)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=arm.yaw(), tol=0.015, max_n=20)
        return name

    def drawer_sweep(self, target):
        """Points of a drawer once fully opened (None for anything that is not a drawer)."""
        try:
            J = self.joint_of(target)
        except Exception:
            return None
        if J["type"] != 2:
            return None
        P = self.moving_points(J)
        dopen = -J["axis"]
        return P + dopen * max(0.0, 0.16 + self.qpos(J))

    def under_sweep(self, name, target, margin=0.035):
        """True when an object sits where the opened drawer will hang over it (it could not be grasped then)."""
        S = self.drawer_sweep(target)
        if S is None:
            return False
        O = cloud(self.geo, name, 3)
        if O[:, 2].max() > S[:, 2].min() + 0.01:
            return False                      # not below the drawer: opening would push it, not cover it
        lo, hi = S[:, :2].min(0) - margin, S[:, :2].max(0) + margin
        return bool(np.any(np.all((O[:, :2] > lo) & (O[:, :2] < hi), axis=1)))

    def clear_sweep(self, name, target, margin=0.03):
        """Push an object out of the footprint a drawer will cover once open (cheaper than pick + place)."""
        arm, geo = self.arm, self.geo
        S = self.drawer_sweep(target)
        lo, hi = S[:, :2].min(0) - margin, S[:, :2].max(0) + margin
        O = cloud(geo, name, 3)
        b = arm.body(name)[:2]
        others = [geo.points(n) for n in geo.names if n != name]
        z0 = O[:, 2].min()
        others = [P[(P[:, 2] > z0 + 0.004) & (P[:, 2] < z0 + 0.12)][:, :2] for P in others]
        Oth = np.concatenate([P for P in others if len(P)] + [np.zeros((0, 2))])
        best = None
        for a in np.linspace(0, 2 * np.pi, 16, endpoint=False):
            v = np.array([np.cos(a), np.sin(a)])
            for dist in np.arange(0.02, 0.20, 0.01):
                F = O[:, :2] + v * dist
                if np.any(np.all((F > lo) & (F < hi), axis=1)):
                    continue
                c = b + v * dist
                if not (-0.33 < c[0] < 0.22 and abs(c[1]) < 0.32):
                    break
                # path and final spot clear of other things (the drawer's own body excluded)
                Oth2 = Oth[~np.all((Oth > lo) & (Oth < hi), axis=1)] if len(Oth) else Oth
                dmin = np.min(np.linalg.norm(Oth2[:, None] - F[None], axis=2)) if len(Oth2) else 1.0
                if dmin < 0.02:
                    break
                # room behind the object for the hand
                rad = float(np.max((O[:, :2] - b) @ -v))
                st = b - v * (rad + 0.035)
                if np.all((st > lo + margin) & (st < hi - margin)):
                    break
                key = dist + 0.03 * float(v @ np.array([1.0, 0.0]))      # prefer pushing toward the arm's base... slightly
                if best is None or key < best[0]:
                    best = (key, v, dist + 0.015)
                break
        if best is None:
            return self.set_aside(name, S)
        _, v, dist = best
        self.log(f"  pushing {name} {dist:.2f} m along {np.round(v, 2)} out of {target}'s way")
        P = O
        rad = float(np.max((P[:, :2] - b) @ -v))
        start = b - v * (rad + 0.02)
        z = P[:, 2].min() + 0.012
        yaw = arm.best_yaw(np.arctan2(v[1], v[0]) + np.pi / 2)      # hand's thin side faces the push
        arm.set_grip(True, 3)
        self.transit(start, z + 0.05, yaw, exclude=(name,))
        arm.goto([start[0], start[1], z], yaw=yaw, tol=0.006, max_n=30, vmax=0.6)
        end = start + v * dist
        arm.goto([end[0], end[1], z], yaw=yaw, tol=0.005, max_n=40, vmax=0.4)
        cur = arm.pos()
        arm.goto([cur[0] - v[0] * 0.02, cur[1] - v[1] * 0.02, cur[2] + 0.07], yaw=yaw, tol=0.02, max_n=15)
        arm.set_grip(False, 3)

    def drag_aside(self, name, avoid):
        """Cheaper than lifting: grip the object, slide it along the table to the nearest free spot clear of
        `avoid` (where a drawer will open), let go. Falls back to set_aside if the slide is not possible."""
        geo, arm = self.geo, self.arm
        H = geo.dense(name, 0.008)
        hb = arm.body(name)
        foot = H[:, :2] - hb[:2]
        surf = float(H[:, 2].min())
        A = avoid[:, :2]
        def band(P):
            return P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.3)][:, :2]
        O = [band(geo.dense(n, 0.01)) for n in geo.names if n != name]
        O = np.concatenate([P for P in O if len(P)] + [np.zeros((0, 2))])
        tO = cKDTree(O) if len(O) else None
        tA = cKDTree(A) if len(A) else None
        fs = foot[:: max(1, len(foot) // 250)]
        best = None
        for r in np.arange(0.04, 0.26, 0.015):
            for a in np.linspace(0, 2 * np.pi, 32, endpoint=False):
                v = np.array([np.cos(a), np.sin(a)])
                c = hb[:2] + r * v
                if not (-0.32 < c[0] < 0.22 and abs(c[1]) < 0.30):
                    continue
                dA = float(np.min(tA.query(fs + c)[0])) if tA else 1.0
                if dA < 0.035:
                    continue
                # the whole slide must be clear of everything else
                okp = True
                for f in np.linspace(0.25, 1.0, 4):
                    if tO is not None and float(np.min(tO.query(fs + hb[:2] + v * r * f)[0])) < 0.012:
                        okp = False
                        break
                if okp:
                    best = (r, v, c)
                    break
            if best:
                break
        if best is None:
            self.log(f"  no clear slide for {name}: lifting it aside")
            return self.set_aside(name, avoid)
        r, v, c = best
        self.log(f"  sliding {name} {r * 100:.0f} cm along {np.round(v, 2)} out of the drawer's way")
        g = plan_grasp(geo, name)
        p = g["p"].copy()
        yaw = arm.best_yaw(g["yaw"], at=p[:2])
        if arm.grip > 0 or arm.opening() < 0.07:
            arm.set_grip(False, 5)
        self.transit(p[:2], p[2] + 0.05, yaw, exclude=(name,))
        arm.goto(p, yaw=yaw, tol=0.004, max_n=40, vmax=0.6, settle=1, open_to=0.05 if g.get("kind") == "rim" else None)
        arm.set_grip(True, 10)
        if arm.opening() < 0.0015:
            self.log("  slide grip failed, lifting instead")
            arm.set_grip(False, 5)
            return self.set_aside(name, avoid)
        cur = arm.pos()
        end = cur[:2] + v * r
        arm.goto([end[0], end[1], cur[2] + 0.004], yaw=yaw, tol=0.006, max_n=40, vmax=0.45)
        arm.set_grip(False, 6)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=15)

    def set_aside(self, name, avoid):
        """Move an object to a nearby free table spot clear of the given points (e.g. where a drawer will open)."""
        geo, arm = self.geo, self.arm
        self.pick(name)
        H = cloud(geo, name, 3)
        hb = arm.body(name)
        foot = H[:, :2] - hb[:2]
        surf = H[:, 2].min() - 0.0                     # it was standing on this surface
        A = avoid[:, :2]
        others = [geo.points(n) for n in self.E.objects_dict if n != name]
        others = [P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.3)][:, :2] for P in others]
        O = np.concatenate([P for P in others if len(P)] + [np.zeros((0, 2))])
        fix = [geo.points(n) for n in geo.names if n not in self.E.objects_dict and n != name]
        fix = [P[(P[:, 2] > surf + 0.004) & (P[:, 2] < surf + 0.3)][:, :2] for P in fix]
        Fx = np.concatenate([P for P in fix if len(P)] + [np.zeros((0, 2))])
        home = self.held["grasp"]["p"][:2] if self.held else hb[:2]
        best, bkey = None, None
        for r in np.arange(0.08, 0.34, 0.02):
            for a in np.linspace(0, 2 * np.pi, 24, endpoint=False):
                c = hb[:2] + r * np.array([np.cos(a), np.sin(a)])
                if not (-0.32 < c[0] < 0.22 and abs(c[1]) < 0.30):
                    continue
                F = foot + c
                dA = np.min(np.linalg.norm(A[:, None] - F[None], axis=2)) if len(A) else 1
                dO = np.min(np.linalg.norm(O[:, None] - F[None], axis=2)) if len(O) else 1
                dF = np.min(np.linalg.norm(Fx[:, None] - F[None], axis=2)) if len(Fx) else 1
                ok = dA > 0.04 and dO > 0.025 and dF > 0.03
                key = (ok, -r)
                if bkey is None or key > bkey:
                    best, bkey = c, key
        self.log(f"  set aside {name} at {np.round(best, 3)} (ok={bkey[0]})")
        hi = self.held_info()
        yaw = self.held["yaw"]
        goal_xy = best - hi["off"]
        z_release = surf + 0.012 - hi["bottom"]
        self.transit(goal_xy, z_release + 0.05, yaw)
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.005, max_n=40, vmax=0.5, settle=2)
        arm.set_grip(False, 7)
        self.held = None
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.08], yaw=yaw, tol=0.012, max_n=25)

    def place_lying(self, target, h, room):
        """An object too tall to stand in a drawer (a bottle): stand it at one end of the drawer, then tip it over
        along the drawer's width so it lies flat and the drawer can shut over it."""
        arm, geo = self.arm, self.geo
        name = self.held["name"]
        J = self.joint_of(target)
        dopen = -J["axis"]
        lat = np.array([-dopen[1], dopen[0]])
        pos, mat, tsize, size = geo.site(target)
        Hc = cloud(geo, name, 3)
        rad = float(np.max(np.linalg.norm(Hc[:, :2] - Hc[:, :2].mean(0), axis=1)))
        half_lat = float(abs(np.array([abs(lat[0]), abs(lat[1])]) @ tsize[:2]))
        end = pos[:2] - lat * max(half_lat - rad - 0.012, 0.0)
        self.log(f"  {name} is {h * 100:.0f} cm tall, the drawer has {room * 100:.0f} cm: standing it at one end to tip it over")
        self.place(target, mode="in", xy_override=end)
        # tip it: push near its top toward the far end of the drawer
        b = arm.body(name)
        top = float(cloud(geo, name, 3)[:, 2].max())
        yaw = arm.best_yaw(np.arctan2(lat[1], lat[0]) + np.pi / 2)
        arm.set_grip(True, 4)
        st = b[:2] - lat * (rad + 0.03)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], max(cur[2], top + 0.05)], yaw=yaw, tol=0.02, max_n=20)
        arm.goto([st[0], st[1], top + 0.05], yaw=yaw, tol=0.01, max_n=30)
        arm.goto([st[0], st[1], top - 0.03], yaw=yaw, tol=0.008, max_n=20)
        en = st + lat * 0.12
        arm.goto([en[0], en[1], top - 0.05], yaw=yaw, tol=0.01, max_n=30, vmax=0.5)
        cur = arm.pos()
        arm.goto([cur[0], cur[1], top + 0.06], yaw=yaw, tol=0.015, max_n=20)
        arm.set_grip(False, 3)
        Hn = cloud(geo, name, 3)
        self.log(f"  after tipping: {np.ptp(Hn[:, 2]) * 100:.1f} cm tall")
        return name

    def _too_tall_for_drawer(self, target):
        """For a drawer: the held object's height and the free height above the drawer floor once it is shut."""
        try:
            J = self.joint_of(target)
        except Exception:
            return None
        if J["type"] != 2:
            return None
        pos, mat, tsize, size = self.geo.site(target)
        Hc = cloud(self.geo, self.held["name"], 3)
        h = float(np.ptp(Hc[:, 2]))
        room = 2 * float(tsize[2])
        return (h, room) if h > room + 0.01 else None

    def place(self, target, mode="on", drop=0.012, slot=None, xy_override=None):
        arm = self.arm
        if not self.held:
            raise SkillError("nothing held")
        if mode == "in":
            side = self.enclosure(target)
            if side is not None:
                return self.insert(target, side)
            tall = self._too_tall_for_drawer(target) if xy_override is None else None
            if tall is not None:
                return self.place_lying(target, *tall)
        if xy_override is not None:
            pos_, mat_, tsize_, size_ = self.geo.site(target)
            xy = np.asarray(xy_override, float)
            surf = self.geo.surface_z(xy, 0.03, exclude=(self.held["name"],), zmax=pos_[2] + tsize_[2] - 0.005)
            surf = surf if surf is not None else pos_[2] - tsize_[2]
            spos, tsize = pos_, tsize_
        else:
            xy, surf, spos, tsize = self.target_spot(target, mode, slot=slot)
        hi = self.held_info()
        yaw = arm.yaw()
        rots = [0.0]
        if not str(target).endswith("contain_region") or "basket" in str(target):
            rots += [np.pi / 2, -np.pi / 2]
        best = None
        for rot in rots:
            cr, sr = np.cos(rot), np.sin(rot)
            off = np.array([[cr, -sr], [sr, cr]]) @ hi["off"]
            q = abs(arm.q7_pred(yaw + rot, xy - off))
            key = (q > arm.Q7_LIM, abs(rot) > 0, q)
            if best is None or key < best[0]:
                best = (key, rot, off)
        _, rot, off = best
        if rot:
            self.log(f"  turning {self.held['name']} by {np.degrees(rot):.0f} deg so the wrist can reach")
            yaw = yaw + rot
            self.held["yaw"] = yaw
        goal_xy = xy - off
        z_release = surf + drop - hi["bottom"]
        # what is really under the held object and under the fingers there (a bowl's floor curves up)
        try:
            hname = self.held["name"]
            Hc = cloud(self.geo, hname, 3)
            gp = arm.pos()
            cr, sr = np.cos(rot), np.sin(rot)
            Rr = np.array([[cr, -sr], [sr, cr]])
            F = (Hc[:, :2] - gp[:2]) @ Rr.T + goal_xy
            u = np.array([np.cos(yaw), np.sin(yaw)])
            fingers = np.array([goal_xy + u * (arm.opening() / 2 + 0.006), goal_xy - u * (arm.opening() / 2 + 0.006)])
            T = np.concatenate([self.geo.dense(n, 0.01) for n in self.geo.names if n != hname])
            T = T[(T[:, 2] < gp[2] + 0.02)]
            if len(T):
                ft = cKDTree(F)
                dd, _ = ft.query(T[:, :2], k=1)
                under = T[dd < 0.007]                       # only what is right under the held object's own outline
                if len(under):
                    z_release = max(z_release, float(under[:, 2].max()) + 0.006 - hi["bottom"])
                fz = [T[np.linalg.norm(T[:, :2] - f, axis=1) < 0.014][:, 2] for f in fingers]
                fz = [z.max() for z in fz if len(z)]
                if fz:
                    z_release = max(z_release, max(fz) + 0.0095 + 0.006)
        except Exception:
            pass
        self.transit(goal_xy, z_release + 0.05, yaw, exclude=() if target in self.E.objects_dict else (target,),
                     clearance=0.025 if mode == "in" else 0.035)
        arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.004, max_n=40, vmax=0.5, settle=2)
        # correct the xy once more using the object's actual position (only if it is off)
        hi = self.held_info()
        goal_xy = xy - hi["off"]
        if np.linalg.norm(arm.pos()[:2] - goal_xy) > 0.004:
            arm.goto([goal_xy[0], goal_xy[1], z_release], yaw=yaw, tol=0.003, max_n=20, vmax=0.3)
        arm.set_grip(False, 7)
        name = self.held["name"]
        self.held = None
        cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + 0.07], yaw=yaw, tol=0.012, max_n=25)
        return name

    # -------- articulated parts
    def joint_of(self, target):
        """Joint driving a drawer region / door / knob: name, id, current qpos, world axis, anchor, moving body."""
        E, m, d = self.E, self.arm.m, self.arm.d
        if target in E.object_sites_dict and getattr(E.object_sites_dict[target], "joints", None):
            jn = E.object_sites_dict[target].joints[0]
        else:
            obj = E.get_object(target)
            js = [j for j in getattr(obj, "joints", []) if mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j) >= 0
                  and m.jnt_type[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j)] in (2, 3)]
            if not js:
                raise SkillError(f"{target} has no moving part")
            jn = js[0]
        j = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, jn)
        return dict(name=jn, id=j, adr=m.jnt_qposadr[j], type=int(m.jnt_type[j]), axis=d.xaxis[j].copy(), anchor=d.xanchor[j].copy(),
                    body=m.jnt_bodyid[j], range=m.jnt_range[j].copy())

    def qpos(self, J):
        return float(self.arm.d.qpos[J["adr"]])

    def moving_points(self, J):
        m, d = self.arm.m, self.arm.d
        bodies = set(body_subtree(m, J["body"]))
        out = []
        for g in range(m.ngeom):
            if m.geom_bodyid[g] in bodies and (m.geom_contype[g] or m.geom_conaffinity[g]):
                out.append(box_cloud(d.geom_xpos[g], d.geom_xmat[g].reshape(3, 3), m.geom_size[g], 3) if m.geom_type[g] == mujoco.mjtGeom.mjGEOM_BOX
                           else geom_points(m, d, g))
        return np.concatenate(out)

    def drawer_handle(self, J):
        dopen = -J["axis"]
        P = self.moving_points(J)
        proj = P @ dopen
        H = P[proj > proj.max() - 0.012]
        return H.mean(0), H.min(0), H.max(0), dopen

    def release_and_clear(self, back=None, up=0.06, down_after=False):
        arm = self.arm
        arm.set_grip(False, 6)
        cur = arm.pos()
        if back is not None:
            arm.goto(cur + back, R=arm.rot(), tol=0.01, max_n=20)
            cur = arm.pos()
        arm.goto([cur[0], cur[1], cur[2] + up], R=arm.rot(), tol=0.015, max_n=20)
        if down_after:                                  # point the hand down again (top-down skills follow)
            x = arm.rot()[:, 0]
            yaw = np.arctan2(arm.rot()[1, 1], arm.rot()[0, 1]) if abs(x[2]) > 0.7 else arm.yaw()
            cur = arm.pos()
            arm.goto(cur, R=rdown(yaw), tol=0.02, rtol=0.06, max_n=30)

    def is_open(self, target):
        st = self.E.object_states_dict[target]
        return st.is_open()

    def _side_R(self, dopen):
        zx = -dopen
        xx = np.array([0.0, 0.0, 1.0])
        R = np.stack([xx, np.cross(zx, xx), zx], axis=1)
        R, _ = self._twin(R, 1)
        return R

    def _twin(self, R, axis_keep):
        """The gripper is symmetric under a half turn about its approach axis: of R and its twin, pick the one
        reachable from the current top-down yaw by a pure tilt about the column `axis_keep` (0 = x, 1 = y)."""
        arm = self.arm
        T = R @ np.diag([-1.0, -1.0, 1.0])
        def parent_yaw(Q):
            v = Q[:, axis_keep]
            # rdown(yaw): x col = (c, s, 0), y col = (s, -c, 0)
            return np.arctan2(v[1], v[0]) if axis_keep == 0 else np.arctan2(v[0], -v[1])
        cy = arm.yaw()
        def dist(a):
            return abs((a - cy + np.pi) % (2 * np.pi) - np.pi)
        yR, yT = parent_yaw(R), parent_yaw(T)
        return (R, yR) if dist(yR) <= dist(yT) else (T, yT)

    def _side_approach(self, c, dopen, R, back=0.07):
        arm = self.arm
        start = c + dopen * back
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start[:2], 0.06, exclude=())
        zs = max(c[2] + 0.06, min(top + 0.05, c[2] + 0.12))
        if cur[2] < zs - 0.01:
            arm.goto([cur[0], cur[1], zs], yaw=arm.yaw(), tol=0.02, max_n=20, rtol=0.5)
        # line the hand up top-down first, then tilt it over: one smooth rotation instead of a tumble
        v = R[:, 1]
        yaw0 = np.arctan2(v[0], -v[1])
        if abs((yaw0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi) > 1.0:
            arm.goto([start[0], start[1], zs], R=rdown(yaw0), tol=0.05, max_n=25, rtol=0.35)
        arm.goto([start[0], start[1], zs], R=R, tol=0.03, max_n=50, rtol=0.28)
        arm.goto(start, R=R, tol=0.012, max_n=25, rtol=0.08)

    def _side_leave(self, dopen, R):
        arm = self.arm
        cur = arm.pos()
        arm.goto(cur + dopen * 0.03, R=R, tol=0.015, max_n=6)
        # back toward the arm's base (the pull leaves it stretched), turning the hand down on the way
        cur = arm.pos()
        yaw = np.arctan2(-dopen[1], -dopen[0]) + np.pi / 2
        arm.goto(cur + np.array([-0.10, 0.0, 0.08]), R=rdown(arm.best_yaw(yaw)), tol=0.04, rtol=0.35, max_n=14)

    def open(self, target):
        """Open a drawer (grasp the handle bar from the front with a sideways gripper, then pull)."""
        if self.held:
            raise SkillError("hands are full")
        J = self.joint_of(target)
        if J["type"] != 2:
            return self.swing(target, opening=True)
        if self.is_open(target):
            return                                   # already open: nothing to do
        arm = self.arm
        for attempt in range(3):
            c, lo, hi, dopen = self.drawer_handle(J)
            R = self._side_R(dopen)
            arm.set_grip(False, 3)
            self._side_approach(c, dopen, R, back=0.055)
            arm.goto(c + dopen * 0.004, R=R, tol=0.007, max_n=30, vmax=0.7, settle=1)
            arm.set_grip(True, 8)
            for _ in range(4):
                need = 0.165 + self.qpos(J)                    # cabinets: open below -0.14 (limit -0.16)
                q_before = self.qpos(J)
                cur = arm.pos()
                arm.goto(cur + dopen * max(need, 0.03), R=R, tol=0.01, max_n=40, vmax=0.8)
                if self.is_open(target) or abs(self.qpos(J) - q_before) < 0.01:
                    break
            arm.set_grip(False, 5)
            if self.is_open(target):
                break
            self.log(f"  open {target}: slipped at qpos {self.qpos(J):.3f}, regrasping")
            cur = arm.pos()
            arm.goto(cur + dopen * 0.05, R=R, tol=0.01, max_n=15)
        self._side_leave(dopen, R)
        if not self.is_open(target):
            raise SkillError(f"could not open {target} (qpos {self.qpos(J):.3f})")

    def _pitched_R(self, dopen, theta):
        """Fingers point down and into the cabinet at angle theta from vertical; closing axis horizontal across the drawer."""
        din = -np.asarray(dopen, float)
        din[2] = 0
        din /= np.linalg.norm(din) + 1e-9
        zc = np.array([din[0] * np.sin(theta), din[1] * np.sin(theta), -np.cos(theta)])
        xc = np.array([-din[1], din[0], 0.0])
        yc = np.cross(zc, xc)
        R = np.stack([xc, yc, zc], axis=1)
        if np.linalg.det(R) < 0:
            xc = -xc
            R = np.stack([xc, np.cross(zc, xc), zc], axis=1)
        return R

    def close(self, target):
        """Close a drawer: push its handle with closed fingers pitched toward the cabinet, so the hand
        stays clear of the drawers above (and of the table for a bottom drawer). Doors swing shut."""
        if self.held:
            raise SkillError("hands are full")
        J = self.joint_of(target)
        if J["type"] != 2:
            return self.swing(target, opening=False)
        arm = self.arm
        st = self.E.object_states_dict[target]
        if st.is_close():
            return                                   # already closed
        c, lo, hi, dopen = self.drawer_handle(J)
        theta = np.radians(55)
        R = self._pitched_R(dopen, theta)
        arm.set_grip(True, 4)
        # grip site sits a little behind and above the fingertip contact point
        tip_back = 0.016
        start = c + dopen * (tip_back + 0.05)
        # of the two equivalent hand orientations (half turn about the fingers), take the one the wrist can reach
        T = R @ np.diag([-1.0, -1.0, 1.0])
        def wcost(Q):
            y0 = np.arctan2(Q[1, 0], Q[0, 0])
            r = abs((y0 - arm.yaw() + np.pi) % (2 * np.pi) - np.pi)
            q = abs(arm.q7_pred(y0, start[:2]))
            return q > arm.Q7_LIM
        if wcost(R) and not wcost(T):
            R = T
        cur = arm.pos()
        top = self.obstacle_top(cur[:2], start[:2], 0.06, exclude=())
        zs = max(c[2] + 0.07, min(top + 0.06, c[2] + 0.14))
        arm.goto([start[0], start[1], max(zs, cur[2])], yaw=arm.yaw(), tol=0.02, max_n=30, rtol=0.5)
        arm.goto([start[0], start[1], zs], R=R, tol=0.015, max_n=40, rtol=0.1)
        rerr = np.linalg.norm(Rot.from_matrix(R @ arm.rot().T).as_rotvec())
        if rerr > 0.25:                                # the wrist ran out of travel: use the twin orientation
            self.log(f"  close: wrist could not reach the tilt (err {rerr:.2f} rad), trying the twin")
            R = R @ np.diag([-1.0, -1.0, 1.0])
            cur = arm.pos()
            arm.goto([cur[0], cur[1], cur[2]], R=rdown(np.arctan2(R[1, 0], R[0, 0])), tol=0.03, max_n=30, rtol=0.2)
            arm.goto([start[0], start[1], zs], R=R, tol=0.015, max_n=40, rtol=0.1)
        arm.goto([start[0], start[1], c[2] + 0.004], R=R, tol=0.008, max_n=30, rtol=0.08)
        for _ in range(5):
            c, lo, hi, dopen = self.drawer_handle(J)
            q = self.qpos(J)
            push = -q + 0.03
            tgt = c + dopen * tip_back - dopen * push
            tgt[2] = c[2] + 0.004
            arm.goto(tgt, R=R, tol=0.006, max_n=40, vmax=0.5, rtol=0.1)
            arm.hold(2)
            if st.is_close():
                break
        cur = arm.pos()
        arm.goto(cur + dopen * 0.05 + np.array([0, 0, 0.03]), R=R, tol=0.012, max_n=20, rtol=0.15)
        cur = arm.pos()
        yaw = np.arctan2(dopen[1], dopen[0]) + np.pi / 2
        arm.goto(cur + np.array([-0.06, 0, 0.06]), R=rdown(arm.best_yaw(yaw)), tol=0.02, rtol=0.08, max_n=30)
        arm.set_grip(False, 3)
        if not st.is_close():
            raise SkillError(f"could not close {target} (qpos {self.qpos(J):.4f})")

    def swing(self, target, opening):
        """Hinged door (microwave): push the door near its free edge along its arc."""
        arm = self.arm
        J = self.joint_of(target)
        st = self.E.object_states_dict[target]
        axis, hinge = J["axis"], J["anchor"]
        sign = 1.0 if not opening else -1.0                 # microwave: closing raises qpos toward 0
        arm.set_grip(True, 3)
        P = self.moving_points(J)
        zmid = (P[:, 2].min() + P[:, 2].max()) / 2
        for it in range(60):
            P = self.moving_points(J)
            r = P[:, :2] - hinge[:2]
            dist = np.linalg.norm(r, axis=1)
            far = P[np.argmax(dist)]
            rv = far[:2] - hinge[:2]
            L = np.linalg.norm(rv)
            rh = rv / L
            tdir = sign * np.array([-rh[1], rh[0]]) * np.sign(axis[2])   # direction the push point moves
            push_pt = hinge[:2] + rh * (L - 0.04)
            src = push_pt - tdir * 0.035
            if it == 0:
                yaw = arm.best_yaw(np.arctan2(rh[1], rh[0]))
                self.transit(src, zmid + 0.06, yaw)
                arm.goto([src[0], src[1], zmid], yaw=yaw, tol=0.008, max_n=40)
            done = st.is_close() if not opening else st.is_open()
            if done:
                break
            # aim ahead along the arc
            ang = 0.25 * sign * np.sign(axis[2])
            ca, sa = np.cos(ang), np.sin(ang)
            ahead = hinge[:2] + (L - 0.04) * np.array([ca * rh[0] - sa * rh[1], sa * rh[0] + ca * rh[1]])
            tgt = ahead - tdir * 0.012
            arm.goto([tgt[0], tgt[1], zmid], yaw=yaw, tol=0.01, max_n=6, vmax=0.6)
        cur = arm.pos()
        back = -tdir * 0.05
        arm.goto([cur[0] + back[0], cur[1] + back[1], cur[2] + 0.04], yaw=yaw, tol=0.015, max_n=15)
        arm.set_grip(False, 3)
        if not (st.is_close() if not opening else st.is_open()):
            raise SkillError(f"could not {'open' if opening else 'close'} {target} (qpos {self.qpos(J):.3f})")

    # -------- knobs
    def turn(self, target, on=True):
        if self.held:
            raise SkillError("hands are full")
        arm = self.arm
        J = self.joint_of(target)
        st = self.E.object_states_dict[target]
        if (on and st.turn_on()) or (not on and st.turn_off()):
            return
        P = self.moving_points(J)
        top = P[P[:, 2] > P[:, 2].max() - 0.02]
        c = top[:, :2].mean(0)
        # the raised bar of the dial: pinch across its thinnest direction
        best = None
        for ang in np.linspace(0, np.pi, 18, endpoint=False):
            n = np.array([np.cos(ang), np.sin(ang)])
            w = np.ptp((top[:, :2] - c) @ n)
            if best is None or w < best[0]:
                best = (w, ang)
        zg = P[:, 2].max() - 0.01
        yaw0 = arm.best_yaw(best[1])
        arm.set_grip(False, 3)
        self.transit(c, zg + 0.06, yaw0)
        arm.goto([c[0], c[1], zg], yaw=yaw0, tol=0.004, max_n=40, vmax=0.5, settle=2)
        arm.set_grip(True, 8)
        target_q = 0.85 if on else -0.004
        for _ in range(3):
            dq = target_q - self.qpos(J)
            yaw1 = arm.yaw() + dq * np.sign(J["axis"][2])
            arm.goto([c[0], c[1], zg], yaw=yaw1, tol=0.006, max_n=30, rtol=0.03)
            if (on and st.turn_on()) or (not on and st.turn_off()):
                break
        self.release_and_clear(up=0.06)
        if not ((on and st.turn_on()) or (not on and st.turn_off())):
            raise SkillError(f"could not turn {'on' if on else 'off'} {target} (qpos {self.qpos(J):.3f})")

    def turn_on(self, target):
        return self.turn(target, True)

    def turn_off(self, target):
        return self.turn(target, False)

    # -------- push a flat object along the table
    def push(self, name, target):
        """Slide a plate or bowl to a spot on the same surface by pushing its outer edge (the hand's long side
        along the push, so it fits between obstacles). Other objects: pick and place (same end state)."""
        if self.held:
            raise SkillError("hands are full")
        kind = self.geo.kind(name).lower()
        if not any(k in kind for k in ("plate", "bowl")) or not getattr(self, "PUSH_FLAT", False):
            # same end state as a push, and far more reliable around clutter: lift it over and set it down
            self.pick(name)
            return self.place(target, mode="on")
        arm, geo = self.arm, self.geo
        pos = geo.site(target)[0] if target in self.E.object_sites_dict else self.arm.body(target)
        goal = pos[:2]
        for it in range(3):
            P = cloud(geo, name, 3)
            lo, hi = P.min(0), P.max(0)
            b = arm.body(name)[:2]
            v = goal - b
            dist = np.linalg.norm(v)
            if dist < 0.012:
                break
            v = v / dist
            rad = float(np.max((P[:, :2] - b) @ -v))
            start = b - v * (rad + 0.022)
            z = lo[2] + 0.014                                     # fingertips ~5 mm above the support
            yaw = arm.best_yaw(np.arctan2(v[1], v[0]))            # closing axis (hand's long side) along the push
            arm.set_grip(True, 3)
            self.transit(start, z + 0.05, yaw, exclude=(name,))
            arm.goto([start[0], start[1], z], yaw=yaw, tol=0.005, max_n=40, vmax=0.5)
            end = b + v * (dist - rad - 0.012) - v * 0.0
            end = start + v * dist
            arm.goto([end[0], end[1], z], yaw=yaw, tol=0.004, max_n=70, vmax=0.35)
            cur = arm.pos()
            arm.goto([cur[0] - v[0] * 0.02, cur[1] - v[1] * 0.02, cur[2] + 0.06], yaw=yaw, tol=0.015, max_n=20)
        arm.set_grip(False, 3)


class Slipped(SkillError):
    """The fingers closed on nothing while carrying: what was held fell out on the way."""
'''

# ---- lpscene.py -------------------------------------------------------------------------------------------------------
_V1["lpscene"] = r'''"""Scene reading for real LIBERO / LIBERO-Pro envs: objects, fixtures, regions, states, geometry (privileged simulator state)."""
import numpy as np
import mujoco


def body_subtree(model, root):
    out, stack = [], [root]
    while stack:
        b = stack.pop(); out.append(b)
        stack += [c for c in range(model.nbody) if model.body_parentid[c] == b and c != b]
    return out


def geom_points(model, data, g):
    """World-frame points describing geom g (mesh vertices or primitive corners)."""
    t = model.geom_type[g]; pos = data.geom_xpos[g]; R = data.geom_xmat[g].reshape(3, 3); s = model.geom_size[g]
    if t == mujoco.mjtGeom.mjGEOM_MESH:
        m = model.geom_dataid[g]; a, n = model.mesh_vertadr[m], model.mesh_vertnum[m]
        v = model.mesh_vert[a:a + n]
        if n > 400:
            v = v[:: max(1, n // 400)]
        return v @ R.T + pos
    if t == mujoco.mjtGeom.mjGEOM_BOX:
        c = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * s
        return c @ R.T + pos
    if t in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
        r, h = s[0], s[1] + (s[0] if t == mujoco.mjtGeom.mjGEOM_CAPSULE else 0)
        ang = np.linspace(0, 2 * np.pi, 12, endpoint=False)
        ring = np.stack([r * np.cos(ang), r * np.sin(ang), np.zeros_like(ang)], 1)
        pts = np.concatenate([ring + [0, 0, h], ring - [0, 0, h]])
        return pts @ R.T + pos
    if t == mujoco.mjtGeom.mjGEOM_SPHERE:
        r = s[0]; c = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * r
        return c + pos
    if t == mujoco.mjtGeom.mjGEOM_ELLIPSOID:
        c = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * s
        return c @ R.T + pos
    return np.array([pos])


def object_geoms(env, name, collision_only=True):
    E = env.env if hasattr(env, "env") else env
    model = E.sim.model._model
    root = E.obj_body_id[name]
    bodies = set(body_subtree(model, root))
    gs = [g for g in range(model.ngeom) if model.geom_bodyid[g] in bodies]
    if collision_only:
        col = [g for g in gs if model.geom_contype[g] or model.geom_conaffinity[g]]
        gs = col or gs
    return gs


def object_points(env, name, collision_only=True):
    E = env.env if hasattr(env, "env") else env
    model, data = E.sim.model._model, E.sim.data._data
    pts = [geom_points(model, data, g) for g in object_geoms(env, name, collision_only)]
    return np.concatenate(pts) if pts else np.zeros((1, 3))


def aabb(env, name):
    p = object_points(env, name)
    return p.min(0), p.max(0)
'''

# ---- score.py ---------------------------------------------------------------------------------------------------------
_V1["score"] = r'''"""LIBERO-PRO score from an evaluation log: success rate per suite x perturbation cell, Total = mean of the 20 cells."""
import json, sys, collections
SUITES = ["libero_goal", "libero_spatial", "libero_10", "libero_object"]
SETS = [("Obj", "_object"), ("Pos", "_swap"), ("Sem", "_lan"), ("Task", "_task"), ("Env", "_env")]
rows = [json.loads(l) for l in open(sys.argv[1])]
c = collections.defaultdict(lambda: [0, 0])
tasks = collections.defaultdict(lambda: [0, 0])
for r in rows:
    c[r["suite"]][0] += r["success"]; c[r["suite"]][1] += 1
    tasks[(r["suite"], r["task"])][0] += r["success"]; tasks[(r["suite"], r["task"])][1] += 1
print(f"{'suite':16s}" + "".join(f"{n:>8s}" for n, _ in SETS))
cells = []
for su in SUITES:
    line = f"{su:16s}"
    for n, sfx in SETS:
        s, t = c[su + sfx]
        line += f"{(s / t if t else float('nan')):8.2f}" if t else f"{'-':>8s}"
        if t:
            cells.append(s / t)
    print(line)
n_ep = sum(v[1] for v in c.values())
print(f"episodes {n_ep}, cells with data {len(cells)}/20, mean of cells {sum(cells) / max(1, len(cells)):.4f}")
if len(sys.argv) > 2:
    for k, (s, t) in sorted(tasks.items()):
        if s < t:
            print(k, f"{s}/{t}")
'''

# ---- plans_final.json (the fixed plans of the benchmark run) --------------------------------------------------------
_PLANS_SHA256 = "4c109fe39dd68d42e0d78ec333a5584f8b080458fd986138009d749fe8d6dd88"
_PLANS = r'''{
 "libero_10_env-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     13
    ]
   },
   "B": {
    "kind": "can",
    "marks": [
     10,
     11,
     14
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     1
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     2
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-2": {
  "entities": {
   "A": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     3,
     4,
     5
    ]
   },
   "B": {
    "kind": "stove_knob",
    "marks": [
     13
    ]
   },
   "C": {
    "kind": "stove_burner",
    "marks": [
     10
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "B"
   ],
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     9,
     13
    ]
   },
   "B": {
    "kind": "drawer",
    "marks": [
     7,
     12
    ]
   }
  },
  "steps": [
   [
    "open",
    "B"
   ],
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ],
   [
    "close",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-4": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     8,
     9
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1,
     4
    ]
   },
   "C": {
    "kind": "mug",
    "marks": [
     6,
     7
    ]
   },
   "D": {
    "kind": "plate",
    "marks": [
     2,
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-5": {
  "entities": {
   "A": {
    "kind": "book",
    "marks": [
     3,
     4
    ]
   },
   "B": {
    "kind": "caddy_compartment",
    "marks": [
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-6": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     3,
     4,
     5
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1
    ]
   },
   "C": {
    "kind": "box",
    "marks": [
     2
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_next_to",
    "B",
    "right"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-7": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     3,
     4
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     7
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-8": {
  "entities": {
   "A": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     5
    ]
   },
   "B": {
    "kind": "moka_pot",
    "marks": [
     7,
     15
    ]
   },
   "C": {
    "kind": "stove_burner",
    "marks": [
     8,
     9,
     11,
     13,
     14,
     16
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_env-9": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     3,
     4
    ]
   },
   "B": {
    "kind": "microwave",
    "marks": [
     11
    ]
   },
   "C": {
    "kind": "microwave_door",
    "marks": [
     1,
     2,
     7,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ],
   [
    "close",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     13
    ]
   },
   "B": {
    "kind": "can",
    "marks": [
     10,
     11,
     14
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     1
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     2
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-2": {
  "entities": {
   "A": {
    "kind": "stove_knob",
    "marks": [
     11
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     8
    ]
   },
   "C": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     3,
     4,
     5
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "A"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     14
    ]
   },
   "B": {
    "kind": "drawer",
    "marks": [
     2,
     15
    ]
   }
  },
  "steps": [
   [
    "open",
    "B"
   ],
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ],
   [
    "close",
    "B"
   ]
  ],
  "seen": [
   [
    13,
    14
   ],
   [
    38
   ]
  ],
  "errors": [],
  "source": "v3"
 },
 "libero_10_lan-4": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     8,
     9
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1,
     4
    ]
   },
   "C": {
    "kind": "mug",
    "marks": [
     6,
     7
    ]
   },
   "D": {
    "kind": "plate",
    "marks": [
     2,
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-5": {
  "entities": {
   "A": {
    "kind": "book",
    "marks": [
     6,
     7
    ]
   },
   "B": {
    "kind": "caddy_compartment",
    "marks": [
     18,
     26,
     27,
     32,
     33
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-6": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     3,
     4,
     5
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1
    ]
   },
   "C": {
    "kind": "box",
    "marks": [
     2
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_next_to",
    "B",
    "right"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-7": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     3,
     4
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     7
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-8": {
  "entities": {
   "A": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     4,
     5
    ]
   },
   "B": {
    "kind": "moka_pot",
    "marks": [
     14,
     15
    ]
   },
   "C": {
    "kind": "stove_burner",
    "marks": [
     8,
     9,
     10,
     11,
     12,
     13,
     16,
     18
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_lan-9": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     4,
     6,
     7,
     8,
     10,
     11
    ]
   },
   "B": {
    "kind": "mug",
    "marks": [
     9,
     13,
     14
    ]
   },
   "C": {
    "kind": "microwave",
    "marks": [
     1,
     2,
     3,
     5,
     12,
     19
    ]
   },
   "D": {
    "kind": "microwave_door",
    "marks": [
     15,
     16,
     17,
     18,
     20
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "close",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     11,
     14
    ]
   },
   "B": {
    "kind": "can",
    "marks": [
     12,
     13
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     1,
     2
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     3,
     6
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     4,
     9,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-2": {
  "entities": {
   "A": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     3,
     4,
     5,
     6,
     7,
     8
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     14
    ]
   },
   "C": {
    "kind": "stove_knob",
    "marks": [
     19
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "C"
   ],
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     12
    ]
   },
   "D": {
    "kind": "drawer",
    "marks": [
     6,
     13
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "D"
   ],
   [
    "close",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-4": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     7,
     8
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     3
    ]
   },
   "C": {
    "kind": "mug",
    "marks": [
     5,
     6
    ]
   },
   "D": {
    "kind": "plate",
    "marks": [
     1,
     4
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-5": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     6
    ]
   },
   "B": {
    "kind": "caddy_compartment",
    "marks": [
     14,
     15,
     16,
     18,
     19,
     20,
     21,
     22,
     23,
     24,
     27,
     28,
     29,
     30,
     31,
     34
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "seen": [
   [
    1,
    2,
    3,
    4,
    5
   ],
   [
    6
   ],
   [
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    17,
    26,
    33
   ],
   [
    32
   ],
   [
    25
   ],
   [
    14,
    15,
    16,
    18,
    19,
    20,
    21,
    22,
    23,
    24,
    27,
    28,
    29,
    30,
    31,
    34
   ]
  ],
  "errors": [],
  "source": "gpt-6.2-sol (luna plan failed in development runs)"
 },
 "libero_10_object-6": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     4,
     5
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1,
     2
    ]
   },
   "C": {
    "kind": "box",
    "marks": [
     3
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_next_to",
    "B",
    "right"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-7": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     3,
     4,
     5
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     10
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-8": {
  "entities": {
   "A": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     3,
     5,
     6
    ]
   },
   "B": {
    "kind": "moka_pot",
    "marks": [
     7,
     8,
     17,
     18,
     22
    ]
   },
   "C": {
    "kind": "stove_burner",
    "marks": [
     11,
     12,
     13,
     14,
     15,
     16,
     19,
     21
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_object-9": {
  "entities": {
   "MUG": {
    "kind": "mug",
    "marks": [
     8,
     10,
     11
    ]
   },
   "MICROWAVE": {
    "kind": "microwave",
    "marks": [
     1,
     2,
     3,
     5,
     9,
     12,
     16
    ]
   },
   "DOOR": {
    "kind": "microwave_door",
    "marks": [
     13,
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "MUG"
   ],
   [
    "place_in",
    "MICROWAVE"
   ],
   [
    "close",
    "DOOR"
   ]
  ],
  "seen": [
   [
    8,
    10,
    11
   ],
   [
    4,
    6,
    7
   ]
  ],
  "errors": [],
  "source": "v3"
 },
 "libero_10_swap-0": {
  "entities": {
   "SOUP": {
    "kind": "can",
    "marks": [
     14,
     15
    ]
   },
   "TOMATO_SAUCE": {
    "kind": "can",
    "marks": [
     4,
     7
    ]
   },
   "BASKET": {
    "kind": "basket",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "SOUP"
   ],
   [
    "place_in",
    "BASKET"
   ],
   [
    "pick",
    "TOMATO_SAUCE"
   ],
   [
    "place_in",
    "BASKET"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-1": {
  "entities": {
   "CREAM_CHEESE": {
    "kind": "box",
    "marks": [
     9
    ]
   },
   "BUTTER": {
    "kind": "box",
    "marks": [
     12
    ]
   },
   "BASKET": {
    "kind": "basket",
    "marks": [
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "CREAM_CHEESE"
   ],
   [
    "place_in",
    "BASKET"
   ],
   [
    "pick",
    "BUTTER"
   ],
   [
    "place_in",
    "BASKET"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-2": {
  "entities": {
   "MOKA_POT": {
    "kind": "moka_pot",
    "marks": [
     6,
     7,
     8,
     9
    ]
   },
   "BURNER": {
    "kind": "stove_burner",
    "marks": [
     1,
     2,
     3,
     5,
     10,
     11
    ]
   },
   "KNOB": {
    "kind": "stove_knob",
    "marks": [
     12
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "KNOB"
   ],
   [
    "pick",
    "MOKA_POT"
   ],
   [
    "place_on",
    "BURNER"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-3": {
  "entities": {
   "BLACK_BOWL": {
    "kind": "bowl",
    "marks": [
     25,
     26
    ]
   },
   "BOTTOM_DRAWER": {
    "kind": "drawer",
    "marks": [
     18,
     27
    ]
   }
  },
  "steps": [
   [
    "pick",
    "BLACK_BOWL"
   ],
   [
    "place_in",
    "BOTTOM_DRAWER"
   ],
   [
    "close",
    "BOTTOM_DRAWER"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-4": {
  "entities": {
   "WHITE_MUG": {
    "kind": "mug",
    "marks": [
     8,
     9
    ]
   },
   "YELLOW_WHITE_MUG": {
    "kind": "mug",
    "marks": [
     10,
     11,
     12,
     13
    ]
   },
   "LEFT_PLATE": {
    "kind": "plate",
    "marks": [
     1,
     3
    ]
   },
   "RIGHT_PLATE": {
    "kind": "plate",
    "marks": [
     2,
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "WHITE_MUG"
   ],
   [
    "place_on",
    "LEFT_PLATE"
   ],
   [
    "pick",
    "YELLOW_WHITE_MUG"
   ],
   [
    "place_on",
    "RIGHT_PLATE"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-5": {
  "entities": {
   "BOOK": {
    "kind": "book",
    "marks": [
     1,
     2,
     3,
     4,
     5
    ]
   },
   "BACK_COMPARTMENT": {
    "kind": "caddy_compartment",
    "marks": [
     36
    ]
   }
  },
  "steps": [
   [
    "pick",
    "BOOK"
   ],
   [
    "place_in",
    "BACK_COMPARTMENT"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-6": {
  "entities": {
   "WHITE_MUG": {
    "kind": "mug",
    "marks": [
     7,
     8,
     9
    ]
   },
   "PLATE": {
    "kind": "plate",
    "marks": [
     1
    ]
   },
   "CHOCOLATE_PUDDING": {
    "kind": "box",
    "marks": [
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "WHITE_MUG"
   ],
   [
    "place_on",
    "PLATE"
   ],
   [
    "pick",
    "CHOCOLATE_PUDDING"
   ],
   [
    "place_next_to",
    "PLATE",
    "right"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-7": {
  "entities": {
   "ALPHABET_SOUP": {
    "kind": "can",
    "marks": [
     9,
     10
    ]
   },
   "CREAM_CHEESE": {
    "kind": "box",
    "marks": [
     1
    ]
   },
   "BASKET": {
    "kind": "basket",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "ALPHABET_SOUP"
   ],
   [
    "place_in",
    "BASKET"
   ],
   [
    "pick",
    "CREAM_CHEESE"
   ],
   [
    "place_in",
    "BASKET"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-8": {
  "entities": {
   "MOKA_POT_A": {
    "kind": "moka_pot",
    "marks": [
     8,
     9
    ]
   },
   "MOKA_POT_B": {
    "kind": "moka_pot",
    "marks": [
     10,
     11
    ]
   },
   "BURNER": {
    "kind": "stove_burner",
    "marks": [
     1,
     2,
     3,
     4,
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "MOKA_POT_A"
   ],
   [
    "place_on",
    "BURNER"
   ],
   [
    "pick",
    "MOKA_POT_B"
   ],
   [
    "place_on",
    "BURNER"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_swap-9": {
  "entities": {
   "YELLOW_WHITE_MUG": {
    "kind": "mug",
    "marks": [
     7,
     8,
     9,
     10,
     12,
     13
    ]
   },
   "MICROWAVE": {
    "kind": "microwave",
    "marks": [
     1,
     2,
     3,
     4,
     6,
     14
    ]
   },
   "MICROWAVE_DOOR": {
    "kind": "microwave_door",
    "marks": [
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "YELLOW_WHITE_MUG"
   ],
   [
    "place_in",
    "MICROWAVE"
   ],
   [
    "close",
    "MICROWAVE_DOOR"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-0": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     1
    ]
   },
   "B": {
    "kind": "can",
    "marks": [
     10,
     11,
     14
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-1": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     8
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     2
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-2": {
  "entities": {
   "A": {
    "kind": "stove_burner",
    "marks": [
     8
    ]
   },
   "B": {
    "kind": "stove_knob",
    "marks": [
     11
    ]
   },
   "C": {
    "kind": "pan",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-3": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     38
    ]
   },
   "D": {
    "kind": "drawer",
    "marks": [
     2,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "D"
   ],
   [
    "close",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-4": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     6,
     7
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1,
     4
    ]
   },
   "C": {
    "kind": "mug",
    "marks": [
     8,
     9
    ]
   },
   "D": {
    "kind": "plate",
    "marks": [
     2,
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-5": {
  "entities": {
   "C": {
    "kind": "cup",
    "marks": [
     1,
     2,
     3,
     4,
     5
    ]
   },
   "B": {
    "kind": "caddy_compartment",
    "marks": [
     33
    ]
   }
  },
  "steps": [
   [
    "pick",
    "C"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "seen": [
   [
    1,
    2,
    3,
    4,
    5
   ],
   [
    6,
    7
   ],
   [
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    16,
    17,
    18,
    19,
    20,
    21,
    22,
    23,
    24,
    25,
    26,
    27,
    28,
    29,
    30,
    31,
    32,
    33,
    34,
    35
   ]
  ],
  "errors": [],
  "source": "v3"
 },
 "libero_10_task-6": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     6,
     7,
     8
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1
    ]
   },
   "C": {
    "kind": "box",
    "marks": [
     2
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ],
   [
    "pick",
    "C"
   ],
   [
    "place_next_to",
    "B",
    "right"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-7": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     8,
     9
    ]
   },
   "B": {
    "kind": "box",
    "marks": [
     7
    ]
   },
   "C": {
    "kind": "basket",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "C"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-8": {
  "entities": {
   "A": {
    "kind": "moka_pot",
    "marks": [
     1,
     2,
     3,
     4,
     5
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     8,
     9,
     10,
     11,
     12,
     13,
     16,
     18
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_10_task-9": {
  "entities": {
   "A": {
    "kind": "mug",
    "marks": [
     9,
     13,
     14
    ]
   },
   "B": {
    "kind": "microwave",
    "marks": [
     1,
     2,
     3,
     5,
     12,
     15,
     19,
     20
    ]
   },
   "D": {
    "kind": "microwave_door",
    "marks": [
     16,
     17,
     18
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ],
   [
    "close",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-0": {
  "entities": {
   "D": {
    "kind": "drawer",
    "marks": [
     5
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     10,
     11
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     21
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     19
    ]
   },
   "B": {
    "kind": "cabinet_top",
    "marks": [
     15,
     16,
     20,
     21,
     24,
     30,
     32,
     35
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-3": {
  "entities": {
   "A": {
    "kind": "drawer",
    "marks": [
     5
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "open",
    "A"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     11,
     12
    ]
   },
   "B": {
    "kind": "cabinet_top",
    "marks": [
     14,
     15,
     21,
     23,
     30,
     32,
     36
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-5": {
  "entities": {
   "A": {
    "kind": "plate",
    "marks": [
     2,
     3
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     22
    ]
   }
  },
  "steps": [
   [
    "push",
    "A",
    "B",
    "front"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-6": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     9
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-7": {
  "entities": {
   "A": {
    "kind": "stove_knob",
    "marks": [
     34
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     10,
     11
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     2,
     3
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_env-9": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     20
    ]
   },
   "B": {
    "kind": "rack",
    "marks": [
     13,
     15,
     18,
     23,
     27,
     29,
     31,
     34
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-0": {
  "entities": {
   "D": {
    "kind": "drawer",
    "marks": [
     5,
     8
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-1": {
  "entities": {
   "B": {
    "kind": "bowl",
    "marks": [
     12,
     13
    ]
   },
   "S": {
    "kind": "stove_burner",
    "marks": [
     27
    ]
   }
  },
  "steps": [
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "S"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-2": {
  "entities": {
   "W": {
    "kind": "bottle",
    "marks": [
     19,
     20
    ]
   },
   "C": {
    "kind": "cabinet_top",
    "marks": [
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "W"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-3": {
  "entities": {
   "D": {
    "kind": "drawer",
    "marks": [
     3,
     9
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     14,
     16
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-4": {
  "entities": {
   "B": {
    "kind": "bowl",
    "marks": [
     19,
     20
    ]
   },
   "C": {
    "kind": "cabinet_top",
    "marks": [
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-5": {
  "entities": {
   "P": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   },
   "S": {
    "kind": "stove_burner",
    "marks": [
     28
    ]
   }
  },
  "steps": [
   [
    "pick",
    "P"
   ],
   [
    "place_next_to",
    "S",
    "front"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-6": {
  "entities": {
   "C": {
    "kind": "box",
    "marks": [
     13
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "C"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-7": {
  "entities": {
   "K": {
    "kind": "stove_knob",
    "marks": [
     38
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "K"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-8": {
  "entities": {
   "B": {
    "kind": "bowl",
    "marks": [
     17,
     18
    ]
   },
   "P": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "P"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_lan-9": {
  "entities": {
   "W": {
    "kind": "bottle",
    "marks": [
     25
    ]
   },
   "R": {
    "kind": "rack",
    "marks": [
     40
    ]
   }
  },
  "steps": [
   [
    "pick",
    "W"
   ],
   [
    "place_on",
    "R"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-0": {
  "entities": {
   "D": {
    "kind": "drawer",
    "marks": [
     4,
     5,
     9,
     13
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-1": {
  "entities": {
   "B": {
    "kind": "bowl",
    "marks": [
     14,
     15
    ]
   },
   "S": {
    "kind": "stove_burner",
    "marks": [
     29
    ]
   }
  },
  "steps": [
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "S"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-2": {
  "entities": {
   "W": {
    "kind": "bottle",
    "marks": [
     26,
     27,
     28
    ]
   },
   "C": {
    "kind": "cabinet_top",
    "marks": [
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "W"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     15,
     16
    ]
   },
   "D": {
    "kind": "drawer",
    "marks": [
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ],
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "D"
   ]
  ],
  "seen": [
   [
    15,
    16
   ],
   [
    7
   ],
   [
    25
   ],
   [
    14
   ],
   [
    1,
    2,
    3,
    12,
    13,
    17,
    18
   ],
   [
    8,
    9
   ],
   [
    4,
    5,
    6,
    10,
    11
   ],
   [
    19,
    22,
    23,
    24,
    26,
    27,
    30,
    31,
    32,
    33,
    34,
    37,
    38,
    39,
    40
   ],
   [
    20,
    21,
    28,
    35,
    36
   ],
   [
    29
   ],
   [
    41
   ]
  ],
  "errors": [],
  "source": "gpt-6.2-sol (luna plan failed in development runs)"
 },
 "libero_goal_object-4": {
  "entities": {
   "B": {
    "kind": "bowl",
    "marks": [
     19,
     20
    ]
   },
   "C": {
    "kind": "cabinet_top",
    "marks": [
     14
    ]
   }
  },
  "steps": [
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-5": {
  "entities": {
   "P": {
    "kind": "plate",
    "marks": [
     5,
     7
    ]
   },
   "S": {
    "kind": "stove_burner",
    "marks": [
     28
    ]
   }
  },
  "steps": [
   [
    "push",
    "P",
    "S",
    "front"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-6": {
  "entities": {
   "C": {
    "kind": "box",
    "marks": [
     12
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "C"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-7": {
  "entities": {
   "K": {
    "kind": "stove_knob",
    "marks": [
     39
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "K"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-8": {
  "entities": {
   "B": {
    "kind": "bowl",
    "marks": [
     17,
     18
    ]
   },
   "P": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "B"
   ],
   [
    "place_on",
    "P"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_object-9": {
  "entities": {
   "W": {
    "kind": "bottle",
    "marks": [
     25
    ]
   },
   "R": {
    "kind": "rack",
    "marks": [
     22
    ]
   }
  },
  "steps": [
   [
    "pick",
    "W"
   ],
   [
    "place_on",
    "R"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-0": {
  "entities": {
   "D": {
    "kind": "drawer",
    "marks": [
     23
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     12,
     13
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     14,
     15
    ]
   },
   "B": {
    "kind": "cabinet_top",
    "marks": [
     21
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-3": {
  "entities": {
   "A": {
    "kind": "drawer",
    "marks": [
     9
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     13,
     14
    ]
   }
  },
  "steps": [
   [
    "open",
    "A"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     14
    ]
   },
   "B": {
    "kind": "cabinet_top",
    "marks": [
     21
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-5": {
  "entities": {
   "A": {
    "kind": "plate",
    "marks": [
     25,
     26,
     27
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     29
    ]
   }
  },
  "steps": [
   [
    "push",
    "A",
    "B",
    "front"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-6": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     36,
     37
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     24,
     26
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-7": {
  "entities": {
   "A": {
    "kind": "stove_knob",
    "marks": [
     13
    ]
   }
  },
  "steps": [
   [
    "turn_on",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     21,
     22
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_swap-9": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     12,
     13
    ]
   },
   "B": {
    "kind": "rack",
    "marks": [
     1
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-0": {
  "entities": {
   "D": {
    "kind": "drawer",
    "marks": [
     2,
     6
    ]
   }
  },
  "steps": [
   [
    "open",
    "D"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-1": {
  "entities": {
   "A": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     27
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     20
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-3": {
  "entities": {
   "A": {
    "kind": "drawer",
    "marks": [
     3,
     9
    ]
   },
   "B": {
    "kind": "can",
    "marks": [
     13
    ]
   }
  },
  "steps": [
   [
    "open",
    "A"
   ],
   [
    "pick",
    "B"
   ],
   [
    "place_in",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-4": {
  "entities": {
   "P": {
    "kind": "plate",
    "marks": [
     9,
     11,
     13
    ]
   },
   "C": {
    "kind": "cabinet_top",
    "marks": [
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "P"
   ],
   [
    "place_on",
    "C"
   ]
  ],
  "seen": [
   [
    9,
    11,
    13
   ],
   [
    17
   ],
   [
    19,
    20
   ],
   [
    25
   ],
   [
    15
   ]
  ],
  "errors": [],
  "source": "v3"
 },
 "libero_goal_task-5": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     11
    ]
   },
   "B": {
    "kind": "stove_burner",
    "marks": [
     28
    ]
   }
  },
  "steps": [
   [
    "push",
    "A",
    "B",
    "front"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-6": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     22
    ]
   },
   "B": {
    "kind": "bowl",
    "marks": [
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-7": {
  "entities": {
   "A": {
    "kind": "stove_knob",
    "marks": [
     38
    ]
   }
  },
  "steps": [
   [
    "turn_off",
    "A"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-8": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     22
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_goal_task-9": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     15
    ]
   },
   "B": {
    "kind": "rack",
    "marks": [
     40
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     11
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     6
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     5,
     6
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "seen": [
   [
    1,
    2,
    3
   ],
   [
    4
   ],
   [
    5,
    6
   ],
   [
    7,
    8,
    9
   ],
   [
    10,
    11
   ],
   [
    12,
    13
   ],
   [
    14
   ]
  ],
  "errors": [],
  "source": "v3"
 },
 "libero_object_env-3": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     4,
     6
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     5,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-4": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     6,
     7,
     8
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-5": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     3,
     4,
     9
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     10,
     11,
     12,
     13
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-6": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     8
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-7": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     10,
     11
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-8": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     10
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_env-9": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     6,
     8,
     9
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     16
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     8,
     11,
     13,
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     6
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     4,
     5,
     7
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-3": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     6
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-4": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     13,
     14
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     4,
     8,
     9,
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-5": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     8,
     10,
     12
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     13,
     14,
     15,
     16,
     17,
     18,
     19
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-6": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     13,
     16
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-7": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     10,
     11
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-8": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     13
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_lan-9": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     6,
     7,
     8,
     9
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     10,
     11,
     12,
     13,
     14
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     20,
     21,
     22,
     24
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     9,
     12,
     14,
     15,
     16,
     17,
     18
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     10,
     11
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     9,
     12,
     13,
     14,
     15,
     16,
     17,
     18,
     19
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     5,
     8
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     4,
     6,
     7,
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "seen": [
   [
    5,
    8
   ],
   [
    4,
    6,
    7,
    9,
    10,
    11
   ],
   [
    12,
    13
   ],
   [
    3
   ],
   [
    17,
    18,
    19
   ],
   [
    1,
    2
   ],
   [
    14,
    15,
    16
   ]
  ],
  "errors": [],
  "source": "gpt-6.2-sol (luna plan failed in development runs)"
 },
 "libero_object_object-3": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     9,
     10,
     11
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     12,
     13,
     14,
     15,
     16,
     17
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "seen": [
   [
    9,
    10,
    11
   ],
   [
    6,
    7,
    8,
    12,
    13,
    14,
    15,
    16,
    17
   ],
   [
    18
   ],
   [
    4,
    5
   ],
   [
    20
   ],
   [
    1,
    2,
    3
   ],
   [
    19
   ]
  ],
  "errors": [],
  "source": "gpt-6.2-sol (luna plan failed in development runs)"
 },
 "libero_object_object-4": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     14,
     15
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     9,
     10,
     11,
     12,
     13
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-5": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     8,
     10,
     13
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     12,
     14,
     15,
     16,
     17,
     18,
     20,
     21,
     22
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-6": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     18,
     21
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     5,
     7,
     8,
     10,
     11,
     12,
     13,
     14,
     15,
     16,
     17
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-7": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     12,
     13,
     14,
     15
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     5,
     7,
     8,
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-8": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     17
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     13,
     14,
     15,
     16
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_object-9": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     8,
     9,
     10,
     11
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     12,
     13,
     14,
     15,
     16,
     17,
     18,
     19
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-0": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     18,
     19
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     8,
     11,
     13,
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-1": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     14
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     10,
     11,
     12,
     13
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-2": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     15
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-3": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     13
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-4": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     1,
     2,
     3
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     10,
     11,
     12,
     13,
     14
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-5": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     19
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     12,
     13,
     14,
     15,
     16,
     17,
     18
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-6": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     4
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     5,
     6,
     7,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-7": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     6,
     7,
     8
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-8": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     4
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_swap-9": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     13,
     14,
     16
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-0": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     17
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     8,
     11,
     13,
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-1": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     12,
     13
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-2": {
  "entities": {
   "A": {
    "kind": "can",
    "marks": [
     15,
     16,
     17
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-3": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     14
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "seen": [
   [
    13
   ],
   [
    4,
    5
   ],
   [
    6
   ],
   [
    14
   ],
   [
    15
   ],
   [
    2,
    3
   ],
   [
    7,
    8,
    9,
    10,
    11,
    12
   ]
  ],
  "errors": [],
  "source": "v3"
 },
 "libero_object_task-4": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     16,
     17,
     18
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     4,
     8,
     9,
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-5": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     23
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     9,
     13,
     14,
     15,
     16,
     17,
     18
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-6": {
  "entities": {
   "A": {
    "kind": "carton",
    "marks": [
     14,
     15,
     17
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     7,
     8,
     9,
     10,
     11
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-7": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     4
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     6,
     7,
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-8": {
  "entities": {
   "A": {
    "kind": "bottle",
    "marks": [
     1,
     2,
     3
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     10,
     11,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_object_task-9": {
  "entities": {
   "A": {
    "kind": "box",
    "marks": [
     18
    ]
   },
   "B": {
    "kind": "basket",
    "marks": [
     10,
     11,
     12,
     13,
     14
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_in",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-0": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     11,
     12
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     3,
     4
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14,
     15,
     20
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-2": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     5,
     6
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     2,
     6
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-5": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14,
     16
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-6": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     2
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-7": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     16,
     18
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     8,
     12
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_env-9": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     3,
     10
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-0": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     11,
     13,
     15
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14,
     17
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-2": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14,
     15
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     9
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     2,
     6,
     7
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-5": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     16,
     18
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     8,
     10,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-6": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     3,
     4
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-7": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     9,
     10,
     11
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_lan-9": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     2,
     9
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-0": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     12
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     16
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-2": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     8
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     5
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-5": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     8,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-6": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     3
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     8,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-7": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     4,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     10
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_object-9": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     8
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     4,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-0": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     9,
     10
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     16
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     1
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-2": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     9,
     19
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     22,
     23
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     2,
     5,
     7
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     9
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-5": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     11,
     13
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     4
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-6": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     3,
     5
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     20
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-7": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14,
     16
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     13
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     9,
     11,
     12
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_swap-9": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     2,
     9
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     14,
     15
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-0": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     14,
     19
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5,
     7
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-1": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     2
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     7,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-2": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     7,
     11,
     12
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-3": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     7,
     13,
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-4": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     5,
     12,
     14
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-5": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     1,
     6,
     9
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     8,
     10,
     12
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-6": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     17,
     19
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     9,
     10
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-7": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     4,
     9,
     11
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6,
     8
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-8": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     13,
     16
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     6
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 },
 "libero_spatial_task-9": {
  "entities": {
   "A": {
    "kind": "bowl",
    "marks": [
     17,
     18
    ]
   },
   "B": {
    "kind": "plate",
    "marks": [
     5
    ]
   }
  },
  "steps": [
   [
    "pick",
    "A"
   ],
   [
    "place_on",
    "B"
   ]
  ],
  "errors": [],
  "source": "v2"
 }
}'''


if __name__ == "__main__":
    main()
