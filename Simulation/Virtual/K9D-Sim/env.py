"""K9D-Sim as a plain environment, for any policy (a VLA model, a script, K9D):

    from env import make_env
    env, task = make_env(seed=4, n_objects=45, n_task=2, receptacle="both")
    obs = env.reset_scene()                 # settled scene, first observation
    obs, reward, done, info = env.step(action)   # action: 7 numbers (hand move xyz, turn xyz, gripper), 20 Hz

The observation is LIBERO's: agentview_image and robot0_eye_in_hand_image (256 x 256 colour, plus depth when asked),
robot0_eef_pos, robot0_eef_quat, robot0_gripper_qpos, robot0_joint_pos (object poses, which LIBERO also returns,
are left out unless privileged=True). `done` is True when the task's goal holds
(LIBERO's own predicates). task = dict(instruction=..., objects=[...], bddl=path).
"""
import os, sys, tempfile
os.environ.setdefault("MUJOCO_GL", "egl")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mujoco
import scene as scn

DUMMY = [0.0] * 6 + [-1.0]


SENSOR_KEYS = ("agentview_image", "robot0_eye_in_hand_image", "agentview_depth", "robot0_eye_in_hand_depth",
               "robot0_eef_pos", "robot0_eef_quat", "robot0_gripper_qpos", "robot0_joint_pos")


def sensors_only(obs):
    """What a real robot would have: the two cameras and its own state (LIBERO also returns every object's pose
    relative to the hand; those keys are dropped here)."""
    return {k: v for k, v in obs.items() if k in SENSOR_KEYS}


def make_env(seed=1, n_objects=40, n_task=2, receptacle="basket", depth=False, size=256, workdir=None, privileged=False):
    from libero.libero.envs import OffScreenRenderEnv
    S = scn.make_scene(seed, n_objects=n_objects, n_task=n_task, receptacle=receptacle)
    wd = workdir or tempfile.mkdtemp(prefix="k9dsim_env_")
    os.makedirs(wd, exist_ok=True)
    path = os.path.join(wd, f"scene_{seed}.bddl")
    open(path, "w").write(S["bddl"])
    env = OffScreenRenderEnv(bddl_file_name=path, camera_heights=size, camera_widths=size, camera_depths=depth)
    env.seed(seed)

    raw_step = env.step

    def step(action):
        obs, r, d, info = raw_step(action)
        return (obs if privileged else sensors_only(obs)), r, d, info

    def reset_scene(settle=10):
        env.reset()
        env.env.sim.model._model.opt.enableflags |= int(mujoco.mjtEnableBit.mjENBL_MULTICCD)
        obs = None
        for _ in range(settle):
            obs, _, _, _ = step(DUMMY)
        return obs
    env.step = step
    env.reset_scene = reset_scene
    task = dict(instruction=S["instruction"], objects=S["objects"], task_objects=S["task"], bddl=path, seed=seed)
    return env, task


if __name__ == "__main__":
    import numpy as np
    env, task = make_env(seed=4, n_objects=30, n_task=1)
    obs = env.reset_scene()
    print(task["instruction"], {k: np.shape(v) for k, v in obs.items() if "image" in k or "robot0" in k})
    for _ in range(20):
        obs, r, d, _ = env.step([0.0, 0.0, -0.2, 0.0, 0.0, 0.0, -1.0])     # move the hand down a little
    print("hand at", np.round(obs["robot0_eef_pos"], 3))
    env.close()
