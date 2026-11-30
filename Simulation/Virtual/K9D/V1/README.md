# K9D, camera-only version, on LIBERO-PRO

K9D is Prolabs Robotics' planner-plus-skills robot system. This version controls the LIBERO-PRO robot using only what a
real robot has: the two benchmark cameras (colour and depth), the robot's own model and joint angles, and the instruction.
It reads no simulator object positions, shapes, names, regions or goals.

## How it works

1. **Practice look (once per task).** `vpractice.py` builds the task's environment with a practice seed (the simulator's own
   random setup from the task file, never one of the 50 official init states), takes the two camera images with depth,
   turns them into 3D points, splits them into segments and draws numbered outlines (set-of-marks). The arm then moves its
   wrist camera close to each object (`vinspect.py`) for a contact sheet of close-ups.
2. **Plan (one gpt-6-luna call per 10 tasks).** `vplan.py` sends the instruction, the marked images, the close-ups, a table
   of measured segment sizes and positions, and reference cards of products named in the original LIBERO tasks
   (`vcatalog.py`, built once from the original LIBERO scenes). The model answers with entities (marks) and steps.
3. **Every trial (official protocol).** `official_eval.py` runs the exact evaluation loop. At the first policy step K9D renders
   the two cameras, builds 3D points (`perceive.py`, `vscene.py`), finds the planner's entities again by sliding their
   practice points over the new view (`vground.py`), and runs the skills (`vskills.py`, `vfixtures.py`).
4. **Self-checks.** After a grasp it looks again to confirm the object lifted; before releasing it locates the held object
   and corrects for slip; after pulling a drawer it measures where the handle went. If the fingers close on nothing while
   carrying (the object slipped out), it finds the object again and picks it up once more. After closing a microwave
   door it looks again and pushes once more if the door still stands open.

### Skills added for the perturbed layouts (all general, tested on old and never-used random setups)

| Skill | What it does |
|---|---|
| Wine rack (`vrack.py`) | Finds the tilted rack board from the points and lays a bottle along it |
| Microwave (`vmicro.py`) | Reads the box, door, hinge and opening from the points; puts a mug in by its handle; closes the door by sweeping it shut, using a fresh look at the door, the door's own top edge for the push height, and the roof's front edge when the front face is not visible |
| Mug turn (`vmicro.py`) | A mug whose handle faces into the microwave is pinched at the rim, turned in place and set down in front of the opening first |
| Lid test (`vskills.py`) | A round lid or cap is about as long as it is wide; a carton's gable ridge is not, so it is not treated as round |
| Slip watch (`skills.py`, `official_eval.py`) | Notices a dropped object during transport and recovers it once |
| Drawers (`vfixtures.py`) | A flat plate in front of a drawer does not force a slanted approach; a failed slanted pull is retried straight |

### Planner models

All plans are fixed before the official run, from practice setups only. 196 of the 200 task cells use gpt-6-luna plans
(`plans_vote.json`). For 4 cells where the luna plan named the wrong object in development runs (random setups, never the
official init states), the user allowed gpt-6.2-sol: one call with the same prompt (`plan_sol.sh`, usage log call 244)
re-planned them, and those 4 plans replace luna's in `plans_final.json`: libero_object_object-2, libero_object_object-3,
libero_10_object-5, libero_goal_object-3. No model is called during the official run, and no plan was changed after it
started.

## Fairness rules kept in the evaluation code path

`official_eval.py` -> `vscene.py`, `perceive.py`, `vground.py`, `vskills.py`, `vfixtures.py`, `skills.Arm`.
These read only: camera images and depth, camera calibration (lens and pose; the wrist camera pose follows the joints),
the robot's own geometry and joint angles (to know where the hand is and to remove the robot from the camera points),
the robot base position, and the plan. `audit.txt` in the proof pack lists every simulator access in these files.

Not used at test time: `skills.Geo`, `lpscene.py`, `runner.py`, `evaluate.py`, `lpplan.describe` (the earlier
simulator-state version of K9D), `vdev.py`, `vcheck.py` (development only: they compare with simulator ground truth on
random setups and were never used to pick plans or results).

## Reproduce

```
# LIBERO-PRO (github.com/Zxy-MLlab/LIBERO-PRO) installed, MUJOCO_GL=egl
python vcatalog.py                                  # reference cards from the original LIBERO scenes
python vpractice.py --suites libero_goal_object,... # practice looks for the 200 perturbed task cells
OPENAI_API_KEY=... ./plan_all.sh <suite> ...        # 20 planner calls (prompt v2) -> plans_final/*.json -> plans_final_all.json
OPENAI_API_KEY=... ./plan_v3.sh plans_v3a <suites>  # 20 more calls, prompt v3 (vplan.py)
OPENAI_API_KEY=... ./plan_v3.sh plans_v3b <suites>  # and 20 more: a second v3 sample
python make_vote.py                                 # majority of the three plans per cell -> plans_vote.json
OPENAI_API_KEY=... ./plan_sol.sh plans_sol/sol6.json <6 cells>   # gpt-6.2-sol for the cells luna got wrong
# plans_final.json = plans_vote.json with the 4 sol plans that worked in development runs
./run_official.sh                                   # official run with plans_final.json (resumable)
python score.py results_official/official_eval.jsonl
```

Official protocol details: OffScreenRenderEnv with 256 x 256 cameras (plus depth), `env.seed(0)` once per task, episode k
uses init state k (0 to 49, in order, same env), 10 waiting steps with `[0,0,0,0,0,0,-1]`, step limits 300 (goal),
220 (spatial), 520 (libero_10), 280 (object), success = the env's done flag, Total = mean of the 20 cells.

The env is told not to render camera images at every step (`perceive.quiet_cameras`); the policy renders the same cameras
at the same resolution when it looks. This saves compute and does not change the physics.

## Requirements

Python 3.10, mujoco 2.3.7, robosuite 1.4, LIBERO-PRO, numpy, scipy, opencv-python-headless, numba.

## Not evaluated: LIBERO-Pro2.0

LIBERO-Pro2.0 (github.com/LIBERO-Pro-Team/LIBERO-Pro2.0) is a separate, newer benchmark with a held-out split and runtime
interventions. Its standard policy observation is two RGB images plus joint and gripper state, with no depth and no camera
calibration, and it shifts cameras and calibrations on purpose. K9D-V builds 3D points from depth and calibrated cameras,
so it cannot run on that interface without a redesign. The planner needs an
OpenAI API key in `OPENAI_API_KEY` (never stored in these files).
