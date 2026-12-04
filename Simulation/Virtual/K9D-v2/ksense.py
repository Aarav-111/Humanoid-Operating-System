"""K9D-v2: what the policy may sense, and nothing else.

The inputs (as in K9D-v1):
  * the fixed camera's picture (agentview, 256 x 256), colour and depth
  * the wrist camera's picture (robot0_eye_in_hand, 256 x 256), colour and depth
  * the end-effector position (robot0_eef_pos: the grip site) and orientation (robot0_eef_quat: the hand)
  * the gripper's two finger positions (robot0_gripper_qpos)
  * the arm's joint angles as its encoders read them (robot0_joint_pos)
No segmentation, no object poses, names or shapes, no other simulator state.

Fixed setup facts (calibration, read once, not sensed): the cameras' focal lengths, the fixed camera's pose, how the
wrist camera is mounted on the hand, where the grip site sits on the hand, the robot model (link shapes and sizes,
joint ranges, the posture its controller holds) and where the robot stands. With K9D_JOINT_SENSE=0 the joint angles
are not read but worked out from the end-effector pose with that model (kobserve).
"""
import numpy as np
from scipy.spatial.transform import Rotation as Rot

WRIST, AGENT = "robot0_eye_in_hand", "agentview"


def _cam_pose(sim, cam):
    m = sim.model._model
    cid = m.camera(cam).id
    T = np.eye(4)
    T[:3, :3] = sim.data.cam_xmat[cid].reshape(3, 3) @ np.diag([1.0, -1.0, -1.0])     # OpenCV axes
    T[:3, 3] = sim.data.cam_xpos[cid]
    return T


class Calibration:
    """Fixed facts of the setup, taken once when the task's env is made (before the policy runs)."""

    def __init__(self, env):
        E = env.env
        sim = E.sim
        m = sim.model._model
        self.K = {}
        for cam in (AGENT, WRIST):
            cid = m.camera(cam).id
            H, W = getattr(E, "_cam_res", (E.camera_heights[0], E.camera_widths[0]))
            f = 0.5 * H / np.tan(float(m.cam_fovy[cid]) * np.pi / 360)
            self.K[cam] = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])
        self.T_agent = _cam_pose(sim, AGENT)                       # the fixed camera does not move
        rob = E.robots[0]
        hand = rob.robot_model.eef_name
        Th = np.eye(4)
        Th[:3, :3] = sim.data.get_body_xmat(hand)
        Th[:3, 3] = sim.data.get_body_xpos(hand)
        self.T_hand_cam = np.linalg.inv(Th) @ _cam_pose(sim, WRIST)  # how the wrist camera sits on the hand
        sid = rob.eef_site_id
        Rs = sim.data.site_xmat[sid].reshape(3, 3)
        self.R_hand_site = Th[:3, :3].T @ Rs                          # the grip site's axes on the hand
        self.p_hand_site = Th[:3, :3].T @ (sim.data.site_xpos[sid] - Th[:3, 3])
        self.base_pos = np.asarray(rob.base_pos, float).copy()       # where the robot stands
        self.init_qpos = np.asarray(rob.init_qpos, float).copy()     # the posture its controller holds


class Sensors:
    """The policy's only window on the world besides the two pictures."""

    def __init__(self, env):
        self.env = env
        self.E = env.env
        self.calib = Calibration(env)

    def _obs(self, name):
        return np.asarray(self.E._observables[name].obs, float).copy()

    def eef_pos(self):
        return self._obs("robot0_eef_pos")

    def hand_R(self):
        return Rot.from_quat(self._obs("robot0_eef_quat")).as_matrix()       # xyzw

    def grip_R(self):
        """The grip site's orientation (the hand's, turned by the fixed site axes)."""
        return self.hand_R() @ self.calib.R_hand_site

    def gripper_qpos(self):
        return self._obs("robot0_gripper_qpos")

    def joint_pos(self):
        """The arm's 7 joint angles as its joint encoders read them (robot0_joint_pos), as in K9D-v1. Every real arm
        has these; LIBERO's own baseline policies take them as input. (K9D_JOINT_SENSE=0: not read, worked out instead.)"""
        return self._obs("robot0_joint_pos")

    def wrist_T(self):
        """The wrist camera's pose now: the hand's pose (end-effector sensors) times its fixed mount."""
        Rh = self.hand_R()
        ph = self.eef_pos() - Rh @ self.calib.p_hand_site
        Th = np.eye(4)
        Th[:3, :3], Th[:3, 3] = Rh, ph
        return Th @ self.calib.T_hand_cam

    def cam_T(self, cam):
        return self.calib.T_agent.copy() if cam == AGENT else self.wrist_T()

    def cam_K(self, cam):
        return self.calib.K[cam].copy()


_CURRENT = {}


def of(env):
    """The Sensors of this env (made once per env)."""
    k = id(env)
    if k not in _CURRENT:
        _CURRENT.clear()
        _CURRENT[k] = Sensors(env)
    return _CURRENT[k]
