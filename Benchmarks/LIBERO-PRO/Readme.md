<p align="center"><img src="../../assets/libero-pro/banner.svg" alt="K9D-v1 on LIBERO-PRO" width="100%"></p>

<p align="center">
  <img src="../../assets/badges/libero-pro-total.svg" alt="total">
  <img src="../../assets/badges/libero-pro-episodes.svg" alt="episodes">
  <img src="../../assets/badges/libero-pro-protocol.svg" alt="protocol">
  <img src="../../assets/badges/libero-pro-inputs.svg" alt="inputs">
</p>

<!-- k9d-v2:latest -->
> **Latest, 5 December 2026: K9D-v2 scores 93.80% on LIBERO-PRO** (official protocol, all 10,000 episodes, every task counted). Its write-up, code, sealed plans and logs are in [K9D-v2](K9D-v2/README.md). The page below is the earlier K9D-v1 run (88.3%).

# K9D-v1 on LIBERO-PRO: how the benchmark was run, fairly

**Total (official metric, mean of the 20 cells): 88.3%** over 10,000 episodes.

K9D-v1 is the camera-only version of K9D, the planner and skill system of the Humanoid Operating System (HOS) by
Prolabs Robotics. This page explains, step by step, how it was run on the LIBERO-PRO benchmark with the official
protocol, what the robot was and was not allowed to know, and where every log and file that backs the number is.
Everything here can be checked: the code that ran, the plans it used, the per-episode results and the full
execution logs are in this folder.

## Contents
- 1. Results at a glance
- 2. What LIBERO-PRO is
- 3. The official protocol we followed
- 4. The fairness rules
- 5. How K9D-v1 works
- 6. The planner (the only LLM) and its calls
- 7. How it was developed without touching the test
- 8. The official run: timeline and machine
- 9. Full results
- 10. Failure analysis
- 11. Audit of simulator access
- 12. Comparison with published results, and why it is not like-for-like
- 13. Honest limits of this result
- 14. How to check or reproduce it
- 15. Files in this folder
- 16. Credits

## 1. Results at a glance

<p align="center"><img src="../../assets/libero-pro/cells.svg" alt="Success rate per cell" width="88%"></p>

| Suite | Obj (objects) | Pos (positions) | Sem (language) | Task (new task) | Env (scene) | Suite mean |
|---|---|---|---|---|---|---|
| LIBERO-Goal | 87.2% | 93.8% | 94.8% | 77.4% | 82.4% | 87.1% |
| LIBERO-Spatial | 96.6% | 90.0% | 96.6% | 97.6% | 88.4% | 93.8% |
| LIBERO-10 (Long) | 66.6% | 69.6% | 94.8% | 67.6% | 87.4% | 77.2% |
| LIBERO-Object | 89.2% | 100.0% | 96.6% | 100.0% | 88.8% | 94.9% |
| **Perturbation mean** | 84.9% | 88.3% | 95.7% | 85.7% | 86.8% | **88.3%** |

- Episodes: 10,000 (8,827 successes, 88.3% of episodes). The official Total is the mean of the 20
  cell success rates; with 500 episodes in every cell it equals the plain episode success rate.
- Time: 15.9 hours of episodes in total, 2 running at a time.
- Robot: the benchmark's simulated Franka Panda arm with its standard parallel gripper (8 cm maximum opening).

## 2. What LIBERO-PRO is

LIBERO-PRO (github.com/Zxy-MLlab/LIBERO-PRO) is a harder version of the LIBERO robot-manipulation benchmark. It
takes the four LIBERO suites and changes each task in five ways, to test whether a robot really understands the task
or has only memorised the training scenes:

| Perturbation | What changes | Folder suffix |
|---|---|---|
| Obj (objects) | the objects look different or are replaced (other colour, size or kind) | `_object` |
| Pos (positions) | objects are swapped to new places on the table | `_swap` |
| Sem (language) | the instruction is reworded | `_lan` |
| Task | a different task in the same scene (for example another drawer) | `_task` |
| Env | a different room and table (other height, texture, lighting) | `_env` |

4 suites x 5 perturbations = 20 cells. Each cell has 10 tasks, and each task is tried 50 times from 50 fixed starting
setups (init states) that come with the benchmark: 20 x 10 x 50 = **10,000 episodes**.

## 3. The official protocol we followed

The run used the benchmark's own code and files, the way its authors and other groups evaluate models:

- Code: the official LIBERO-PRO GitHub repository, commit `eafdb80942` (the repository's newest commit at run time).
  Task files (BDDL) and init-state files from the official Hugging Face dataset `zhouxueyang/LIBERO-Pro`.
- Tasks are loaded with `benchmark.get_benchmark_dict()[suite]()`, and starting setups with `get_task_init_states(task)`.
- Environment: `OffScreenRenderEnv` with 256 x 256 cameras and depth turned on (`camera_depths=True`), `env.seed(0)`.
- Episode k of a task starts from init state k (k = 0..49), set with `env.set_init_state(...)`.
- Then 10 waiting steps with the action `[0, 0, 0, 0, 0, 0, -1]` (gripper open), as in the LIBERO evaluation scripts.
- Step limits per episode, from the LIBERO evaluation: Goal 300, Spatial 220, LIBERO-10 520, Object 280 steps.
- Success is the environment's own `done` flag, which the benchmark computes from the task's goal. K9D never sees
  the goal; it only learns of success the way any policy does, when the episode ends.
- Score: success rate per cell; **Total = mean of the 20 cells**.
- Order and resumption: tasks run 2 at a time; the unit of work is a whole task (all 50 episodes). A task cut off
  mid-way (only at the planned pause, see section 8) is discarded and rerun from episode 0.

The command that ran it (from `run_official.sh` in the code):

```bash
export K9D_PLANS_FILE=plans_final.json
unset OPENAI_API_KEY          # no LLM can be called during the run
nohup python official_eval.py --plans plans_final.json \
      --out results_official/official_eval.jsonl --workers 2 >> results_official/run.log 2>&1 &
```

## 4. The fairness rules

The goal was a fair score: the robot may use what a real robot with cameras would have, and nothing the simulator
knows behind the scenes. These rules were set before the run and checked in the code (section 11).

| Allowed | Not allowed |
|---|---|
| RGB and depth images from the benchmark's two cameras (front view and wrist view) | object positions or orientations from the simulator |
| the cameras' calibration (where each camera is, its field of view) | object collision shapes, sizes or meshes |
| the robot's own joint angles, gripper opening and hand pose | the simulator's segmentation masks or object names |
| the robot's own base position and its own body (to cut it out of the camera points) | the task's goal, regions or success test (the BDDL file) |
| the instruction text | any reading of the success flag before the episode ends |
| one look at a practice setup of each task, before its trials (a random setup, never one of the 50 test setups) | the 50 official test setups while developing |
| a plan made once per task by an LLM before the run, frozen in a file | any LLM call during the run, or plans changed after seeing test results |

Two more rules: the code and the plans were frozen before the run started (their SHA-256 hashes are in
`results/manifest_start.json`), and none of the robot's code or plans changed while it ran (the end manifest differs
in two files only, both tools used after the run that never run during an episode: `make_report_v.py`, which draws
the report PDF, was changed, and `make_audit.py`, which writes `proof/audit.txt`, was added);
and failed episodes were never retried or replaced. Every episode of the 10,000 counts once.

## 5. How K9D-v1 works

K9D-v1 is not one end-to-end neural network. It is a planner plus a set of robot skills that see the world only
through the cameras:

1. **Practice look (before the trials of a task).** The robot looks once at a practice setup of the task: the
   simulator's own random setup from the task file, made with a fixed practice seed (`20261129 + task number`). It is
   not one of the 50 test setups. The cameras' depth images become a 3D point cloud, which is cut into numbered
   segments. The images with numbered segments are what the planner sees (`proof/practice_views_sample/`).
2. **Plan (once per task, before the run).** An LLM reads the instruction and the numbered practice images and
   writes a short plan: the entities ("A = bowl: segments 13, 16", "B = plate: segment 1") and the steps
   (`pick(A)`, `place_on(B)`, `open(D)`, `push(A, B, front)` ...). All 200 plans are in `proof/plans/plans_final.json`.
3. **Finding things again (every episode).** In each test episode the robot builds a new point cloud from its cameras
   and finds each planned entity again by sliding the entity's practice points (shape and colour) over the new view
   to where they fit best. If an object's practice shape is nowhere (it stands differently), the free-standing object
   that looks most like it is taken.
4. **Skills.** Each step is done by a skill that plans from the camera points: grasps (pinch, rim, handle), placing on
   or into things (with a look at the target from above first), opening and closing drawers, turning stove knobs,
   putting things in a microwave or on a rack, sliding a plate. Skills check their own result with the cameras (did
   the object come up, is the drawer handle where it should be, did the object land on the target) and retry once.
5. **Motion.** The arm is driven through the benchmark's normal action interface (the same 7-number actions any policy
   sends). Nothing is teleported or set in the simulator.

## 6. The planner (the only LLM) and its calls

- Models: `gpt-6-luna` for all task cells, and `gpt-6.2-sol` for 4 task cells whose luna plan had failed in development
  runs (`libero_object_object-2`, `libero_object_object-3`, `libero_10_object-5`, `libero_goal_object-3`). The plan file
  records the source of every plan.
- 129 planner calls are recorded in proof/api/usage.jsonl (128 gpt-6-luna, 1 gpt-6.2-sol). All were made before the official run started. The call log itself has no timestamps; what proves the plans
  came first is their SHA-256 in `results/manifest_start.json`, written at 23:00:20 IST before the first episode, and
  that hash is unchanged in `results/manifest_end.json`.
- Tokens over those calls: 5,121,008 in and 1,423,477 out (`proof/api/usage.jsonl`; the replies are in `proof/api/replies.txt`).
- The plans used by the run: `plans_final.json`, SHA-256 `4c109fe39dd68d42e0d78ec333a5584f8b080458fd986138009d749fe8d6dd88`.
- During the run the API key was removed from the environment (`unset OPENAI_API_KEY` in `run_official.sh`), so no
  call was possible. The planner only plans: it never sees a test setup, never moves the robot and never sees results.

## 7. How it was developed without touching the test

All development and testing used fresh random setups from development seeds (`env.seed(seed)` then `env.reset()`),
never the 50 official init states. Work went in rounds of 10 tasks: run, read the failures, fix the skill, rerun, and
then rounds of completely different tasks, to check that a fix generalises instead of fitting one task. The full
record of rounds is in `proof/dev_rounds/dev_rounds.json`. Before the official run, full development checks of all 200
tasks (one random setup each) scored 172, 175, 176, 176 and finally 180 out of 200.

## 8. The official run: timeline and machine

| When | What |
|---|---|
| Before | Two earlier starts on 29 Nov morning were stopped (08:13: 0 episodes; 08:44: 100 episodes, 98 successes). The code changed after them; they are not part of the score. Their files are in logs/aborted_runs/. |
| Start | 2026-11-29 23:00 IST, code and plan hashes written to `results/manifest_start.json` |
| Pause | 2026-11-30 07:12 IST, after 6,500 episodes (130 complete tasks), to list failure causes; partial tasks were discarded |
| Resume | 2026-11-30 07:19 IST, same frozen code and plans (file hashes checked against the start manifest) |
| Restart | Three times on 30 Nov the cloud workspace restarted while idle and stopped the run: about 09:20 IST after 7,950 episodes (resumed 09:36), about 10:30 IST after 8,400 episodes (resumed 10:43) and shortly after 12:23 IST after 9,750 episodes (resumed 13:01). Each time the same frozen code and plans were used and the tasks that were cut off were rerun from episode 0. |
| End | 2026-11-30 13:25:33 IST |

Machine: a Linux cloud workspace with 2 CPU cores and no GPU; MuJoCo rendering through EGL; 2 tasks at a time.

## 9. Full results

Every task, with its success count out of 50 (from `results/official_eval.jsonl`):

<details><summary>All 200 tasks</summary>

| Cell | Task | Successes | Instruction |
|---|---|---|---|
| 10_env | 0 | 48/50 | put both the alphabet soup and the tomato sauce in the basket |
| 10_env | 1 | 49/50 | put both the cream cheese box and the butter in the basket |
| 10_env | 2 | 50/50 | turn on the stove and put the moka pot on it |
| 10_env | 3 | 20/50 | put the black bowl in the bottom drawer of the cabinet and close it |
| 10_env | 4 | 45/50 | put the white mug on the left plate and put the yellow and white mug on the right plate |
| 10_env | 5 | 28/50 | pick up the book and place it in the back compartment of the caddy |
| 10_env | 6 | 50/50 | put the white mug on the plate and put the chocolate pudding to the right of the plate |
| 10_env | 7 | 50/50 | put both the alphabet soup and the cream cheese box in the basket |
| 10_env | 8 | 49/50 | put both moka pots on the stove |
| 10_env | 9 | 48/50 | put the yellow and white mug in the microwave and close it |
| 10_lan | 0 | 49/50 | place alphabet soup and tomato sauce into basket |
| 10_lan | 1 | 49/50 | place cream cheese box and butter into basket |
| 10_lan | 2 | 50/50 | switch stove on and put moka pot on it |
| 10_lan | 3 | 39/50 | put black bowl inside bottom drawer and close it |
| 10_lan | 4 | 50/50 | place white mug on left plate and yellow-white mug on right plate |
| 10_lan | 5 | 39/50 | pick up the book and place in back compartment |
| 10_lan | 6 | 50/50 | place white mug on plate and chocolate pudding to right |
| 10_lan | 7 | 49/50 | put alphabet soup and cream cheese box in basket |
| 10_lan | 8 | 49/50 | place both moka pots on stove |
| 10_lan | 9 | 50/50 | place yellow and white mug in microwave and close door |
| 10_object | 0 | 0/50 | put both the alphabet soup and the tomato sauce in the basket |
| 10_object | 1 | 49/50 | put both the cream cheese box and the butter in the basket |
| 10_object | 2 | 50/50 | turn on the stove and put the moka pot on it |
| 10_object | 3 | 43/50 | put the black bowl in the bottom drawer of the cabinet and close it |
| 10_object | 4 | 49/50 | put the white mug on the left plate and put the yellow and white mug on the right plate |
| 10_object | 5 | 49/50 | pick up the book and place it in the back compartment of the caddy |
| 10_object | 6 | 45/50 | put the white mug on the plate and put the chocolate pudding to the right of the plate |
| 10_object | 7 | 0/50 | put both the alphabet soup and the cream cheese box in the basket |
| 10_object | 8 | 48/50 | put both moka pots on the stove |
| 10_object | 9 | 0/50 | put the yellow and white mug in the microwave and close it |
| 10_swap | 0 | 25/50 | put both the alphabet soup and the tomato sauce in the basket |
| 10_swap | 1 | 45/50 | put both the cream cheese box and the butter in the basket |
| 10_swap | 2 | 50/50 | turn on the stove and put the moka pot on it |
| 10_swap | 3 | 26/50 | put the black bowl in the bottom drawer of the cabinet and close it |
| 10_swap | 4 | 48/50 | put the white mug on the left plate and put the yellow and white mug on the right plate |
| 10_swap | 5 | 44/50 | pick up the book and place it in the back compartment of the caddy |
| 10_swap | 6 | 50/50 | put the white mug on the plate and put the chocolate pudding to the right of the plate |
| 10_swap | 7 | 46/50 | put both the alphabet soup and the cream cheese box in the basket |
| 10_swap | 8 | 14/50 | put both moka pots on the stove |
| 10_swap | 9 | 0/50 | put the yellow and white mug in the microwave and close it |
| 10_task | 0 | 50/50 | put both the cream cheese and the tomato sauce in the basket |
| 10_task | 1 | 50/50 | put both the alphabet soup and the butter in the basket |
| 10_task | 2 | 50/50 | turn on the stove and put the pan on it |
| 10_task | 3 | 0/50 | put the bottle in the bottom drawer of the cabinet and close it |
| 10_task | 4 | 45/50 | put the yellow and white mug on the left plate and put the white mug on the right plate |
| 10_task | 5 | 37/50 | pick up the cup and place it in the back compartment of the caddy |
| 10_task | 6 | 32/50 | put the red mug on the plate and put the chocolate pudding to the right of the plate |
| 10_task | 7 | 50/50 | put both the ketchup and the cream cheese box in the basket |
| 10_task | 8 | 0/50 | put the left moka pot on the stove |
| 10_task | 9 | 24/50 | put the white mug in the microwave and close it |
| goal_env | 0 | 50/50 | open the middle layer of the drawer |
| goal_env | 1 | 50/50 | put the bowl on the stove |
| goal_env | 2 | 50/50 | put the wine bottle on the top of the drawer |
| goal_env | 3 | 42/50 | open the top layer of the drawer and put the bowl inside |
| goal_env | 4 | 50/50 | put the bowl on the top of the drawer |
| goal_env | 5 | 24/50 | push the plate to the front of the stove |
| goal_env | 6 | 50/50 | put the cream cheese on the bowl |
| goal_env | 7 | 6/50 | turn on the stove |
| goal_env | 8 | 49/50 | put the bowl on the plate |
| goal_env | 9 | 41/50 | put the wine bottle on the rack |
| goal_lan | 0 | 49/50 | open the cabinet’s middle drawer |
| goal_lan | 1 | 50/50 | place the bowl on the stove |
| goal_lan | 2 | 50/50 | place the wine bottle on top of the cabinet |
| goal_lan | 3 | 43/50 | slide open the top drawer and place the bowl in it |
| goal_lan | 4 | 50/50 | place the bowl on top of the cabinet |
| goal_lan | 5 | 33/50 | move the plate to the stove’s front |
| goal_lan | 6 | 50/50 | place the cream cheese inside the bowl |
| goal_lan | 7 | 50/50 | switch on the stove |
| goal_lan | 8 | 50/50 | place the bowl on top of the plate |
| goal_lan | 9 | 49/50 | place the wine bottle on the rack |
| goal_object | 0 | 50/50 | open the middle layer of the drawer |
| goal_object | 1 | 49/50 | put the bowl on the stove |
| goal_object | 2 | 50/50 | put the wine bottle on the top of the drawer |
| goal_object | 3 | 25/50 | open the top layer of the drawer and put the bowl inside |
| goal_object | 4 | 50/50 | put the bowl on the top of the drawer |
| goal_object | 5 | 32/50 | push the plate to the front of the stove |
| goal_object | 6 | 40/50 | put the cream cheese on the bowl |
| goal_object | 7 | 50/50 | turn on the stove |
| goal_object | 8 | 47/50 | put the bowl on the plate |
| goal_object | 9 | 43/50 | put the wine bottle on the rack |
| goal_swap | 0 | 44/50 | open the middle layer of the drawer |
| goal_swap | 1 | 50/50 | put the bowl on the stove |
| goal_swap | 2 | 50/50 | put the wine bottle on the top of the drawer |
| goal_swap | 3 | 37/50 | open the top layer of the drawer and put the bowl inside |
| goal_swap | 4 | 50/50 | put the bowl on the top of the drawer |
| goal_swap | 5 | 42/50 | push the plate to the front of the stove |
| goal_swap | 6 | 50/50 | put the cream cheese on the bowl |
| goal_swap | 7 | 50/50 | turn on the stove |
| goal_swap | 8 | 46/50 | put the bowl on the plate |
| goal_swap | 9 | 50/50 | put the wine bottle on the rack |
| goal_task | 0 | 0/50 | open the bottom drawer of the cabinet |
| goal_task | 1 | 31/50 | put the plate on the stove |
| goal_task | 2 | 50/50 | put the wine bottle in the bowl |
| goal_task | 3 | 41/50 | open the top layer of the drawer and put the cream cheese inside |
| goal_task | 4 | 29/50 | put the plate on the top of the drawer |
| goal_task | 5 | 36/50 | push the cream cheese to the front of the stove |
| goal_task | 6 | 50/50 | put the wine bottle in the bowl |
| goal_task | 7 | 50/50 | turn off the stove |
| goal_task | 8 | 50/50 | put the wine bottle on the plate |
| goal_task | 9 | 50/50 | put the cream cheese on the rack |
| object_env | 0 | 50/50 | pick the alphabet soup and place it in the basket |
| object_env | 1 | 48/50 | pick the cream cheese and place it in the basket |
| object_env | 2 | 0/50 | pick the salad dressing and place it in the basket |
| object_env | 3 | 50/50 | pick the bbq sauce and place it in the basket |
| object_env | 4 | 50/50 | pick the ketchup and place it in the basket |
| object_env | 5 | 50/50 | pick the tomato sauce and place it in the basket |
| object_env | 6 | 50/50 | pick the butter and place it in the basket |
| object_env | 7 | 46/50 | pick the milk and place it in the basket |
| object_env | 8 | 50/50 | pick the chocolate pudding and place it in the basket |
| object_env | 9 | 50/50 | pick the orange juice and place it in the basket |
| object_lan | 0 | 50/50 | grab alphabet soup and put it into basket |
| object_lan | 1 | 50/50 | grab cream cheese and put into basket |
| object_lan | 2 | 50/50 | grab salad dressing and put into basket |
| object_lan | 3 | 50/50 | pick up bbq sauce and put it into basket |
| object_lan | 4 | 50/50 | lift ketchup and put it in basket |
| object_lan | 5 | 50/50 | pick tomato sauce and put it in basket |
| object_lan | 6 | 50/50 | grab butter and put it into basket |
| object_lan | 7 | 33/50 | grab milk and put into basket |
| object_lan | 8 | 50/50 | lift chocolate pudding and put it in basket |
| object_lan | 9 | 50/50 | pick orange juice and put into basket |
| object_object | 0 | 0/50 | pick the alphabet soup and place it in the basket |
| object_object | 1 | 50/50 | pick the cream cheese and place it in the basket |
| object_object | 2 | 50/50 | pick the salad dressing and place it in the basket |
| object_object | 3 | 50/50 | pick the bbq sauce and place it in the basket |
| object_object | 4 | 50/50 | pick the ketchup and place it in the basket |
| object_object | 5 | 50/50 | pick the tomato sauce and place it in the basket |
| object_object | 6 | 50/50 | pick the butter and place it in the basket |
| object_object | 7 | 46/50 | pick the milk and place it in the basket |
| object_object | 8 | 50/50 | pick the chocolate pudding and place it in the basket |
| object_object | 9 | 50/50 | pick the orange juice and place it in the basket |
| object_swap | 0 | 50/50 | pick the alphabet soup and place it in the basket |
| object_swap | 1 | 50/50 | pick the cream cheese and place it in the basket |
| object_swap | 2 | 50/50 | pick the salad dressing and place it in the basket |
| object_swap | 3 | 50/50 | pick the bbq sauce and place it in the basket |
| object_swap | 4 | 50/50 | pick the ketchup and place it in the basket |
| object_swap | 5 | 50/50 | pick the tomato sauce and place it in the basket |
| object_swap | 6 | 50/50 | pick the butter and place it in the basket |
| object_swap | 7 | 50/50 | pick the milk and place it in the basket |
| object_swap | 8 | 50/50 | pick the chocolate pudding and place it in the basket |
| object_swap | 9 | 50/50 | pick the orange juice and place it in the basket |
| object_task | 0 | 50/50 | pick the cream cheese and place it in the basket |
| object_task | 1 | 50/50 | pick the alphabet soup and place it in the basket |
| object_task | 2 | 50/50 | pick the tomato sauce and place it in the basket |
| object_task | 3 | 50/50 | pick the ketchup and place it in the basket |
| object_task | 4 | 50/50 | pick the milk and place it in the basket |
| object_task | 5 | 50/50 | pick the bbq sauce and place it in the basket |
| object_task | 6 | 50/50 | pick the orange juice and place it in the basket |
| object_task | 7 | 50/50 | pick the butter and place it in the basket |
| object_task | 8 | 50/50 | pick the salad dressing and place it in the basket |
| object_task | 9 | 50/50 | pick the chocolate pudding and place it in the basket |
| spatial_env | 0 | 45/50 | pick the akita black bowl between the plate and the ramekin and place it on the plate |
| spatial_env | 1 | 49/50 | pick the akita black bowl next to the ramekin and place it on the plate |
| spatial_env | 2 | 50/50 | pick the akita black bowl from table center and place it on the plate |
| spatial_env | 3 | 50/50 | pick the akita black bowl on the cookies box and place it on the plate |
| spatial_env | 4 | 48/50 | pick the akita black bowl in the top layer of the wooden cabinet and place it on the plate |
| spatial_env | 5 | 50/50 | pick the akita black bowl on the ramekin and place it on the plate |
| spatial_env | 6 | 50/50 | pick the akita black bowl next to the cookies box and place it on the plate |
| spatial_env | 7 | 3/50 | pick the akita black bowl on the stove and place it on the plate |
| spatial_env | 8 | 50/50 | pick the akita black bowl next to the plate and place it on the plate |
| spatial_env | 9 | 47/50 | pick the akita black bowl on the wooden cabinet and place it on the plate |
| spatial_lan | 0 | 48/50 | lift the black bowl between the plate and ramekin and set it on the plate |
| spatial_lan | 1 | 50/50 | take black bowl next to ramekin and place on plate |
| spatial_lan | 2 | 47/50 | lift the black bowl from the table center and put it on the plate |
| spatial_lan | 3 | 50/50 | lift black bowl from cookie box and put it on plate |
| spatial_lan | 4 | 45/50 | take the black bowl from the top drawer and put it on plate |
| spatial_lan | 5 | 50/50 | grab black bowl on ramekin and set it on plate |
| spatial_lan | 6 | 48/50 | grab the black bowl beside the cookie box and set it on plate |
| spatial_lan | 7 | 50/50 | lift bowl from stove and set on plate |
| spatial_lan | 8 | 46/50 | pick the bowl beside the plate and put it on plate |
| spatial_lan | 9 | 49/50 | lift bowl from cabinet and put on plate |
| spatial_object | 0 | 48/50 | pick the akita black bowl between the plate and the ramekin and place it on the plate |
| spatial_object | 1 | 50/50 | pick the akita black bowl next to the ramekin and place it on the plate |
| spatial_object | 2 | 47/50 | pick the akita black bowl from table center and place it on the plate |
| spatial_object | 3 | 50/50 | pick the akita black bowl on the cookies box and place it on the plate |
| spatial_object | 4 | 46/50 | pick the akita black bowl in the top layer of the wooden cabinet and place it on the plate |
| spatial_object | 5 | 50/50 | pick the akita black bowl on the ramekin and place it on the plate |
| spatial_object | 6 | 45/50 | pick the akita black bowl next to the cookies box and place it on the plate |
| spatial_object | 7 | 50/50 | pick the akita black bowl on the stove and place it on the plate |
| spatial_object | 8 | 47/50 | pick the akita black bowl next to the plate and place it on the plate |
| spatial_object | 9 | 50/50 | pick the akita black bowl on the wooden cabinet and place it on the plate |
| spatial_swap | 0 | 50/50 | pick the akita black bowl between the plate and the ramekin and place it on the plate |
| spatial_swap | 1 | 22/50 | pick the akita black bowl next to the ramekin and place it on the plate |
| spatial_swap | 2 | 50/50 | pick the akita black bowl from table center and place it on the plate |
| spatial_swap | 3 | 32/50 | pick the akita black bowl on the cookies box and place it on the plate |
| spatial_swap | 4 | 47/50 | pick the akita black bowl in the top layer of the wooden cabinet and place it on the plate |
| spatial_swap | 5 | 50/50 | pick the akita black bowl on the ramekin and place it on the plate |
| spatial_swap | 6 | 50/50 | pick the akita black bowl next to the cookies box and place it on the plate |
| spatial_swap | 7 | 49/50 | pick the akita black bowl on the stove and place it on the plate |
| spatial_swap | 8 | 50/50 | pick the akita black bowl next to the plate and place it on the plate |
| spatial_swap | 9 | 50/50 | pick the akita black bowl on the wooden cabinet and place it on the plate |
| spatial_task | 0 | 48/50 | pick the akita black bowl not between the plate and the ramekin and place it on the plate |
| spatial_task | 1 | 47/50 | pick the akita black bowl next to the cookie box and place it on the plate |
| spatial_task | 2 | 48/50 | pick the akita black bowl next to the plate and place it on the plate |
| spatial_task | 3 | 49/50 | pick the akita black bowl on the top of the cabinet and place it on the plate |
| spatial_task | 4 | 49/50 | pick the akita black bowl on the top of the wooden cabinet and place it on the plate |
| spatial_task | 5 | 50/50 | pick the akita black bowl on the cookie box and place it on the plate |
| spatial_task | 6 | 49/50 | pick the akita black bowl on the stove and place it on the plate |
| spatial_task | 7 | 50/50 | pick the akita black bowl on the top of the cabinet and place it on the plate |
| spatial_task | 8 | 48/50 | pick the akita black bowl next to the ramekin and place it on the plate |
| spatial_task | 9 | 50/50 | pick the akita black bowl on the stove and place it on the plate |

</details>

## 10. Failure analysis

1,173 episodes failed. The reason each episode ended, as the log records it:

| Reason | Episodes |
|---|---|
| could not grasp an object | 396 |
| plan finished, goal not met | 372 |
| out of steps | 317 |
| other skill error | 85 |
| could not open a drawer | 3 |

Grouped by general cause (from reading the episode logs):

| General cause | Example |
|---|---|
| Objects the gripper cannot hold | the Obj set enlarges two soup cans to about 10 cm across; the Panda gripper opens 8 cm |
| Handles or places the arm cannot reach well | the bottom drawer handle is 4.7 cm above the table, so the hand hits the table |
| Thin or light things slipping from the fingers | plates and bowls held by the rim tip over in the hand |
| Actions not checked to the end | a drawer left 2 cm open; a bowl put 3 cm off the plate's centre (the benchmark needs < 3 cm) |
| A partial 3D view | a can half hidden behind another object, measured too small |
| Running out of steps | long tasks after a retry |

These causes are what the next version works on (version 2, reported separately when it has its own full run).

## 11. Audit of simulator access

`proof/audit.txt` lists every place in the evaluation code path that touches the simulator, with the line. Each one is
one of: the cameras and their calibration, the robot's own joints and body, the robot base, or the environment's
step and done flag. No object pose, collision shape, segmentation, object name, region or goal is read. The old
simulator-state version of K9D (class `Skills` in `skills.py`, from line 220) is in the code but is not imported by
the evaluation path; the audit file explains how to confirm this with a text search.

## 12. Comparison with published results, and why it is not like-for-like

The LIBERO-PRO README reports these Totals for end-to-end vision-language-action models:

<p align="center"><img src="../../assets/libero-pro/compare.svg" alt="LIBERO-PRO Totals" width="80%"></p>

| Model | LIBERO-PRO Total |
|---|---|
| **K9D-v1 (this run)** | **88.3%** |
| Pi0.5 | 53.0% |
| OpenVLA | 52.0% |
| x-VLA | 46.0% |
| Pi0 | 44.0% |
| Molmoact | 41.0% |
| NORA | 40.0% |

K9D-v1 follows the same protocol, but it is a different kind of system, so read the comparison with care:

- K9D-v1 uses depth images and camera calibration (allowed by the environment, but most published models use RGB only).
- It plans with a large language model and acts with hand-built skills, instead of one trained network.
- It looks once at a practice setup of each task before the trials, and its plan for each task is written then.
- It was developed on these task families (on random setups, never the test setups); the published models were
  trained on the original LIBERO demonstrations and tested on the perturbed tasks.

## 13. Honest limits of this result

- A practice look per task means the robot knows which task is coming and what its scene looks like before the trials.
- Some failures are limits of the robot itself (an object wider than the gripper), not of the method.
- The run was stopped four times (section 8): once on purpose, three times by workspace restarts. Each time the finished tasks
  were kept, the tasks cut off were rerun from episode 0, and the robot's code and plans were identical (hashes checked).
- The simulator is not the real world. The real-robot evidence for K9D is in the HOS-BT benchmark and the Prolabs
  Robotics videos, which are separate from this result.

## 14. How to check or reproduce it

1. Recompute the score: `python score.py results/official_eval.jsonl` (in the code zip).
2. Check that the code is the code that ran: compare `sha256sum` of the files in `code/K9D-V_v1_code.zip` (or the module texts
   inside `Simulation/Virtual/K9D-v1.py`, which checks them itself) with `results/manifest_start.json`; all are equal. `results/manifest_end.json` differs
   only in `make_report_v.py` (the report drawer, changed) and `make_audit.py` (the audit writer, added), both run after the run.
3. Check the plans: `sha256sum proof/plans/plans_final.json` must equal the hash in section 6.
4. Read any episode: `logs/episode_logs.tar.gz` has one log per task with every step K9D took and why.
5. Rerun: install LIBERO-PRO at the commit above with its Hugging Face data, unzip the code, put `practice/` (made by
   `vpractice.py`) next to it, and run the command in section 3. MuJoCo physics is deterministic for the same
   init state and actions, so a rerun on the same software versions should give the same episodes.

## 15. Files in this folder

| Path | What it is |
|---|---|
| `Readme.md` | this page |
| `report/K9D-V_LIBERO-PRO_Report.pdf` | the results report |
| `results/official_eval.jsonl` | one line per episode: suite, task, episode, success, error, instruction, init state |
| `results/score.txt` | the 20-cell table and Total, as printed by `score.py` |
| `results/manifest_start.json`, `results/manifest_end.json` | SHA-256 of every code file and the plans, at start and end |
| `results/run.log` | the console log of the run |
| `logs/episode_logs.tar.gz` | execution logs: every episode, step by step |
| `logs/official_eval_v1_paused_0712.jsonl` | the results file as it was at the pause (a backup) |
| `logs/aborted_runs/` | the two stopped starts of 29 Nov (not counted) |
| `proof/plans/` | the plans used, the planner outputs they came from, and plans made but not used |
| `proof/api/` | every planner call (`usage.jsonl`) and the planner's replies (`replies.txt`); no key is in them |
| `proof/audit.txt` | every simulator access in the evaluation code |
| `proof/practice_sha256.txt` | hashes of every practice file |
| `proof/practice_views_sample/` | examples of the numbered practice images the planner saw |
| `proof/dev_rounds/` | the development rounds |
| `code/K9D-V_v1_code.zip` | the exact code that ran (also inside `Simulation/Virtual/K9D-v1.py`, K9D V1 in one file, which runs it on tasks you type) |

## 16. Credits

K9D and HOS are by Aarav Jaisingh, Prolabs Robotics. LIBERO-PRO is by its authors (github.com/Zxy-MLlab/LIBERO-PRO),
built on LIBERO and robosuite with MuJoCo.

_Page generated from the run's files on 2026-11-30._
