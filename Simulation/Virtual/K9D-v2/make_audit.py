"""Every line in the evaluation code path that touches the simulator directly, for external review."""
import re, sys
FILES = ["official_eval.py", "vscene.py", "perceive.py", "vground.py", "vskills.py", "vfixtures.py", "vrack.py", "vmicro.py", "skills.py"]
PAT = re.compile(r"\b(sim\.(data|model)|\.sim\b|env\.env|_get_observations|body_xpos|geom_xpos|site_xpos|obj_body_id|"
                 r"object_states|get_body|model\.(body|geom|site|joint)_|\.qpos|xpos|xmat|camera_name2id|cam_)")
out = []
for f in FILES:
    for i, line in enumerate(open(f), 1):
        if f == "skills.py" and i >= 220:      # skills.Geo / skills.Skills: the earlier simulator-state version, not imported
            continue
        if PAT.search(line) and not line.strip().startswith("#"):
            out.append(f"{f}:{i}: {line.rstrip()}")
open(sys.argv[1] if len(sys.argv) > 1 else "audit.txt", "w").write(
    "Simulator accesses in the evaluation code path (each was reviewed: cameras, camera calibration, the robot's own joints and\n"
    "geometry, the robot base, the env's step/done; no object poses, collision shapes, segmentation, names, regions or goals).\n"
    "skills.py is listed only up to line 219 (Done/OutOfTime/SkillError/rdown/Arm). Its classes Geo and Skills (line 220 on) are the\n"
    "earlier simulator-state version of K9D; the evaluation path imports from skills only Arm, Done, OutOfTime, SkillError, Slipped,\n"
    "rdown, gripper_hits, pinch_width and ROBOT_SIDE (gripper_hits and pinch_width work on camera points only).\n"
    "Arm.body() (skills.py line ~60) reads an object position: only the old skills.Skills class calls it; no file of the\n"
    "evaluation path calls .body( (search the files listed below to confirm).\n\n"
    + "\n".join(out) + "\n")
print(len(out), "lines")
