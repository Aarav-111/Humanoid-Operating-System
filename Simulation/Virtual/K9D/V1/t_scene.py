import os, sys, time
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from libero.libero import benchmark, get_libero_path
from libero.libero.envs.env_wrapper import ControlEnv
import vscene

def make(suite, i):
    s = benchmark.get_benchmark_dict()[suite]()
    t = s.get_task(i)
    path = os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file)
    env = ControlEnv(bddl_file_name=path, has_renderer=False, has_offscreen_renderer=True, use_camera_obs=False, ignore_done=True,
                     camera_names=["agentview", "robot0_eye_in_hand"], camera_heights=128, camera_widths=128, camera_depths=True)
    return env, s, t

if __name__ == "__main__":
    suite, i, k = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    env, s, t = make(suite, i)
    env.reset(); env.set_init_state(s.get_task_init_states(i)[k])
    for _ in range(10): env.step([0]*6 + [-1])
    sim = env.env.sim
    t0 = time.time(); views = vscene.observe(sim, H=512); t1 = time.time()
    sc = vscene.Scene(sim, views); t2 = time.time()
    sc.segment(); t3 = time.time()
    print(f"render {t1-t0:.2f}s scene {t2-t1:.2f}s seg {t3-t2:.2f}s voxels {len(sc.P)} segs {len(sc.segs)} table {sc.table_z:.3f}")
    print(env.language_instruction)
    print(sc.table_text())
    for vi in range(2):
        cv2.imwrite(f"/tmp/som{vi}.png", cv2.cvtColor(sc.som(vi), cv2.COLOR_RGB2BGR))
