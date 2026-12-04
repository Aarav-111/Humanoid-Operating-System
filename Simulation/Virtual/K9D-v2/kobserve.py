"""K9D-v2: the arm's joint angles without joint sensors.

The policy senses only the end-effector pose and the finger positions (as OpenVLA-OFT / pi0 do on LIBERO). Joint angles
are still needed for the robot's own shape (to leave it out of the pictures) and for reach and wrist-range checks. A
7-joint arm has one free direction (the elbow can swing while the hand stays put), so the pose alone does not fix them.

How they are worked out (a model-based observer, as a real robot without encoders would do it):
  * a copy of the robot's own model (fixed facts: its links, masses, joint damping), with contacts switched off,
  * driven by the very commands the policy sends, through the same controller (OSC_POSE, its fixed gains and home
    posture: the same software that runs on the robot), so the free elbow direction moves as the real arm's does,
  * after every step pulled onto the sensed hand pose by the smallest joint change that matches it (the elbow
    direction is left to the model).
Nothing of the simulator's own state is read: the copy starts from the home posture worked out for the sensed hand
pose at the first step, and the objects in the copy are kept frozen far from the arm (no contacts anyway).
"""
import copy
import numpy as np
import mujoco
from scipy.spatial.transform import Rotation as Rot

_REG = {}


def new_episode(env):
    """Forget the observer of the previous episode (call at the start of every policy run)."""
    _REG.pop(id(env), None)


def get(env):
    return _REG.get(id(env))


def make(env, q0):
    ob = JointObserver(env, q0)
    _REG.clear()
    _REG[id(env)] = ob
    return ob


class JointObserver:
    def __init__(self, env, q0):
        from robosuite.utils.binding_utils import MjSim
        from robosuite.controllers import controller_factory
        import ksense
        E = env.env
        rob = E.robots[0]
        self.sense = ksense.of(env)
        m0 = E.sim.model._model
        m = copy.deepcopy(m0)
        m.opt.disableflags |= int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
        self.sim = MjSim(m)
        self.m, self.d = self.sim.model._model, self.sim.data._data
        self.qi = np.array(rob._ref_joint_pos_indexes)
        self.vi = np.array(rob._ref_joint_vel_indexes)
        self.gq = np.array(rob._ref_gripper_joint_pos_indexes)
        self.gv = np.array(rob._ref_gripper_joint_vel_indexes)
        self.act = np.array(rob._ref_joint_actuator_indexes)
        self.tlo, self.thi = (np.asarray(x, float) for x in rob.torque_limits)
        self.nsub = int(round(E.control_timestep / E.model_timestep))
        # everything that is not the robot: kept where the model puts it, still (no contacts in the copy)
        oq, ov = [], []
        for j in range(m.njnt):
            b = m.body(m.jnt_bodyid[j]).name
            if b.startswith("robot0_") or b.startswith("gripper0_") or b.startswith("mount0"):
                continue
            a, n = int(m.jnt_qposadr[j]), {0: 7, 1: 4}.get(int(m.jnt_type[j]), 1)
            v, nv = int(m.jnt_dofadr[j]), {0: 6, 1: 3}.get(int(m.jnt_type[j]), 1)
            oq += list(range(a, a + n))
            ov += list(range(v, v + nv))
        self.oq, self.ov = np.array(oq, int), np.array(ov, int)
        self.d.qpos[:] = m.qpos0
        self.d.qvel[:] = 0
        self.d.qpos[self.qi] = q0
        self.d.qpos[self.gq] = self.sense.gripper_qpos()
        self.oq0 = self.d.qpos[self.oq].copy()
        mujoco.mj_forward(self.m, self.d)
        cfg = dict(rob.controller_config)
        cfg["sim"] = self.sim
        self.ctrl = controller_factory(cfg["type"], cfg)
        self.ctrl.update_initial_joints(np.asarray(self.sense.calib.init_qpos[: len(self.qi)], float))   # its home posture
        self.sid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_SITE, cfg["eef_name"])
        self.jp, self.jr = np.zeros((3, self.m.nv)), np.zeros((3, self.m.nv))
        jid = [int(self.m.dof_jntid[v]) for v in self.vi]
        self.lim = np.array([self.m.jnt_range[j] for j in jid], float)     # the joints' own ranges (robot model)
        self.last_moved = 0.0
        self.Mfull = np.zeros((self.m.nv, self.m.nv))
        self.steps = 0
        self.last_fix = (0.0, 0.0)

    def q(self):
        return self.d.qpos[self.qi].copy()

    def step(self, a):
        """One policy step of the copy: the same command through the same controller, then onto the sensed pose."""
        a = np.clip(np.asarray(a, float), -1, 1)
        arm_a = a[: self.ctrl.control_dim]
        gq = self.sense.gripper_qpos()
        for i in range(self.nsub):
            self.sim.forward()
            if i == 0:
                self.ctrl.set_goal(arm_a)
            tq = self.ctrl.run_controller()
            self.d.ctrl[self.act] = np.clip(tq, self.tlo, self.thi)
            self.d.qpos[self.gq] = gq
            self.d.qvel[self.gv] = 0
            mujoco.mj_step(self.m, self.d)
            if len(self.oq):
                self.d.qpos[self.oq] = self.oq0
                self.d.qvel[self.ov] = 0
        self.d.qpos[self.gq] = gq
        self.d.qvel[self.gv] = 0
        self.fix()
        self.steps += 1

    def fix(self, iters=12):
        """Onto the sensed hand pose: the smallest joint change (damped least squares, no elbow pull), small steps and
        the joints kept inside their ranges. When the real arm is held back by something it touches (pressing on a
        drawer, a cabinet), the copy - which touches nothing - runs ahead and has to be pulled back several cm; near a
        straight elbow an undamped step then blew up (seen: elbow 76 rad)."""
        p, R = self.sense.eef_pos(), self.sense.grip_R()
        lo, hi = self.lim[:, 0], self.lim[:, 1]
        ep = er = None
        moved = 0.0
        for _ in range(iters):
            mujoco.mj_kinematics(self.m, self.d)
            mujoco.mj_comPos(self.m, self.d)
            ep = p - self.d.site_xpos[self.sid]
            er = Rot.from_matrix(R @ self.d.site_xmat[self.sid].reshape(3, 3).T).as_rotvec()
            if np.linalg.norm(ep) < 1e-5 and np.linalg.norm(er) < 1e-4:
                break
            mujoco.mj_jacSite(self.m, self.d, self.jp, self.jr, self.sid)
            J = np.vstack([self.jp[:, self.vi], self.jr[:, self.vi]])
            # the correction the arm's own dynamics would make (mass-weighted): it undoes the copy's run-ahead along
            # the way it ran, so the free elbow direction does not drift while the real arm is held (min-norm did)
            mujoco.mj_fullM(self.m, self.Mfull, self.d.qM)
            Mi = np.linalg.inv(self.Mfull[np.ix_(self.vi, self.vi)])
            A = J @ Mi @ J.T
            dq = Mi @ J.T @ np.linalg.solve(A + 1e-5 * np.trace(A) * np.eye(6), np.concatenate([ep, er]))
            n = float(np.max(np.abs(dq)))
            if n > 0.15:
                dq *= 0.15 / n
            q = np.clip(self.d.qpos[self.qi] + dq, lo, hi)
            moved += float(np.max(np.abs(q - self.d.qpos[self.qi])))
            self.d.qpos[self.qi] = q
        if moved > 0.02:                       # pulled back a lot: the real arm was held; so is the copy's motion
            self.d.qvel[self.vi] = 0
        mujoco.mj_forward(self.m, self.d)
        self.last_fix = (float(np.linalg.norm(ep)), float(np.linalg.norm(er)))
        self.last_moved = moved
