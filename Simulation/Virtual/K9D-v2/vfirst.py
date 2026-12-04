"""Rule 1 (first-frame plan): the planner sees only the first camera frame of the test.

The first frame is what the robot's two cameras (fixed camera + hand camera, colour and depth) see at the policy's first
step of the task's first test episode, after the protocol's 10 waiting steps. official_eval.run_task saves it here in
capture mode (K9D_FIRST_FRAME_DIR), on exactly the code path of the real run; the real run checks at that episode that
its frame is bit-identical (frame_sha). Nothing else is ever shown to the planner: no other setup, no close-ups, no
reference pictures, no object names, no simulator state.

Saved per task (key = suite-task):
  key.npz      the segmented points of that frame (for finding the planner's entities again in every episode)
  key-v0.png   fixed camera: the frame as taken | the same frame with numbered segments (marks)
  key-v1.png   hand camera:  the frame as taken | the same frame with the marks
  key.json     instruction, segment table (what depth measured per mark), frame_sha
"""
import os, json, hashlib
import numpy as np, cv2
import perceive as pc


def frame_sha(obs):
    """Fingerprint of the cameras' frame (colour and depth of both cameras)."""
    h = hashlib.sha256()
    for c in pc.CAMS:
        h.update(np.ascontiguousarray(obs[c + "_image"]).tobytes())
        if c + "_depth" in obs:
            h.update(np.ascontiguousarray(obs[c + "_depth"]).tobytes())
    return h.hexdigest()


def _side_by_side(raw, marked):
    gap = np.full((raw.shape[0], 12, 3), 255, np.uint8)
    return np.concatenate([raw, gap, marked], axis=1)


def save_first_frame(env, obs, key, out_dir, scale=3):
    import vscene, ksense, kobserve
    from skills import Arm
    sim = env.env.sim
    pc.SENSE = ksense.of(env)
    kobserve.new_episode(env)
    Arm(env, 10)
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    os.makedirs(out_dir, exist_ok=True)
    np.savez_compressed(os.path.join(out_dir, key + ".npz"), P=sc.P, C=sc.C, lab=sc.lab, table_z=sc.table_z,
                        blo=sc.bounds[0], bhi=sc.bounds[1])
    hires = int(os.environ.get("K9D_FF_HIRES", "1024"))       # v2: the planner's pictures, taken sharper (same moment)
    scale = hires / 256.0 if hires else scale
    for vi in range(len(sc.views)):
        v = sc.views[vi]
        bg = None
        if hires:
            # the same camera at the same moment, rendered at a higher resolution (a sharper camera; the robot's own
            # perception keeps using the benchmark's 256 x 256 pictures)
            bg = env.env.sim.render(camera_name=v["cam"], width=hires, height=hires, depth=False)[::-1].copy()
        raw = bg if bg is not None else cv2.resize(v["rgb"], (int(v["W"] * scale), int(v["H"] * scale)), interpolation=cv2.INTER_CUBIC)
        img = _side_by_side(raw, sc.som(vi, scale=scale, bg=bg))
        cv2.imwrite(os.path.join(out_dir, f"{key}-v{vi}.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    if os.environ.get("K9D_DEV_FF_TRUTH"):
        # DEVELOPMENT ONLY (dev seeds; never read by the planner or the policy): where each thing really is and what
        # the goal is, to score plans against the truth without running episodes
        E = env.env
        tr = dict(objects={n: [float(x) for x in E.sim.data.body_xpos[i]] for n, i in E.obj_body_id.items()},
                  goal=[list(map(str, g)) for g in E.parsed_problem.get("goal_state", [])])
        with open(os.path.join(out_dir, key + ".devtruth.json"), "w") as f:
            json.dump(tr, f)
    meta = dict(key=key, instruction=env.language_instruction.strip(), table=sc.table_text(), nseg=len(sc.segs),
                frame_sha=frame_sha(obs), frame="first frame of the task's first test episode, after the 10 waiting steps",
                hires=hires)
    with open(os.path.join(out_dir, key + ".json"), "w") as f:
        json.dump(meta, f)
    return meta


def check_frame(obs, practice_dir, key):
    """At the real run's first episode: is this the frame the planner saw? (None when no first frame was saved.)"""
    p = os.path.join(practice_dir or "", key + ".json")
    if not os.path.exists(p):
        return None
    want = json.load(open(p)).get("frame_sha")
    return None if not want else (want == frame_sha(obs))


def save_first_frame_rgb(env, obs, key, out_dir, scale=3):
    """K9D-v2 (colour only): the first frame, colour only. Marks from colour alone (rgbmarks), per picture."""
    import rgbmarks, rgbdepth, ksense
    from skills import Arm
    sim = env.env.sim
    pc.SENSE = ksense.of(env)       # camera poses from calibration + end-effector sensors
    import kobserve
    kobserve.new_episode(env)
    Arm(env, 10)                    # the robot's own shape at its worked-out joint angles (to leave it out of the marks)
    os.makedirs(out_dir, exist_ok=True)
    mks, tabs, KT, RGBs = [], [], {}, []
    for vi, cam in enumerate(pc.CAMS):
        v = rgbdepth.view_of(env, cam, obs[cam + "_image"])
        RGBs.append(v["rgb"])
        mk, st = rgbmarks.marks(sim, v)
        mks.append(mk)
        tabs.append(rgbmarks.table_text(st))
        raw = cv2.resize(v["rgb"], (int(v["W"] * scale), int(v["H"] * scale)), interpolation=cv2.INTER_CUBIC)
        img = _side_by_side(raw, rgbmarks.som(v, mk, scale=scale))
        cv2.imwrite(os.path.join(out_dir, f"{key}-v{vi}.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        KT[cam] = (v["K"], v["T"])
    np.savez_compressed(os.path.join(out_dir, key + ".rgbmarks.npz"), mk0=mks[0], mk1=mks[1], rgb0=RGBs[0], rgb1=RGBs[1],
                        K0=KT[pc.CAMS[0]][0], T0=KT[pc.CAMS[0]][1], K1=KT[pc.CAMS[1]][0], T1=KT[pc.CAMS[1]][1])
    meta = dict(key=key, instruction=env.language_instruction.strip(), table="\n".join(t for t in tabs if t),
                nseg=int(len(np.unique(mks[0])) + len(np.unique(mks[1])) - 2), frame_sha=frame_sha(obs), rgb=True,
                frame="first frame of the task's first test episode, after the 10 waiting steps (colour only)")
    with open(os.path.join(out_dir, key + ".json"), "w") as f:
        json.dump(meta, f)
    return meta
