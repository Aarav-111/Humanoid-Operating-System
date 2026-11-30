"""Product reference cards, built ONCE from the ORIGINAL LIBERO task scenes (the scenes VLA models are trained on;
none of the LIBERO-PRO perturbed test suites): a picture of each movable object named in those tasks, with its name.
This is training-time data (like a VLA's fine-tuning demos); at test time the planner only compares what the robot's
cameras see with these cards."""
import os, sys
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, cv2
from scipy.spatial.transform import Rotation as Rot
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from libero.libero import benchmark, get_libero_path
from libero.libero.envs import OffScreenRenderEnv
from lpscene import object_points
from lpplan import words

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog")


def look(sim, cam, target, d, el, az, res=320):
    m = sim.model._model
    cid = m.camera(cam).id
    a, e = np.radians(az), np.radians(el)
    f = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), -np.sin(e)])
    pos = target - d * f
    zc = -f
    xc = np.cross(f, [0, 0, 1.0]); xc /= np.linalg.norm(xc)
    yc = np.cross(zc, xc)
    q = Rot.from_matrix(np.stack([xc, yc, zc], 1)).as_quat()
    m.cam_pos[cid] = pos
    m.cam_quat[cid] = [q[3], q[0], q[1], q[2]]
    m.cam_fovy[cid] = 40.0
    sim.forward()
    rgb = sim.render(camera_name=cam, width=res, height=res)[::-1]
    return rgb


def main():
    os.makedirs(OUT, exist_ok=True)
    seen = {}
    bd = benchmark.get_benchmark_dict()
    for suite in ("libero_object", "libero_10", "libero_goal", "libero_spatial"):
        s = bd[suite]()
        for i in range(10):
            t = s.get_task(i)
            env = OffScreenRenderEnv(bddl_file_name=os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file),
                                     camera_heights=64, camera_widths=64)
            env.seed(0); env.reset(); env.set_init_state(s.get_task_init_states(i)[0])
            for _ in range(5):
                env.step([0] * 6 + [-1])
            sim = env.env.sim
            m = sim.model._model
            cam = "frontview" if "frontview" in [m.camera(k).name for k in range(m.ncam)] else "agentview"
            if m.cam_bodyid[m.camera(cam).id] != 0:
                cam = "agentview"
            for n, o in env.env.objects_dict.items():
                cls = type(o).__name__
                if cls in seen:
                    continue
                P = object_points(env, n)
                lo, hi = P.min(0), P.max(0)
                c = (lo + hi) / 2
                size = float(np.max(hi - lo))
                if size > 0.3:
                    continue
                tiles = []
                for az in (180.0, 90.0):
                    rgb = look(sim, cam, c, 0.12 + 1.6 * size, 25.0, az)
                    tiles.append(cv2.resize(rgb, (192, 192), interpolation=cv2.INTER_AREA))
                seen[cls] = (words(cls), np.concatenate(tiles, 1))
                print(suite, i, cls, flush=True)
            env.close()
    names = sorted(seen)
    cols = 3
    rows = int(np.ceil(len(names) / cols))
    W, H = 384, 192 + 26
    sheet = np.full((rows * H, cols * W, 3), 255, np.uint8)
    for j, cls in enumerate(names):
        r, c = divmod(j, cols)
        label, im = seen[cls]
        sheet[r * H:r * H + 192, c * W:(c + 1) * W] = im
        cv2.putText(sheet, label, (c * W + 6, r * H + 192 + 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(os.path.join(OUT, "catalog.png"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    print(len(names), "cards")


if __name__ == "__main__":
    main()
