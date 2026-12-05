"""K9D-Sim: run K9D-v2 end to end in a generated scene.

  python run.py --seed 3 --objects 40 --task 2 [--video out_dir] [--steps 700]

What runs is the K9D-v2 policy exactly as in the LIBERO-PRO evaluation (depth version): it sees the two cameras
(colour + depth), the end-effector pose and the finger positions, and drives the arm through the same operational-
space controller, one 20 Hz action at a time. Everything moves by physics: no object is placed, attached or snapped by
the program. The one simulator-only part is the planner: K9D-Sim's ORACLE planner reads the generated task and says
which of K9D's own picture segments belong to which named thing (in the benchmark this is gpt-6-luna's job, from the
first camera frame). The HOS loop on top: observe -> ground -> plan steps -> act -> check -> re-plan on a miss.
"""
import os, sys, json, time, argparse, tempfile, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
os.environ.setdefault("K9D_RGB_ONLY", "0")          # the depth version of K9D-v2 (the one run on LIBERO-PRO)
HERE = os.path.dirname(os.path.abspath(__file__))
K9 = os.environ.get("K9D_CODE", os.path.join(os.path.dirname(HERE), "K9D-v2"))
sys.path.insert(0, HERE)
sys.path.insert(0, K9)
import numpy as np
import mujoco
from scipy.spatial import cKDTree

import catalog, scene as scn

DUMMY = [0.0] * 6 + [-1.0]


def dense_points(env, name, step=0.006):
    """Surface points of every geom of an object (visual and collision), for the oracle's segment-to-object match."""
    E = env.env
    model, data = E.sim.model._model, E.sim.data._data
    from lpscene import body_subtree
    root = E.obj_body_id[name]
    bodies = set(body_subtree(model, root))
    out = []
    for g in range(model.ngeom):
        if model.geom_bodyid[g] not in bodies:
            continue
        t, pos, R, s = model.geom_type[g], data.geom_xpos[g], data.geom_xmat[g].reshape(3, 3), model.geom_size[g]
        if t == mujoco.mjtGeom.mjGEOM_MESH:
            m = model.geom_dataid[g]
            a, n = model.mesh_vertadr[m], model.mesh_vertnum[m]
            v = model.mesh_vert[a:a + n]
            out.append(v @ R.T + pos)
        elif t == mujoco.mjtGeom.mjGEOM_BOX:
            k = [max(2, int(np.ceil(2 * x / step)) + 1) for x in s]
            gx, gy, gz = [np.linspace(-1, 1, kk) for kk in k]
            pts = []
            for ax, g_ in ((0, (gy, gz)), (1, (gx, gz)), (2, (gx, gy))):
                u, v = np.meshgrid(*g_)
                for sg in (-1, 1):
                    p = np.zeros((u.size, 3))
                    p[:, ax] = sg
                    o = [i for i in range(3) if i != ax]
                    p[:, o[0]], p[:, o[1]] = u.ravel(), v.ravel()
                    pts.append(p)
            out.append((np.concatenate(pts) * s) @ R.T + pos)
        elif t in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
            r, h = s[0], s[1]
            na = max(12, int(2 * np.pi * r / step))
            nz = max(2, int(2 * h / step) + 1)
            a = np.linspace(0, 2 * np.pi, na, endpoint=False)
            z = np.linspace(-h, h, nz)
            A, Z = np.meshgrid(a, z)
            side = np.stack([r * np.cos(A).ravel(), r * np.sin(A).ravel(), Z.ravel()], 1)
            rr = np.linspace(0, r, max(2, int(r / step) + 1))
            RR, AA = np.meshgrid(rr, a)
            cap = np.stack([(RR * np.cos(AA)).ravel(), (RR * np.sin(AA)).ravel(), np.zeros(RR.size)], 1)
            out.append(np.concatenate([side, cap + [0, 0, h], cap - [0, 0, h]]) @ R.T + pos)
        elif t == mujoco.mjtGeom.mjGEOM_SPHERE:
            u = np.random.default_rng(0).normal(size=(400, 3))
            out.append(u / np.linalg.norm(u, axis=1, keepdims=True) * s[0] + pos)
    return np.concatenate(out) if out else np.zeros((0, 3))


def oracle_marks(env, P, lab, names, near=0.015):
    """K9D-Sim's oracle planner: which of K9D's own segments (lab over the first-frame points P) belong to which named
    object (a segment goes to the object most of its points lie on)."""
    pts, own = [], []
    for j, n in enumerate(names):
        D = dense_points(env, n)
        pts.append(D)
        own.append(np.full(len(D), j))
    tree = cKDTree(np.concatenate(pts))
    own = np.concatenate(own)
    d, ix = tree.query(P, k=1)
    vl = np.where(d < near, own[ix], -1)
    marks = {n: [] for n in names}
    for k in np.unique(lab):
        if k < 0:
            continue
        m = lab == k
        if m.sum() < 5:
            continue
        vals, cnt = np.unique(vl[m], return_counts=True)
        best = vals[np.argmax(cnt)]
        if best >= 0 and cnt.max() > 0.5 * m.sum():
            marks[names[best]].append(int(k))
    return marks


def sim_recorder(env, key, ep, instruction, outdir):
    """The benchmark's episode recorder with a caption sized for larger frames (the instruction wrapped to the width)."""
    import krecord, subprocess, cv2

    class SimRecorder(krecord.Recorder):
        def __init__(self, env, key, ep, instruction, outdir=None):
            self.env, self.key, self.ep, self.instr = env, key, ep, instruction or ""
            self.every = int(os.environ.get("K9D_RECORD_EVERY", "1"))
            self.res = int(os.environ.get("K9D_RECORD_RES", "480"))
            self.k, self.step_label, self.frames = 0, "", 0
            os.makedirs(outdir, exist_ok=True)
            self.path = os.path.join(outdir, f"{key}-ep{ep:02d}.mp4")
            self.fs = max(0.45, 0.34 * self.res / 192)
            self.lh = int(22 * self.fs / 0.45)
            self.lines = self._wrap(self.instr)
            self.bar = self.lh * (len(self.lines) + 1) + 8
            self.W, self.H = 2 * self.res, self.res + self.bar
            self.H += self.H % 2
            self.p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                       "-s", f"{self.W}x{self.H}", "-r", os.environ.get("K9D_RECORD_FPS", "20"), "-i", "-",
                                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                                       self.path], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
            self.grab(force=True)

        def _wrap(self, text):
            words, lines, cur = text.split(), [], ""
            for w in words:
                t = (cur + " " + w).strip()
                if cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, self.fs, 1)[0][0] > 2 * self.res - 12 and cur:
                    lines.append(cur)
                    cur = w
                else:
                    cur = t
            return lines + ([cur] if cur else [])

        def _caption(self, img, t):
            bar = np.zeros((self.H - img.shape[0], self.W, 3), np.uint8)
            y = self.lh
            for ln in self.lines:
                cv2.putText(bar, ln, (6, y), cv2.FONT_HERSHEY_SIMPLEX, self.fs, (255, 255, 255), 1, cv2.LINE_AA)
                y += self.lh
            cv2.putText(bar, f"K9D-Sim scene {self.key.split('-')[-1]} | step {t} | {self.step_label}", (6, y),
                        cv2.FONT_HERSHEY_SIMPLEX, self.fs * 0.9, (190, 220, 255), 1, cv2.LINE_AA)
            return np.concatenate([bar, img], 0)

    return SimRecorder(env, key, ep, instruction, outdir)


def run(seed, n_objects=40, n_task=2, max_steps=None, video=None, receptacle="basket", log=print, keep=None):
    _log = log
    sink = {}

    def log(*a):
        _log(*a)
        if sink.get("rec") is not None:
            sink["rec"].on_log(" ".join(str(x) for x in a))
    import perceive as pc
    from libero.libero.envs import OffScreenRenderEnv
    import official_eval as oe
    import vfirst, vground, krecord
    from skills import Done, OutOfTime, SkillError, Arm
    S = scn.make_scene(seed, n_objects=n_objects, n_task=n_task, receptacle=receptacle)
    work = keep or tempfile.mkdtemp(prefix="k9dsim_")
    os.makedirs(work, exist_ok=True)
    bddl = os.path.join(work, f"scene_{seed}.bddl")
    open(bddl, "w").write(S["bddl"])
    json.dump({k: v for k, v in S.items() if k != "bddl"}, open(os.path.join(work, f"scene_{seed}.json"), "w"), indent=1)
    log(f"K9D-Sim scene {seed}: {len(S['objects'])} objects on the table + {' + '.join(S['receptacles'])} | task: {S['instruction']}")
    env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=256, camera_widths=256, camera_depths=True)
    env.seed(seed)
    env.reset()
    # several contact points between flat faces (a can standing on the table): without it a cylinder resting on a box
    # gets one contact point that hops round its rim, and it skates off (seen)
    env.env.sim.model._model.opt.enableflags |= int(mujoco.mjtEnableBit.mjENBL_MULTICCD)
    pc.quiet_cameras(env)
    for _ in range(oe.NUM_STEPS_WAIT):
        obs, _, _, _ = env.step(DUMMY)
    obs = pc.render_obs(env)
    key = f"k9dsim-{seed}"
    ff = os.path.join(work, "ff")
    vfirst.save_first_frame(env, obs, key, ff)
    Z = np.load(os.path.join(ff, key + ".npz"))
    E = env.env
    names = list(E.objects_dict)
    marks = oracle_marks(env, Z["P"], Z["lab"], names)
    plan = {"entities": {}, "steps": []}
    rsym = {}
    for rk in S["receptacles"]:
        rsym[rk] = rk.upper()
        plan["entities"][rk.upper()] = dict(kind=rk, marks=marks.get(f"{rk}_1", []))
    for i, oid in enumerate(S["task"]):
        n = S["names"][oid]
        sym = "T%d" % (i + 1)
        plan["entities"][sym] = dict(kind=catalog.kind_of(oid), marks=marks.get(n, []))
        rk = S["dest"][oid]
        plan["steps"] += [["pick", sym], ["place_in" if rk == "basket" else "place_on", rsym[rk]]]
    missing = [s for s, e in plan["entities"].items() if not e["marks"]]
    log(f"  oracle plan: {json.dumps(plan['steps'])}; segments per thing: "
        + ", ".join(f"{s}={len(e['marks'])}" for s, e in plan["entities"].items()))
    json.dump(plan, open(os.path.join(work, f"plan_{seed}.json"), "w"), indent=1)
    res = dict(seed=seed, instruction=S["instruction"], objects=len(S["objects"]), success=False, error=None)
    if missing:
        res["error"] = f"not seen in the first frame: {missing}"
        env.close()
        return res
    refs = vground.reference(os.path.join(ff, key + ".npz"), plan)
    max_steps = max_steps or 350 * n_task
    rec = None
    prev_cb = Arm.frame_cb
    if video:
        os.environ.setdefault("K9D_RECORD_DIR", video)
        rec = sim_recorder(env, key, 0, S["instruction"], outdir=video)
        sink["rec"] = rec
        Arm.frame_cb = rec.on_step
    t0 = time.time()
    try:
        oe.k9d_policy(env, obs, plan, refs, max_steps, log)
        res["error"] = "plan finished, goal not met"
    except Done:
        res["success"] = True
    except OutOfTime:
        res["error"] = "out of steps"
    except SkillError as e:
        res["error"] = f"skill: {e}"
    except Exception as e:
        res["error"] = f"crash: {type(e).__name__}: {e}"
        res["trace"] = traceback.format_exc()[-1500:]
    Arm.frame_cb = prev_cb
    if rec is not None:
        sink["rec"] = None
        rec.finish(res["success"], res["error"])
        res["video"] = rec.path
    res["secs"] = round(time.time() - t0, 1)
    log(f"K9D-Sim scene {seed}: {'OK' if res['success'] else 'FAIL'} {res['error'] or ''} ({res['secs']} s)")
    env.close()
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--objects", type=int, default=40)
    ap.add_argument("--task", type=int, default=2)
    ap.add_argument("--steps", type=int, default=None)
    ap.add_argument("--video", default=None)
    ap.add_argument("--receptacle", default="basket")
    ap.add_argument("--work", default=None)
    a = ap.parse_args()
    r = run(a.seed, a.objects, a.task, a.steps, a.video, a.receptacle, keep=a.work)
    print(json.dumps({k: v for k, v in r.items() if k != "trace"}))
    if r.get("trace"):
        print(r["trace"])
