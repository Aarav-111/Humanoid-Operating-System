# K9D-v2, colour only, on LIBERO-PRO: 92.07%

**Total (the mean of the benchmark's 20 suite × perturbation cells): 92.07%**, 9,207 of 10,000 episodes. All 200 tasks
are counted, and so is every failure. The robot used colour pictures only. No depth image was used at any point.

This is the colour-only version of [K9D-v2](https://github.com/Aarav-111/Humanoid-Operating-System/tree/main/Benchmarks/LIBERO-PRO/K9D-v2),
the planner and skill system of the Humanoid Operating System (HOS) by Prolabs Robotics. The depth version of K9D-v2
scored 93.80%. The two results are kept apart, because they use different inputs.

This page says how the run was done, what the robot could see, the full results, and where each file is. The score can
be checked in a few seconds with one command (section 9).

## Contents
- 1. Results at a glance
- 2. What LIBERO-PRO is
- 3. How the run was done
- 4. What the robot may use
- 5. How it works
- 6. The planner
- 7. Full results
- 8. Limits of this result
- 9. How to check it
- 10. Files in this folder
- 11. Credits

## 1. Results at a glance

| Measure | Result |
| --- | --- |
| **LIBERO-PRO Total, all 200 tasks (headline)** | **92.07%** (9,207 of 10,000 episodes) |
| 95% interval, the 200 tasks taken as clusters | 89.7% to 94.5% |
| Without the 3 tasks whose task files are defective | 93.47% (of 9,850 episodes) |
| Without all 4 tasks that scored 0 | 93.95% (of 9,800 episodes) |
| Tasks with 50 of 50 | 93 of 200 |
| Camera input | colour from both cameras, no depth |
| Model calls during the 10,000 episodes | 0 |

By suite: LIBERO-Goal 92.9%, LIBERO-Spatial 95.8%, LIBERO-10 82.2%, LIBERO-Object 97.4%.
By perturbation: Obj 90.0%, Pos 90.9%, Sem 97.6%, Task 90.2%, Env 91.7%.

## 2. What LIBERO-PRO is

LIBERO-PRO ([paper](https://arxiv.org/abs/2510.03827), [code](https://github.com/Zxy-MLlab/LIBERO-PRO)) takes the four
LIBERO suites (Goal, Spatial, Object and the long LIBERO-10) and changes each of them five ways: other objects (Obj),
swapped positions (Pos), reworded instructions (Sem), new tasks in the same scenes (Task) and other environments (Env).
That makes 20 cells of 10 tasks, 200 tasks in all, each run on 50 starting setups. The score is the mean success over
the 20 cells.

## 3. How the run was done

| Item | What we did |
| --- | --- |
| Benchmark code | LIBERO-PRO at commit `eafdb809426b` |
| Task files, 160 tasks | the published files (Obj, Pos, Sem and Task), hashes in `proof/task_files_sha256.txt` |
| Task files, 40 tasks | the Env files were not among the published files (checked in December 2026), so we made them with LIBERO-PRO's own scripts and fixed seeds; the files and scripts are in `proof/env_tasks/` |
| Episodes | 200 tasks × 50 starting setups, in order; episode k uses setup k; 10,000 in all |
| Environment | `OffScreenRenderEnv`, 256 × 256 cameras, depth off (`camera_depths=False`), `env.seed(0)` per task |
| Start of each episode | 10 waiting steps with the dummy action |
| Step limits | Spatial 220, Object 280, Goal 300, LIBERO-10 520 |
| Success | the environment's own goal check, nothing else |
| Code | one locked version, commit `83e65b499bec`; the runner checks the commit and the plans' hash before it starts, and every result line carries the commit |
| Repeats | none: each episode ran once in this run, and its result counts |

**When:** 29 December 2026, 18:27 IST, to 30 December 2026, 09:02 IST.

**Machines:** three cloud machines, each with 4 CPU cores and 16 GB of memory, 4 tasks at a time on each. The 200 tasks
were split between them as whole tasks (`code/PARTS.json`). An episode took 55.5 seconds on average. No process died or
was started again (`results/run_log_A.txt`, `run_log_B.txt`, `run_log_C.txt`).

**No videos** were recorded in this run.

## 4. What the robot may use

| The robot may use | The robot may not use |
| --- | --- |
| Colour pictures from the benchmark's two cameras (fixed view and wrist view), 256 × 256 | Depth images |
| The hand pose, the two finger positions and the joint angles | Object positions, orientations or shapes from the simulator |
| Fixed calibration: the cameras' lenses and poses, the robot's own model | Object names, regions, segmentation masks, the goal or the success check |
| One plan per task, made before the run | Any model call during an episode |

This is a rule that the code follows. Nothing in the simulator blocks a read of object positions; that the run makes no
such read is checked by reading the code.

## 5. How it works

**Plan once.** Before a task's episodes, its first pictures are cut into numbered colour regions. The planner reads the
instruction and the pictures, and answers with the objects ("the can = regions 7 and 22") and the steps (pick, place_in,
place_on, open, close, turn_on, push).

**Measure with colour only.** At the start of an episode the hand makes a short move, mostly 26 steps, and takes a
picture at each step. The arm's joint angles give the camera's place for every picture. From these pictures the system
works out how far things are (stereo) and builds a map of points. More pictures taken on the way add to the map.

**Act on what is measured.** Grasps and placements come from the measured shape: rim pinches for bowls and plates, face
pinches for boxes, handle grasps for mugs. Drawers, knobs, the microwave door and the wine rack have their own skills.

**Check and try again.** Each skill checks its result (is it held, did the drawer move). If a check fails and steps are
left, it looks again and tries another way.

**What later episodes re-use.** The 50 episodes of a task run in order, and later ones re-use what the robot itself
measured in earlier ones of the same task and run. Nothing goes from one task to another, and nothing comes from the
simulator's object positions. What is kept:
- the first episode's first two pictures, the planner's marks on them and the robot's own outline there;
- each object's measured points, rim, height, standing shape and place, moved by its shift in the new picture;
- a drawer handle's direction, height and length; where a stove knob was read; a burner's points, shape and place; the
  cabinet top's points; the size of the microwave's box;
- the size and pose of a bowl's rim, the shape and place of a pan, the height of a bottle and of its neck;
- which grips held or were loose, their heading, how far apart the fingers were, and where the hand was stopped or a
  carried bowl was pushed;
- which objects were never picked up, and the most steps an earlier episode took.

**One number from the simulator's files.** The microwave door's 120 degree limit comes from LIBERO's own model file. The
robot did not measure it.

## 6. The planner

| Item | Value |
| --- | --- |
| Model | claude-sonnet-5-5 (Anthropic) |
| When | 20 December 2026; the plans were hashed and sealed that day (`proof/SEAL.json`) |
| Input | the first two pictures of the task's episode 0 with the numbered regions drawn on them, a list of the regions, the instruction, and a reference card of the products in the original LIBERO tasks |
| Answers | 2 per task for 160 tasks, 1 per task for the 40 LIBERO-Spatial tasks of Obj, Pos, Sem and Task, where the planner's spending limit was reached; 36 calls, 10 tasks per call |
| Choice | the larger group of agreeing answers wins; on a tie, or when no answer passed the plan check, the first answer is used |
| How they agreed | 92 tasks: two answers that agree. 67 tasks: one usable answer. 3 tasks: two that differ. 38 tasks: none passed the plan check, so the first answer was used |
| During the run | no planner call; the sealed plans were read from the file |

The planner's instructions say that an object can be swapped for one of another colour, size or shape, as LIBERO-PRO
does. The pictures it saw are those of episode 0, so in 1 of a task's 50 episodes it had seen the exact starting layout.
On two tasks (`libero_10_swap-2` and `libero_spatial_lan-0`) the first picture in the run differs slightly from the one
the planner saw.

## 7. Full results

Success (%) per cell, 500 episodes each (from `results/official_eval.jsonl`):

| Suite | Obj | Pos | Sem | Task | Env | Suite mean |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| LIBERO-Goal | 92.2 | 93.6 | 97.8 | 88.8 | 92.2 | 92.9 |
| LIBERO-Spatial | 93.8 | 96.0 | 97.4 | 95.6 | 96.0 | 95.8 |
| LIBERO-10 | 75.6 | 74.0 | 95.2 | 76.4 | 90.0 | 82.2 |
| LIBERO-Object | 98.6 | 100.0 | 100.0 | 99.8 | 88.4 | 97.4 |
| **All suites** | 90.0 | 90.9 | 97.6 | 90.2 | 91.7 | **92.1** |

Successes out of 50 for every task (<sup>d</sup>: defective task file):

| Suite | Pert. | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | Mean |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Goal | Obj | 50 | 50 | 50 | 42 | 50 | 44 | 29 | 49 | 47 | 50 | 92.2 |
| Goal | Pos | 50 | 50 | 50 | 44 | 50 | 37 | 41 | 50 | 46 | 50 | 93.6 |
| Goal | Sem | 49 | 50 | 49 | 44 | 50 | 48 | 50 | 50 | 50 | 49 | 97.8 |
| Goal | Task | 50 | 41 | 46 | 30 | 42 | 50 | 40 | 49 | 48 | 48 | 88.8 |
| Goal | Env | 50 | 50 | 44 | 33 | 50 | 41 | 50 | 45 | 50 | 48 | 92.2 |
| Spatial | Obj | 42 | 50 | 48 | 50 | 50 | 50 | 36 | 49 | 48 | 46 | 93.8 |
| Spatial | Pos | 50 | 47 | 49 | 49 | 40 | 49 | 46 | 50 | 50 | 50 | 96.0 |
| Spatial | Sem | 45 | 50 | 50 | 50 | 49 | 50 | 50 | 48 | 46 | 49 | 97.4 |
| Spatial | Task | 49 | 49 | 47 | 49 | 48 | 50 | 49 | 37 | 50 | 50 | 95.6 |
| Spatial | Env | 49 | 50 | 49 | 50 | 50 | 50 | 50 | 40 | 49 | 43 | 96.0 |
| LIBERO-10 | Obj | 2 | 46 | 50 | 43 | 49 | 50 | 48 | 41 | 49 | 0<sup>d</sup> | 75.6 |
| LIBERO-10 | Pos | 35 | 47 | 50 | 41 | 46 | 42 | 48 | 39 | 22 | 0 | 74.0 |
| LIBERO-10 | Sem | 48 | 47 | 50 | 50 | 50 | 36 | 49 | 48 | 50 | 48 | 95.2 |
| LIBERO-10 | Task | 50 | 45 | 37 | 46 | 36 | 42 | 43 | 47 | 0<sup>d</sup> | 36 | 76.4 |
| LIBERO-10 | Env | 50 | 45 | 45 | 38 | 48 | 32 | 48 | 49 | 48 | 47 | 90.0 |
| Object | Obj | 43 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 98.6 |
| Object | Pos | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 100.0 |
| Object | Sem | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 100.0 |
| Object | Task | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 49 | 50 | 99.8 |
| Object | Env | 50 | 49 | 0<sup>d</sup> | 49 | 48 | 49 | 49 | 50 | 49 | 49 | 88.4 |

### The 793 failed episodes

200 of them belong to the four tasks that scored 0. The other 593 are spread over 103 tasks. Each episode's log says
what happened step by step.

| Cause (by the robot's own account) | Episodes |
| --- | :-: |
| ran out of steps | 420 |
| finished the plan, goal not met | 228 |
| could not grasp an object | 135 |
| the object slipped out of the hand | 4 |
| could not open or use a drawer or the microwave door | 4 |
| an error in our own code | 2 |

The two episodes that ended in an error of our own code are `libero_10_env-9` episode 12 and `libero_spatial_lan-0`
episode 9. They count as failures.

### The four tasks that scored 0

All four are inside the headline 92.07%.

| Task | Why |
| --- | --- |
| `libero_10_task-8` | defective file: the instruction says "put the left moka pot on the stove", but the goal check also wants the stove turned on |
| `libero_10_object-9` | defective file: the instruction names the yellow and white mug, but the goal check wants the red mug in the microwave |
| `libero_object_env-2` | defective file: the bottle starts sunk in the table and cannot be lifted |
| `libero_10_swap-9` | not a defect: the robot did not get the mug into the microwave in the swapped layout |

`libero_10_object-0` passed 2 of 50: the two cans are wider together than the floor of the basket.

## 8. Limits of this result

- It is one run with one seed. On another machine, a few close episodes can end differently.
- The score is for these 200 tasks. It does not show how the system does on other tasks.
- Earlier versions of K9D had already run these tasks before this run: the depth versions ran all 200 tasks, and earlier
  colour-only versions ran many of the same setups.
- The starting setups of the 40 Env tasks are our own, made as section 3 says, so another team's Env setups can differ.
- It is a simulator result. The pictures are clean and the contact physics is simple.
- LIBERO-10, the suite with the long tasks, is the weakest at 82.2%.

## 9. How to check it

1. Run the checker. It needs only Python 3:

   ```
   python3 rerun/verify.py
   ```

   It checks that all 10,000 episodes are there, counts the score again from the logs, compares every count in
   `results/SCORE.txt`, compares the result lines with each episode's own log, and checks the hashes of the raw files,
   the plans, the first pictures, the Env task files and the runner. It ends with code 0 only when every check passes.
2. Read the results: `results/official_eval.jsonl` has one line per episode (suite, task, episode, success, error,
   setup, seconds, commit, finishing time in UTC).
3. Read any episode: `logs/episode_logs.tar.gz` has one log per task with all 50 episodes, step by step.
4. Compare a run of your own: `python3 rerun/compare_results.py YOUR_RUN_FOLDER`, where the folder has
   `tasks/SUITE-TASK.jsonl` files in the same form. It shows how many of the expected
   episodes, tasks and cells the run holds, says PARTIAL when some are missing, and gives the coverage of the full grid.
   For less than whole cells, add the scope, for example `--suites libero_goal --sets sem --episodes 0-9`.

**How the files were made from the run's raw files.** The run wrote one result file and two log files per task, 600
files in all. They are packed as they are in `logs/eval_logs.tar.gz` and `logs/episode_logs.tar.gz`, and
`logs/RAW_SHA256SUMS.txt` has the hash of each. `results/official_eval.jsonl` is the 200 result files joined in the order
of the tables above, with no byte of any line changed. The first pictures in `proof/first_frames_sample.tar.gz` are
JPEG copies of the PNG files.

## 10. Files in this folder

| Path | What |
| --- | --- |
| `results/official_eval.jsonl` | one line per episode (10,000) |
| `results/SCORE.txt` | the score by suite, perturbation, cell and task |
| `results/manifest.json` | commit, hashes of the 76 Python files of the code, plans, first pictures and task files, settings, package versions; written after the run from that commit |
| `results/run_log_A.txt`, `run_log_B.txt`, `run_log_C.txt` | the runner's own log on each machine (times in UTC) |
| `results/machine_A.txt`, `machine_B.txt`, `machine_C.txt` | cores, memory, system and Python packages of each machine, read after the run |
| `logs/eval_logs.tar.gz` | the raw result file of every task |
| `logs/episode_logs.tar.gz` | the raw log of every task: `.log` is what the robot did, `.err` is what Python and the simulator printed |
| `logs/RAW_SHA256SUMS.txt` | SHA-256 of all 600 raw files |
| `proof/plans_official_rgb.json`, `plans_official_rgb.samples.json` | the sealed plans, and every planner answer behind them |
| `proof/SEAL.json` | the seal of 20 December: hashes of plans, answers, first pictures and Env files |
| `proof/first_frames_sha256.txt`, `first_frames_sample.tar.gz` | hashes of all first pictures and their marks; one picture per cell |
| `proof/task_files_sha256.txt` | hashes of the 320 published task and setup files |
| `proof/env_tasks/`, `env_tasks_sha256.txt` | the 40 Env tasks: task files, setups, the scripts that made them, hashes |
| `code/run_official.py`, `PARTS.json`, `SHA256SUMS.txt` | the runner, and which machine ran which tasks |
| `rerun/verify.py`, `compare_results.py` | the checker, and a script that compares another run with this one |
| `SHA256SUMS.txt` | SHA-256 of every file in this folder |

The system's own code is not in this folder. `results/manifest.json` has its commit and the hash of each Python file.

## 11. Credits

The planner is claude-sonnet-5-5 (Anthropic). The code, the experiments, the analysis and this page were developed with
the help of an AI coding assistant, working under the direction of Aarav Jaisingh. We thank the LIBERO and LIBERO-PRO
authors for their benchmarks and task files.

Aarav Jaisingh, Prolabs Robotics, Bengaluru · aaravjaisingh@gmail.com · prolabsrobotics@gmail.com
