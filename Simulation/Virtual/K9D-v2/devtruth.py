"""DEVELOPMENT ONLY (never used by the policy or the official run): a development round like devround.py, and after
each episode the simulator's own record of the goal's On/In pairs (how far apart their middles are), so that a fix
can be judged on WHY an episode failed. The policy itself runs exactly as in the official evaluation.

  K9D_PLANS=plans_final.json python devtruth.py SEED suite-task,suite-task,...
"""
import os, sys, time
os.environ.setdefault("MUJOCO_GL", "egl")
import multiprocessing as mp
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official_eval as oe

_orig = oe.k9d_policy


def _truth(env, log):
    E = env.env
    try:
        goal = E.parsed_problem["goal_state"]
    except Exception:
        return
    for st in goal:
        try:
            ok = bool(E._eval_predicate(st))
        except Exception as ex:
            ok = f"? ({ex})"
        msg = f"  TRUTH {' '.join(st)}: holds={ok}"
        if len(st) == 2:
            try:
                qs_ = []
                for jn_ in E.object_sites_dict[st[1]].joints:
                    qs_.append(float(E.sim.data.qpos[E.sim.model.get_joint_qpos_addr(jn_)]))
                msg += " | joint " + ", ".join(f"{q_:.4f}" for q_ in qs_)
            except Exception as ex_:
                msg += f" | (joint ? {type(ex_).__name__})"
        if len(st) == 3:
            a, b = st[1], st[2]
            ida = E.obj_body_id.get(a)
            nb = b if b in E.obj_body_id else next((k for k in E.obj_body_id if b.startswith(k)), None)
            if ida is not None and nb is not None:
                pa = E.sim.data.body_xpos[ida]
                pb = E.sim.data.body_xpos[E.obj_body_id[nb]]
                d = pa[:2] - pb[:2]
                msg += (f" | {a} vs {nb}: xy apart {np.linalg.norm(d) * 100:.1f} cm (dx {d[0] * 100:.1f}, dy {d[1] * 100:.1f}),"
                        f" dz {(pa[2] - pb[2]) * 100:.1f} cm")
                zax = E.sim.data.body_xmat[ida].reshape(3, 3)[:, 2]
                msg += f" | {a} at ({pa[0]:.3f},{pa[1]:.3f},{pa[2]:.3f}) tilted {np.degrees(np.arccos(np.clip(zax[2], -1, 1))):.0f} deg"
            elif ida is not None:
                # a region of a fixture or of the table: where the thing is, and the region's box
                pa = E.sim.data.body_xpos[ida]
                zax = E.sim.data.body_xmat[ida].reshape(3, 3)[:, 2]
                msg += f" | {a} at ({pa[0]:.3f},{pa[1]:.3f},{pa[2]:.3f}) tilted {np.degrees(np.arccos(np.clip(zax[2], -1, 1))):.0f} deg"
                try:
                    site = E.sim.model.site_name2id(b)
                    sp = E.sim.data.site_xpos[site]
                    ss = E.sim.model.site_size[site]
                    msg += (f" | region {b} centre ({sp[0]:.3f},{sp[1]:.3f},{sp[2]:.3f}) half-size "
                            f"({ss[0]:.3f},{ss[1]:.3f},{ss[2]:.3f})")
                except Exception:
                    pass
        log(msg)
    if os.environ.get("K9D_DEV_END_CONTACTS"):
        # DEVELOPMENT ONLY: every contact touching a body whose name contains the given word(s), with its force
        try:
            import mujoco as _mj
            m_, d_ = E.sim.model._model, E.sim.data._data
            words = os.environ["K9D_DEV_END_CONTACTS"].split(",")
            f6 = np.zeros(6)
            for ci in range(d_.ncon):
                c_ = d_.contact[ci]
                b1 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[c_.geom1])) or ""
                b2 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[c_.geom2])) or ""
                if not any(w in b1 or w in b2 for w in words):
                    continue
                g1 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, c_.geom1) or str(c_.geom1)
                g2 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, c_.geom2) or str(c_.geom2)
                _mj.mj_contactForce(m_, d_, ci, f6)
                log(f"  CONTACT {b1}/{g1} - {b2}/{g2} at ({c_.pos[0]:.3f},{c_.pos[1]:.3f},{c_.pos[2]:.3f}) "
                    f"normal ({c_.frame[0]:.2f},{c_.frame[1]:.2f},{c_.frame[2]:.2f}) force {f6[0]:.1f} N")
        except Exception as ex:
            log(f"  (contacts: {ex})")


def _wrapped(env, obs, plan, refs, max_steps, log):
    try:
        return _orig(env, obs, plan, refs, max_steps, log)
    finally:
        _truth(env, log)


oe.k9d_policy = _wrapped

# DEVELOPMENT ONLY: where every object truly is whenever the hand opens or closes (a timeline of grasps and releases)
if os.environ.get("K9D_DEV_GRIP_TRUTH", "1") != "0":
    import skills as _sk
    _orig_set_grip = _sk.Arm.set_grip

    def _set_grip_logged(self, close, *a, **k):
        r = _orig_set_grip(self, close, *a, **k)
        try:
            E = self.E
            gp = self.pos()
            near = []
            for n_, i_ in E.obj_body_id.items():
                p_ = E.sim.data.body_xpos[i_]
                if np.linalg.norm(p_[:2] - gp[:2]) < 0.15:
                    near.append(f"{n_} ({p_[0]:.3f},{p_[1]:.3f},{p_[2]:.3f})")
            qerr = ""
            try:
                qt = E.sim.data.qpos[E.robots[0]._ref_joint_pos_indexes]
                qe = self.qnow()
                qerr = f"; worked-out joints off by {np.degrees(np.max(np.abs(qe - qt))):.1f} deg (elbow {np.degrees(qe[3] - qt[3]):.1f})"
            except Exception:
                pass
            self.log(f"    (dev) grip {'closed' if close else 'opened'} t={self.t} hand ({gp[0]:.3f},{gp[1]:.3f},{gp[2]:.3f}) "
                     f"opening {self.opening() * 1000:.1f} mm; near: {'; '.join(near) or 'nothing'}{qerr}")
            if close and os.environ.get("K9D_DEV_CONTACTS"):
                # DEVELOPMENT ONLY: which finger geoms touch which object geoms, where, and the contact normal; plus the
                # touched object's yaw (to tell how a grip sits on a thing's shape)
                import mujoco as _mj
                m_, d_ = E.sim.model._model, E.sim.data._data
                roots = {i_: n_ for n_, i_ in E.obj_body_id.items()}

                def _root(b):
                    while b != 0 and b not in roots:
                        b = m_.body_parentid[b]
                    return b
                cl = []
                for ci in range(d_.ncon):
                    c_ = d_.contact[ci]
                    g1, g2 = c_.geom1, c_.geom2
                    n1 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, g1) or f"g{g1}"
                    n2 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, g2) or f"g{g2}"
                    for fa, fb, gb in ((n1, n2, g2), (n2, n1, g1)):
                        if "finger" in fa:
                            rb = _root(m_.geom_bodyid[gb])
                            if rb in roots:
                                rel = c_.pos - E.sim.data.body_xpos[rb]
                                cl.append(f"{fa.replace('gripper0_', '')}->{roots[rb]}:{fb} rel ({rel[0]:.3f},{rel[1]:.3f},{rel[2]:.3f}) n ({c_.frame[0]:.2f},{c_.frame[1]:.2f},{c_.frame[2]:.2f})")
                for n_, i_ in E.obj_body_id.items():
                    if any(f"->{n_}:" in x for x in cl):
                        q_ = E.sim.data.body_xquat[i_]
                        yaw_ = np.degrees(np.arctan2(2 * (q_[0] * q_[3] + q_[1] * q_[2]), 1 - 2 * (q_[2] ** 2 + q_[3] ** 2)))
                        cl.append(f"{n_} quat ({q_[0]:.3f},{q_[1]:.3f},{q_[2]:.3f},{q_[3]:.3f}) yaw {yaw_:.0f}")
                self.log("    (dev) contacts: " + (" | ".join(cl[:10]) or "none"))
        except Exception:
            pass
        return r

    _sk.Arm.set_grip = _set_grip_logged

# DEVELOPMENT ONLY: a step-by-step trace of the hand and the true pose of the thing nearest to it (K9D_DEV_STEP_TRACE=N:
# every N steps), to see when and how something held starts to slip
if os.environ.get("K9D_DEV_STEP_TRACE"):
    import skills as _sk2
    _orig_step = _sk2.Arm.step
    _every = int(os.environ.get("K9D_DEV_STEP_TRACE", "2"))

    def _step_traced(self, *a, **k):
        r = _orig_step(self, *a, **k)
        try:
            if self.t % _every == 0:
                E = self.E
                gp = self.pos()
                best = None
                for n_, i_ in E.obj_body_id.items():
                    p_ = E.sim.data.body_xpos[i_]
                    d_ = float(np.linalg.norm(p_ - gp))
                    if best is None or d_ < best[0]:
                        best = (d_, n_, p_.copy(), E.sim.data.body_xmat[i_].reshape(3, 3)[:, 2].copy())
                d_, n_, p_, zax = best
                rel = p_ - gp
                Rh = self.rot()
                hz = Rh[:, 2]
                print(f"    (dev) t={self.t} hand ({gp[0]:.3f},{gp[1]:.3f},{gp[2]:.3f}) open {self.opening() * 1000:.1f} mm "
                      f"hand-tilt {np.degrees(np.arccos(np.clip(-hz[2], -1, 1))):.1f} yaw {np.degrees(self.yaw()):.0f} | "
                      f"{n_} rel ({rel[0] * 100:.1f},{rel[1] * 100:.1f},{rel[2] * 100:.1f}) cm tilt "
                      f"{np.degrees(np.arccos(np.clip(zax[2], -1, 1))):.0f}", flush=True)
                if os.environ.get("K9D_DEV_STEP_CONTACTS") and (self.grip > 0 or os.environ.get("K9D_DEV_STEP_CONTACTS") == "2"):
                    # finger contacts in the hand's frame (mm) with normal and force: how a pinch sits and creeps
                    import mujoco as _mj
                    m_, d_ = E.sim.model._model, E.sim.data._data
                    out_ = []
                    f6 = np.zeros(6)
                    for ci in range(d_.ncon):
                        c_ = d_.contact[ci]
                        n1 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, c_.geom1) or ""
                        n2 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, c_.geom2) or ""
                        fn = n1 if "finger" in n1 else (n2 if "finger" in n2 else None)
                        if fn is None or ("finger" in n1 and "finger" in n2):
                            continue
                        _mj.mj_contactForce(m_, d_, ci, f6)
                        pl = (c_.pos - gp) @ Rh
                        nl = c_.frame[:3] @ Rh
                        og_ = c_.geom2 if fn == n1 else c_.geom1
                        ob_ = (_mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[og_])) or "?")[:44] + "/" + (_mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_GEOM, og_) or str(og_))[-12:]
                        out_.append(f"{'L' if 'left' in fn or 'finger1' in fn else 'R'} ({pl[0] * 1000:.0f},{pl[1] * 1000:.0f},{pl[2] * 1000:.0f}) "
                                    f"n({nl[0]:.2f},{nl[1]:.2f},{nl[2]:.2f}) f{f6[0]:.1f}/{np.hypot(f6[1], f6[2]):.1f} {ob_}")
                    print("        contacts: " + (" | ".join(out_[:6]) or "none"), flush=True)
                    if os.environ.get("K9D_DEV_ROBOT_CONTACTS"):
                        # (development: everything the robot itself touches, by link)
                        rc = []
                        for ci in range(d_.ncon):
                            c_ = d_.contact[ci]
                            b1 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[c_.geom1])) or "?"
                            b2 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[c_.geom2])) or "?"
                            r1, r2 = b1.startswith(("robot0", "gripper0")), b2.startswith(("robot0", "gripper0"))
                            if r1 == r2:
                                continue
                            _mj.mj_contactForce(m_, d_, ci, f6)
                            rb_, ob_ = (b1, b2) if r1 else (b2, b1)
                            rc.append(f"{rb_[-14:]}~{ob_[:30]} at ({c_.pos[0]:.3f},{c_.pos[1]:.3f},{c_.pos[2]:.3f}) f{f6[0]:.1f}")
                        if rc:
                            print("        robot touches: " + " | ".join(rc[:5]), flush=True)
                    if os.environ.get("K9D_DEV_STEP_CONTACTS") == "3":
                        # (also: what the thing nearest to the hand touches, other than the fingers)
                        oth = []
                        for ci in range(d_.ncon):
                            c_ = d_.contact[ci]
                            b1 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[c_.geom1])) or "?"
                            b2 = _mj.mj_id2name(m_, _mj.mjtObj.mjOBJ_BODY, int(m_.geom_bodyid[c_.geom2])) or "?"
                            if (b1.startswith(n_)) == (b2.startswith(n_)):
                                continue
                            ob_ = b2 if b1.startswith(n_) else b1
                            if "finger" in ob_:
                                continue
                            _mj.mj_contactForce(m_, d_, ci, f6)
                            oth.append(f"{ob_[:40]} at ({c_.pos[0]:.3f},{c_.pos[1]:.3f},{c_.pos[2]:.3f}) f{f6[0]:.1f}")
                        if oth:
                            print("        it touches: " + " | ".join(oth[:5]), flush=True)
        except Exception:
            pass
        return r

    _sk2.Arm.step = _step_traced

_orig_rgb = oe.k9d_policy_rgb


def _wrapped_rgb(env, obs, plan, max_steps, log, ffdir, key, holder):
    try:
        return _orig_rgb(env, obs, plan, max_steps, log, ffdir, key, holder)
    finally:
        _truth(env, log)


oe.k9d_policy_rgb = _wrapped_rgb


def one(item):
    suite, task, seed, logdir = item
    os.environ["K9D_EPISODE_LOGS"] = logdir
    return oe.run_task((suite, task, [0], os.environ.get("K9D_PLANS", "plans_final.json"), os.path.join(oe.HERE, "practice"), seed, False))[0]


if __name__ == "__main__":
    seed = int(sys.argv[1]); items = sys.argv[2].split(",")
    logdir = os.environ.get("K9D_DEVLOGS", f"/tmp/devtruth_{seed}"); os.makedirs(logdir, exist_ok=True)
    jobs = [(it.rsplit("-", 1)[0], int(it.rsplit("-", 1)[1]), seed, logdir) for it in items]
    t0 = time.time(); ok = 0
    with mp.Pool(int(os.environ.get("K9D_DEV_WORKERS", "2")), maxtasksperchild=1) as pool:
        for r in pool.imap(one, jobs):
            ok += r["success"]
            print(f"{'OK  ' if r['success'] else 'FAIL'} {r['suite']}-{r['task']}: {r['instruction'][:62]}" + ("" if r["success"] else f" | {r['error'][:60]}"), flush=True)
    print(f"{ok}/{len(jobs)} in {time.time() - t0:.0f}s (logs in {logdir})")

# DEVELOPMENT ONLY: track named bodies' true poses every N steps (K9D_DEV_TRACK="name1,name2:N"), e.g. to see when a
# thing put down tips over
if os.environ.get("K9D_DEV_TRACK"):
    import skills as _sk3
    _orig_step3 = _sk3.Arm.step
    _spec = os.environ["K9D_DEV_TRACK"]
    _names3 = _spec.split(":")[0].split(",")
    _every3 = int(_spec.split(":")[1]) if ":" in _spec else 5

    def _step_tracked(self, *a, **k):
        r = _orig_step3(self, *a, **k)
        try:
            if self.t % _every3 == 0:
                E = self.E
                out = []
                for n_, i_ in E.obj_body_id.items():
                    if any(n_.startswith(w) for w in _names3):
                        p_ = E.sim.data.body_xpos[i_]
                        zax = E.sim.data.body_xmat[i_].reshape(3, 3)[:, 2]
                        out.append(f"{n_} ({p_[0]:.3f},{p_[1]:.3f},{p_[2]:.3f}) tilt {np.degrees(np.arccos(np.clip(zax[2], -1, 1))):.0f}")
                gp = self.pos()
                print(f"    (track) t={self.t} hand ({gp[0]:.3f},{gp[1]:.3f},{gp[2]:.3f}) open {self.opening() * 1000:.0f} | "
                      + " | ".join(out), flush=True)
        except Exception:
            pass
        return r

    _sk3.Arm.step = _step_tracked
