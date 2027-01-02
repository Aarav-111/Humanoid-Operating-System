<p align="center"><img src="../../../assets/libero-pro-v2/banner.svg" alt="K9D-v2 on LIBERO-PRO: 93.8%" width="100%"></p>

<p align="center">
  <img src="../../../assets/badges/libero-pro-v2-total.svg" alt="total">
  <img src="../../../assets/badges/libero-pro-v2-episodes.svg" alt="episodes">
  <img src="../../../assets/badges/libero-pro-v2-protocol.svg" alt="protocol">
  <img src="../../../assets/badges/libero-pro-v2-camera.svg" alt="cameras used: colour + depth">
  <img src="../../../assets/badges/libero-pro-v2-calls.svg" alt="planner calls: 69 before the run, 0 during episodes">
</p>

# K9D-v2 on LIBERO-PRO: 93.80% under the official protocol

**Total (the benchmark's own metric, the mean of its 20 suite × perturbation cells): 93.80%**, over all 10,000
episodes, with every task counted, including three tasks whose files are defective. The run used the
simulator's depth images as well as colour, and its planner was called 69 times before the run; please read
["Read this first"](#read-this-first-depth-model-calls-and-how-the-skills-were-made) below.

K9D-v2 is the second version of K9D, the planner and skill system of the Humanoid Operating System (HOS) by Prolabs
Robotics. It does not learn its motions from demonstrations. A language model reads each task once, from its first
camera frame, and names the objects and the steps. Then, in every episode, the robot finds the named objects again in
3D from its own cameras' colour and depth images, acts on them with general skills, and checks every result. No model
is called during an episode; the planner is called only before the run (69 calls for all tasks, section 6).

This page explains how the run was done, what the robot was and was not allowed to know, what went wrong, and where
every file that backs the number is. Everything here can be checked.

**Paper:** *One Look Is All You Need: Robot Manipulation Without Memorization* ([PDF](paper/K9D-v2_paper_One_Look_Is_All_You_Need.pdf), [Markdown](paper/K9D-v2_paper_One_Look_Is_All_You_Need.md), [LaTeX source](paper/K9D-v2_paper_One_Look_Is_All_You_Need_LaTeX_source.zip)). Every number in it links to the files in this folder (Section 14 tells you how to check them).

**No GPU needed:** the official run used a 2-core cloud machine with no GPU. On the physical robot, HOS needs only a laptop and the robot assembly, which costs under ₹3,000 (about US$31). Official test videos: [YouTube @prolabsrobotics](https://www.youtube.com/@prolabsrobotics).

**Data on Hugging Face:** [Aarav111/HOS-LIBERO-Pro-Results](https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results) holds the scores, the evaluation and episode logs, the frozen code, the run report, the paper and the highlights video, byte-for-byte the same as the files here, with SHA-256 checksums and a citation entry.

## Read this first: depth, model calls and how the skills were made

Added 13 December 2026, after questions from an outside reviewer. Three points could be misread in earlier versions of
this page, so they are stated plainly here.

**1. The 93.8% run used depth as well as colour.** In every episode K9D-v2 read the simulator's depth images from
both cameras (`camera_depths=True`), not only the colour images. Depth is not part of LIBERO's default observations,
and many researchers treat simulator depth as privileged information for LIBERO: the published policies use colour
images only, and a real robot's colour cameras do not give the simulator's clean depth. So **the 93.8% should be read
as a result with colour plus depth input, and it is not directly comparable with colour-only results.** Every part of
K9D-v2 that finds, measures or checks an object (the 3D segments, grounding, grasp and placement geometry, the lift
and slip checks) is built on the point cloud made from depth. A colour-only version of K9D-v2, with no depth at any
point (setting `K9D_RGB_ONLY`), is being built now. It has no score yet. Once it has been run under the same official
protocol, it will be reported separately and will not replace this result or be mixed with it.

**2. "0 model calls" means no model calls during the 10,000 episodes.** No language model or other model was called
while the official episodes ran, and the API key was not in the run's environment. The planner (gpt-6-luna) was
called before the run: **69 planning calls** on 2 December 2026, 18:27 to 18:47 IST, to make one plan for each of the
200 official tasks and the 3 repaired tasks (10 tasks per call, each group asked 3 times, up to 5 times when the
answers disagreed), plus 1 call that tested the API key on development frames: **70 calls, $0.6134 in all**. The
per-call log is `proof/planner_usage.jsonl`; section 6 has the details. During development, the skills were tested
with plans that gpt-6-luna had made from development frames; the number of calls used for those plans is not recorded
in this folder.

**3. How the skills were made, how they work, and the compute used.** See section 7: 7.1 (what the skills are and how
they work), 7.2 (how they were made, including where simulator state was used during development) and 7.3 (compute).

## Contents
- Read this first: depth, model calls and how the skills were made
- 1. Results at a glance
- 2. What LIBERO-PRO is
- 3. The official protocol we followed
- 4. The fairness rules
- 5. How K9D-v2 works
- 6. The planner (the only model) and its calls
- 7. How it was developed (7.1 what the skills are and how they work, 7.2 how they were made, 7.3 compute used)
- 8. The runs: timeline and machine
- 9. Full results
- 10. Failure analysis
- 11. The five zero-score tasks and the repaired run
- 12. Comparison with published results, and why it is not like-for-like
- 13. Honest limits of this result
- 14. How to check it
- 15. Files in this folder
- 16. Credits and use of AI tools

## 1. Results at a glance

| Measure | Result |
| --- | --- |
| **LIBERO-PRO Total, all 200 tasks (headline)** | **93.80%** (9,380 of 10,000 episodes) |
| Without the 3 tasks whose files are defective | 95.23% (of 9,850 episodes) |
| Without all 5 tasks that scored 0 | 96.21% (of 9,750 episodes) |
| The 3 defective tasks, repaired, run separately (never in the headline) | 146 of 150 (97.3%) |
| Tasks with 50 of 50 | 130 of 200 |
| Camera input | colour **and depth** from both cameras (simulator depth, see "Read this first") |
| Model calls during the 10,000 episodes | 0 |
| Planner calls before the run, to make the sealed plans | 69 (plus 1 key test), $0.61 |

<p align="center"><img src="../../../assets/libero-pro-v2/cells.svg" alt="Success rate per cell" width="88%"></p>

By suite: LIBERO-Goal 96.2%, LIBERO-Spatial 95.4%, LIBERO-10 86.0%, LIBERO-Object 97.6%.
By perturbation: Obj 90.4%, Pos 94.5%, Sem 97.1%, Task 93.6%, Env 93.5%. K9D-v2 stays above 90% on all five
perturbation types, including the position and task changes that bring most learned policies close to zero.

<p align="center"><img src="../../../assets/libero-pro-v2/compare.svg" alt="LIBERO-PRO Totals" width="80%"></p>

## 2. What LIBERO-PRO is

LIBERO-PRO ([paper](https://arxiv.org/abs/2510.03827), [code and leaderboard](https://github.com/Zxy-MLlab/LIBERO-PRO))
takes the four LIBERO suites (Goal, Spatial, Object and the long-horizon LIBERO-10) and changes each of them five
ways: other objects (Obj), swapped positions (Pos), reworded instructions (Sem), new tasks in the same scenes (Task)
and other environments (Env). That makes 20 cells of 10 tasks, 200 tasks in all, each run on its 50 fixed starting
setups. The score is the mean success over the 20 cells. Its authors showed that models which score above 90% on
LIBERO fall to between 40% and 53% here, and close to zero when the objects are moved.

## 3. The official protocol we followed

| Item | What we did |
| --- | --- |
| Benchmark code | LIBERO-PRO at commit `eafdb809426b` |
| Task files, 160 tasks | the Obj, Pos, Sem and Task files and starting setups exactly as published |
| Task files, 40 tasks | the Env files are not in LIBERO-PRO's published dataset, so they were generated with LIBERO-PRO's own code; their seeds and hashes were not recorded (corrected 2 January 2027, see section 13, note 7) |
| Episodes | 200 tasks × 50 official starting setups; trial k uses setup k; 10,000 in all |
| Environment | `OffScreenRenderEnv`, 256 × 256 cameras with depth turned on (`camera_depths=True`), `env.seed(0)` per task |
| Start of each episode | 10 waiting steps with the dummy action, as in the official evaluation |
| Step limits | Spatial 220, Object 280, Goal 300, LIBERO-10 520 |
| Success | the environment's own goal check, nothing else |
| Repeats | none by choice: an episode whose process died twice counts as a failure (one episode, see section 8) |

## 4. The fairness rules

| The robot may use | The robot may not use |
| --- | --- |
| Colour and depth images from the benchmark's two cameras (fixed view and wrist view) | Object positions, orientations or shapes from the simulator |
| The hand pose, the two finger positions and the joint angles | Object or fixture names, regions, segmentation masks |
| Fixed calibration: the cameras' lenses and poses, the robot's own model | The goal or the success check |
| One plan per task, made before the run from the task's first frame | Any model call during an episode |

One module (`ksense.py`) is the only gate between the simulator and the policy. The official first frames were
captured once, planned once and sealed with SHA-256 before the run (`proof/SEAL.txt`).

Note (13 December 2026): the gate is a rule the code follows, not something the code enforces; see section 13, note 6.

Note (13 December 2026): the depth images in the left-hand column are the simulator's own depth, which many treat as
privileged information for LIBERO. See "Read this first".

## 5. How K9D-v2 works

**Plan once.** Before a task's episodes, its first frame becomes numbered 3D segments. The planner sees the
instruction, the two camera images with the numbers drawn on them, a table of the segments' measured sizes and
positions, and a reference card of the products named in the original LIBERO tasks. It answers with a plan over named
entities ("the black bowl = segments 4 and 7") and steps (pick, place_in, place_on, open, close, turn_on, push).

**Ground always.** In every episode each entity is found again: its first-frame 3D points, with their colours, are
slid over the new point cloud, and the placement where most of them land on points of the same colour wins. The match
is then grown into whole segments. Grounding runs at the start of each episode, again after an empty grasp or a slip,
and on the held object itself before it is put down.

**Geometry instead of demonstrations.** Grasps come from the measured shape (rim pinches for bowls and plates, face
pinches for boxes, chord pinches for wide things, handle grasps for mugs). Placement finds free space from the
target's measured floor and walls. Fixture skills open drawers from the measured handle, turn knobs, swing a
microwave door along its arc and lay a bottle on a rack. No skill names a task, a scene or an object.

**Check everything.** Every skill ends with a check (did it lift, is it still held, where is the held object now, did
the drawer move) and a recovery (grasp again from another side, push a neighbour aside, push once more).

## 6. The planner (the only model) and its calls

| Item | Value |
| --- | --- |
| Model | gpt-6-luna (OpenAI), through its API |
| Input | each task's first official frame (after the 10 waiting steps) and its instruction, nothing else |
| Calls | 69 planning calls for all 200 official tasks and the 3 repaired tasks, $0.6098; one more call tested the key on development frames (70 calls, $0.6134 in all) |
| What the calls were for | only to make the plans: 10 tasks per call, each group of tasks asked 3 times (up to 5) for the vote below |
| Tokens (69 calls) | 4,274,577 input, 364,734 output (282,586 of them reasoning), reasoning effort "medium" |
| Votes | each task planned 3 times, up to 5 when the answers disagree; the largest group of agreeing plans wins |
| When | 2 December 2026, before any official episode; the plans and frames were hashed and sealed |
| During the run | no model was called; the API key was not present in the run's environment. This is what "0 model calls" on this page means |

The per-call log (tokens, seconds, cost) is `proof/planner_usage.jsonl`; the plans are `proof/plans_official.json`.

Note (13 December 2026): the planner's two pictures were rendered at 1024 x 1024 pixels from the same moment, not at the
cameras' 256 x 256; see section 13, note 3.

## 7. How it was developed

- **Never on the test setups.** Development used fresh random layouts of the same 200 tasks, generated from
  development seeds (9801-9871 and earlier ranges), never the 50 official setups (apart from the stopped first run,
  section 8).
- **Plans during development.** Until the stopped first run, development used plans made from development frames.
  After it, the development rounds (o50 to o62) ran the sealed official plans, with their first-frame points, on
  development seeds. The plans themselves were never changed.
- **General fixes only.** Every change had to be a general rule (no task, scene or object named), logged with the
  problem, its root cause and a paired test (the same development episodes with and without it), and kept only if it
  gained more than it lost. Of the 44 changes in the final development phase, 22 were kept and 22 rejected
  (`proof/FIX_LOG_2026-12-03.md`).
- **Development rounds** (one episode of each of the 200 tasks per round, `proof/dev_rounds.json`): the last three,
  with the near-final code, scored 98.5%, 95.9% and 97.9% on the 195 tasks outside section 11; the official run
  scored 96.21% on the same tasks.

Note (13 December 2026): see section 13, notes 2, 4 and 5, for what this development means for the comparison and
for the wording of the seal.

### 7.1 What the skills are and how they work

The skills are hand-written Python code, not a learned model. There is no neural network in the policy and no training
step: nothing was fitted to demonstrations or to LIBERO data. The ten files on the policy's code path
(`official_eval.py`, `ksense.py`, `perceive.py`, `vscene.py`, `vground.py`, `vskills.py`, `vfixtures.py`, `vmicro.py`,
`vrack.py`, `skills.py`; all in [Simulation/Virtual/K9D-v2](../../../Simulation/Virtual/K9D-v2)) hold about 12,000
lines; the largest, `vskills.py`, about 5,300.

Each skill takes one plan step (for example pick "the black bowl", then place_in "the basket"), the point cloud built
from the two cameras' colour and depth images, the hand pose, the finger positions and joint angles, and the robot's
own model (for reach and collision checks). In outline:

| Skill | What it does | How it checks itself |
| --- | --- | --- |
| pick | chooses a grasp from the measured shape (rim pinch for bowls and plates, face pinch for boxes, chord pinch for wide things, handle grasp for mugs), checks with the robot model that the arm can reach it without hitting neighbours, moves in and closes | did the object lift, is it still held |
| place_in, place_on | measures the target's floor and walls, finds a free spot, checks that the way down is clear for the held object's outline, lowers and lets go | where the object ended up; a nudge if it is off centre |
| open, close | finds the drawer front and handle from the measured cabinet, pulls or pushes along the drawer's axis | how far the drawer moved |
| turn_on | turns a stove knob | the knob's angle as seen by the wrist camera |
| push, microwave door, wine rack | fixture skills that follow the measured geometry (a push path, the door's arc, the rack's bars) | the measured result of the move |

When a check fails and steps remain, the skill recovers: it grasps again from another side, pushes a neighbour aside,
or looks again and retries. No skill names a task, a scene or an object. The numbers inside the skills (distances,
speeds, angles, margins) are fixed values chosen during development; 478 distinct `K9D_` setting names appear in the
ten policy files, each with a default in the code. The official run set only one of them explicitly
(`K9D_RGB_ONLY=0`, in the start manifest's `settings`); all others ran at their defaults in the frozen code.

### 7.2 How the skills were made

- **Engineered, not trained.** Aarav Jaisingh wrote and tuned the skills with Claude (Anthropic) as a coding
  assistant (section 16). K9D-v2 is the second version of K9D; the first, K9D-v1, finished its official LIBERO-PRO run
  (88.3%) on 30 November 2026 (commit `7806cf8`; its results were later removed from this repository in commit
  `59d5b7e`).
- **The development loop.** Run a development round (one episode of each of the 200 tasks, on fresh random layouts
  from a development seed); read the logs and videos of the failed episodes; find the root cause; write a general rule
  (no task, scene or object named); test it paired (the same development episodes with and without the change); keep
  it only if it gained more than it lost. The changes of 1 to 3 December, with their tests and results, are in
  `proof/DEVLOG_2026-12-02.md` and `proof/FIX_LOG_2026-12-03.md`.
- **Simulator state was used to diagnose failures during development, never by the policy.** `devtruth.py` runs a
  development round and, after each episode, reads the simulator's own record of the goal (whether each goal
  condition holds, and how far apart the objects' middles are), so that the cause of a failure could be judged. Some
  findings in the development log come from it (for example "truth 1.8 cm"). It is not imported by
  `official_eval.py` and did not run in the official run, but it is one way in which simulator state shaped the skills.
- **Scale.** `proof/dev_rounds.json` lists 23 full development rounds (4,599 episodes). Paired tests, single-task
  checks and earlier development added more episodes; their total is not recorded.
- **Not recorded.** When development of K9D-v2 began and how many hours it took are not recorded in this folder. The
  code was added to this repository as one frozen copy (commit `ed4290a`, 5 December 2026), so the git history does
  not show how it was developed. The planner code (`vplan_ff.py`) also contains a client for Claude Sonnet 5.5, added
  during development (development log); the sealed plans and the planner log show only gpt-6-luna.

### 7.3 Compute used

| Stage | Compute |
| --- | --- |
| Official run | one cloud machine, 2 CPU cores, 8 GB memory, no GPU, MuJoCo rendering through EGL; 3 episodes in parallel; 3 Dec 15:29 to 5 Dec 02:45 IST (about 35 hours of wall-clock time, including two machine restarts); 32.9 seconds per episode on average |
| Planner, before the run | 69 calls to gpt-6-luna on OpenAI's servers, 2 Dec 18:27 to 18:47 IST: 4,274,577 input and 364,734 output tokens, 2,871 seconds of model time summed over the calls, $0.6098; with the key test, 70 calls and $0.6134 |
| Development of the skills | CPU simulation in MuJoCo; no model of any kind was trained. The development machine, its total CPU hours and the planner calls for the development plans are not recorded in this folder |

## 8. The runs: timeline and machine

| When (IST) | What |
| --- | --- |
| 2 Dec 18:27-18:47 | First frames captured, planned and sealed (`proof/SEAL.txt`) |
| 3 Dec 06:38-10:19 | **First official run, stopped** by the author after 877 episodes (759 successes, 86.6%), mostly the first task of each cell. Kept unchanged in `logs/stopped_first_run/` (code, manifest, results, logs). |
| 3 Dec 10:19-15:26 | 17 general changes tested on development seeds, 11 kept; 4 of them were prompted by failures seen in the stopped run, each first reproduced on development seeds |
| 3 Dec 15:26 | Code frozen; start manifest written (`results/manifest_start.json`) |
| 3 Dec 15:29 | **Official run started** (three episodes in parallel) |
| 4 Dec 05:06 and 14:19 | The cloud machine restarted; the watchdog resumed the run at the first unfinished episode each time. Episodes cut off by a restart were run again from their start; no finished episode was lost or repeated. |
| 4 Dec 09:14 | One episode (`libero_10_env-4`, setup 13) was killed twice by the operating system and recorded as a failure, as the protocol requires |
| 5 Dec 02:45 | **Official run finished**; end manifest written 02:47: all 64 code files identical to the start |
| 5 Dec 02:52-03:20 | Repaired-task run (section 11), same frozen code and plans |

Machine: one cloud machine with 2 CPU cores, 8 GB of memory and no GPU; MuJoCo rendering through EGL. An episode took
32.9 seconds on average. Only the frozen code ran during the official run (`logs/watchdog.log`).

Note (13 December 2026): besides the two machine restarts, the operating system killed an episode's process 94 times
during the run; see section 13, note 1.

## 9. Full results

Success (%) per cell, 500 episodes each (from `results/official_eval.jsonl`):

| Suite | Obj | Pos | Sem | Task | Env | Suite mean |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| LIBERO-Goal | 90.6 | 98.8 | 99.4 | 93.0 | 99.0 | 96.2 |
| LIBERO-Spatial | 95.2 | 96.6 | 93.8 | 97.0 | 94.6 | 95.4 |
| LIBERO-10 | 77.0 | 82.6 | 95.2 | 84.4 | 91.0 | 86.0 |
| LIBERO-Object | 98.6 | 100.0 | 100.0 | 100.0 | 89.2 | 97.6 |
| **All suites** | 90.4 | 94.5 | 97.1 | 93.6 | 93.5 | **93.8** |

Successes out of 50 for every task (<sup>d</sup>: defective task file; <sup>z</sup>: never solved in development):

| Suite | Pert. | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | Mean |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Goal | Obj | 46 | 50 | 50 | 25 | 50 | 44 | 39 | 50 | 49 | 50 | 90.6 |
| Goal | Pos | 49 | 50 | 50 | 50 | 50 | 45 | 50 | 50 | 50 | 50 | 98.8 |
| Goal | Sem | 50 | 50 | 50 | 49 | 50 | 48 | 50 | 50 | 50 | 50 | 99.4 |
| Goal | Task | 50 | 44 | 50 | 41 | 30 | 50 | 50 | 50 | 50 | 50 | 93.0 |
| Goal | Env | 50 | 50 | 50 | 49 | 50 | 46 | 50 | 50 | 50 | 50 | 99.0 |
| Spatial | Obj | 48 | 50 | 50 | 50 | 33 | 50 | 49 | 50 | 46 | 50 | 95.2 |
| Spatial | Pos | 50 | 45 | 50 | 50 | 38 | 50 | 50 | 50 | 50 | 50 | 96.6 |
| Spatial | Sem | 48 | 50 | 50 | 50 | 29 | 50 | 50 | 47 | 45 | 50 | 93.8 |
| Spatial | Task | 38 | 49 | 48 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 97.0 |
| Spatial | Env | 46 | 50 | 50 | 50 | 48 | 46 | 50 | 44 | 50 | 39 | 94.6 |
| LIBERO-10 | Obj | 0<sup>z</sup> | 49 | 50 | 49 | 45 | 50 | 48 | 48 | 46 | 0<sup>d</sup> | 77.0 |
| LIBERO-10 | Pos | 46 | 46 | 50 | 50 | 48 | 44 | 50 | 50 | 29 | 0<sup>z</sup> | 82.6 |
| LIBERO-10 | Sem | 48 | 50 | 50 | 46 | 45 | 40 | 50 | 50 | 48 | 49 | 95.2 |
| LIBERO-10 | Task | 49 | 50 | 50 | 43 | 50 | 45 | 44 | 50 | 0<sup>d</sup> | 41 | 84.4 |
| LIBERO-10 | Env | 47 | 47 | 50 | 40 | 46 | 28 | 50 | 50 | 49 | 48 | 91.0 |
| Object | Obj | 44 | 50 | 50 | 50 | 50 | 50 | 50 | 49 | 50 | 50 | 98.6 |
| Object | Pos | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 100.0 |
| Object | Sem | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 100.0 |
| Object | Task | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 50 | 100.0 |
| Object | Env | 50 | 48 | 0<sup>d</sup> | 50 | 50 | 50 | 50 | 48 | 50 | 50 | 89.2 |

## 10. Failure analysis

Of the 620 failed episodes, 250 belong to the five zero-score tasks (section 11). The other 370 are
spread over 65 tasks. Each episode's log says
what happened step by step:

| Cause (by the executor's own account) | Episodes |
| --- | :-: |
| ran out of steps | 205 |
| finished the plan, goal not met | 96 |
| could not grasp an object | 63 |
| dropped the object | 5 |
| process died twice (machine) | 1 |

Five causes account for most of them:
- **Reach.** A bowl or plate on top of the tall cabinet sits at the edge of the arm's reach; the carry stalls at the
  elbow's limit (spatial task 4 in three variants: 33, 38 and 29 of 50; the plate onto the cabinet: 30 of 50).
- **Drawers.** Opening a drawer and then filling it can exceed the step budget when the first pull slips off a thin
  handle (25, 41, 43 and 40 of 50 in four drawer tasks).
- **Far-moved objects.** In one environment variant the book starts far from its first-frame position; when grounding
  takes a different object, the grasp cannot lift it (28 of 50).
- **Two identical objects at the edge of reach.** A second moka pot beside the first on a far stove needs the wrist
  past its stop (29 of 50).
- **A larger bowl.** With the bigger bowl of one object variant, the cream cheese sometimes rests on the rim (39 of 50).

## 11. The five zero-score tasks and the repaired run

All five are inside the headline 93.80%.

| Task | Why it scored 0 | Repaired run |
| --- | --- | :-: |
| `libero_object_env-2` | defective file: the bottle starts sunk inside the table | 50/50 |
| `libero_10_task-8` | defective file: the goal check does not match the instruction | 50/50 |
| `libero_10_object-9` | defective file: a broken object | 46/50 |
| `libero_10_object-0` | not a defect: the two cans (10.6 and 6.7 cm) are wider together than the basket's floor (13 cm); never solved in development | not repaired |
| `libero_10_swap-9` | not a defect: our system cannot bring the mug in through the microwave's opening in the swapped layout; never solved in development | not repaired |

The repaired run used the same frozen code and plans with the defect corrected in each task file (the repaired files
are hashed in the manifest). It is reported separately and never mixed into the headline. For reference only: with
the repaired results in place of the three defective tasks, the total would be 95.26%.

## 12. Comparison with published results, and why it is not like-for-like

| Model | Kind | LIBERO-PRO Total |
| --- | --- | :-: |
| **K9D-v2 (this run)** | plan once, ground always | **0.938** |
| RageVLA n1 ([arXiv:2611.23517](https://arxiv.org/abs/2611.23517)) | VLA | 0.73 |
| Pi0.5 (leaderboard) | VLA | 0.53 |
| OpenVLA (leaderboard) | VLA | 0.52 |
| X-VLA (leaderboard) | VLA | 0.46 |
| Pi0 (leaderboard) | VLA | 0.44 |
| MolmoAct (leaderboard) | VLA | 0.41 |
| NORA (leaderboard) | VLA | 0.40 |

Some papers average only the four perturbation types without Env: there K9D-v2 scores 93.9%, against 84.4% for the
strongest published system (MFM-VLA with a code policy, [arXiv:2611.31452](https://arxiv.org/abs/2611.31452)).

The models in the table are end-to-end policies trained on demonstrations; K9D-v2 is a different kind of system:
1. It uses the simulator's depth images from the two cameras, which many treat as privileged information for LIBERO;
   the published VLA results use colour only. A colour-only run of K9D-v2 is in progress and will be reported
   separately.
2. Its planner is a large general-purpose language model, called before the run (never during an episode).
3. Its skills are engineered, not learned, and were developed on LIBERO-PRO's own tasks (on random layouts).
4. Each plan was made from the first frame of the task's episode 0, so in 1 of a task's 50 episodes the planner had
   seen the exact starting layout.
5. The last development rounds ran the sealed official plans on development layouts.

## 13. Honest limits of this result

- This shows that LIBERO-PRO's tasks can be solved reliably by a system that grounds what it is asked to do in what it
  sees and checks its own actions. It does not show that such a system is better than a learned policy on every kind
  of task.
- The result uses the simulator's depth images as well as colour, so it is a colour plus depth result (see "Read this
  first"). A colour-only run is in progress and has no score yet.
- The simulator gives clean depth and simple contact physics; the physical robots of HOS do not, and the same
  protocol on hardware is our next step.
- Two tasks were never solved and three cannot be solved as published; LIBERO-10 (86.0%) is the weakest suite.
- This is our second official run of K9D-v2 (the first was stopped, section 8).

**Self-audit notes (13 December 2026).** A recheck of this folder, done the way a hostile reviewer would, found the
score, the episode counts and all the hashes correct. It also found these gaps in how the run is described above:

1. **Process restarts.** Besides the two machine restarts, the operating system killed an episode's process 94 times
   (exit code -9; `results/run_log.txt`), in 22 tasks (most often `libero_10_env-4`, 20 times;
   `libero_spatial_env-0`, 13; `libero_spatial_env-6`, 10). Each time, `official_run.py` started the process
   again at the first unfinished episode, so an episode cut off part-way was run again from its start. In all, 99
   episodes were the first episode of a restarted process (the rows with `first_frame_match: false` in
   `results/official_eval.jsonl`). 94 of them succeeded (94.9%), against 1,231 of 1,301 (94.6%) for the other
   episodes of the same 28 tasks. Only `libero_10_env-4` setup 13 died twice and was counted as a failure.
2. **Tuned with knowledge of the benchmark.** The skills were developed on the same 200 task files that the official
   run used (random layouts, not the official setups). The planner prompt also carries knowledge of LIBERO-PRO's
   perturbations: rule 8 in `vplan_ff.py` (line 89) tells the planner that an object can be swapped for one of another
   colour, size or shape while the instruction keeps the old words, and that colours can be changed on purpose. The
   reference cards (`catalog/catalog.png`, rule at line 113) show the original LIBERO products. K9D-v2 is not trained
   on LIBERO data, but its prompt and skills were shaped with these tasks and perturbation types in mind.
3. **Sharper planner pictures.** The planner's two images were rendered from the same simulator state at 1024 x 1024
   pixels (`vfirst.py` line 46, setting `K9D_FF_HIRES`, default 1024), not at the benchmark cameras' 256 x 256. They
   show the same moment from the same cameras. The 3D segments and every episode use the 256 x 256 pictures.
4. **Seal wording.** `proof/SEAL.txt` says the plans were "not opened during dev work". That held when it was written
   on 2 December. Before the official run, the plans' step structure was compared with the development plans
   (`proof/OFFICIAL_RUN_PROTOCOL.md`), and development rounds o50 to o62 ran the sealed plans on development seeds
   (section 7). The plans themselves never changed: their hash is the same in the seal, both manifests and the frozen
   code zip. The seal also names a run time of 3 December, 9 PM IST; the official run started at 15:29 that day.
5. **Feedback from the stopped run.** The stopped first run used the official setups, and 4 of the 11 changes kept
   afterwards were prompted by its failures (section 8). Each was reproduced on development seeds and written as a
   general rule, but this is still feedback from the test set, so the second run was not fully blind.
6. **The sensing gate is not enforced.** `ksense.py` is the only module that reads the robot's sensors and the
   calibration, but the policy code also holds the simulator object: it sends actions through it, renders the two
   cameras (`rgbdepth.py`, `vfirst.py`), draws the robot's own body (`rgbmarks.py`) and records the videos
   (`krecord.py`). Nothing in the code blocks a read of object state; that the run makes no such read is checked by
   reading the code. Two debug settings read object positions and only save them to a file (`K9D_DUMP_PLATE` and
   `K9D_DUMP_TARGET`, `vskills.py` lines 1668 and 4455); neither was set in the official run (the start manifest's
   `settings` lists only `K9D_RGB_ONLY=0`). Some development files in the code folder, such as `lpplan.py`, read
   object positions; none of them is imported by `official_eval.py`.
7. **Task files are not hashed.** The manifest hashes our code, plans, frames and the 3 repaired task files, but not
   the 200 official task (`.bddl`) files or their setup (init) files. The perturbed task files are not in LIBERO-PRO's
   git repository; they come from its Hugging Face dataset
   ([zhouxueyang/LIBERO-Pro](https://huggingface.co/datasets/zhouxueyang/LIBERO-Pro)), not from commit
   `eafdb809426b`. The manifest also records the LIBERO-PRO checkout as changed (`libero_pro_dirty: true`, from
   `git status --porcelain`, which also counts files git does not track) without listing which files.
   **Correction (2 January 2027):** earlier versions of this page, the run protocol and the paper say that all 200 task
   files were used as published. That holds for the 160 Obj, Pos, Sem and Task files. The dataset has no Env files, so
   the 40 Env tasks were generated with LIBERO-PRO's own code. Another team's Env setups can differ from ours.

## 14. How to check it

1. Recompute the score: `results/official_eval.jsonl` has one line per episode (suite, task, episode, success, error,
   the setup index and whether the first frame matched the sealed one). The mean of the 20 cells is 93.80%.
2. Check that the code did not change: compare `results/manifest_start.json` and `results/manifest_end.json` (SHA-256
   of all 64 code files and the code tree, the plans, the frames and the package versions), and the files in
   `code/K9D-v2_frozen_code.zip` and `Simulation/Virtual/K9D-v2` against them.
3. Check the plans: `proof/plans_official.json` (hash in `proof/SEAL.txt` and in the manifest), with the votes in
   `proof/plans_official.samples.json`.
4. Read any episode: `logs/episode_logs.tar.gz` has every episode's log (each plan step, grasp, check and recovery).
5. Watch any episode: `videos/episodes/<task>/<task>-epNN.mp4` is the video of every one of the 10,000 official
   episodes (NN is the starting-setup index), `videos/repaired/` holds the 150 repaired-task episodes,
   `videos/highlights.mp4` shows one successful episode per cell, and `videos/SHA256SUMS.txt` lists every video's hash.
6. Rerun it yourself: [rerun/RERUN.md](rerun/RERUN.md) sets up the frozen code on a clean machine, checks the first
   frames against the sealed hashes and compares your episodes with ours. No GPU or API key needed.
7. Download the same files from Hugging Face: [Aarav111/HOS-LIBERO-Pro-Results](https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results)
   has the scores, the evaluation and episode logs, the frozen code, the report and the paper, and its
   `SHA256SUMS.txt` lists their hashes.

## 15. Files in this folder

| Path | What |
| --- | --- |
| `results/official_eval.jsonl` | one line per official episode (10,000) |
| `results/manifest_start.json`, `results/manifest_end.json` | hashes of code, plans, frames and packages at start and end |
| `results/SCORE.txt` | the score by task, cell, suite and perturbation |
| `results/run_log.txt` | the run's own log |
| `results/repaired/` | the repaired-task run: results, manifest, log, score |
| `logs/episode_logs.tar.gz`, `logs/eval_logs.tar.gz` | every episode's log; the evaluation logs |
| `logs/watchdog.log` | the watchdog's checks from the first run's start to the end |
| `logs/stopped_first_run/` | the stopped first run: summary, manifest, results, logs and its code |
| `proof/` | sealed plans and votes, seal file, planner usage, fix log, development log, protocol, development rounds, first-frame hashes and samples |
| `code/K9D-v2_frozen_code.zip` | the frozen code as it was at the start of the run |
| `rerun/` | guide and scripts for rerunning the frozen code yourself (`RERUN.md`) |
| `report/K9D-v2_LIBERO-PRO_Report.pdf` | the run report |
| `videos/episodes/` | the video of every one of the 10,000 official episodes, one folder per task |
| `videos/repaired/` | the videos of the 150 repaired-task episodes |
| `videos/highlights.mp4` | one successful episode per cell |
| `videos/SHA256SUMS.txt` | SHA-256 of every video |
| `videos/grid/` | all 10,000 episodes in one compilation, 20 per screen, in parts of under 50 MB |
| `paper/` | the paper "One Look Is All You Need" (PDF, LaTeX source, Markdown) |

The readable code is in [Simulation/Virtual/K9D-v2](../../../Simulation/Virtual/K9D-v2).

## 16. Credits and use of AI tools

The planner inside K9D-v2 is gpt-6-luna (OpenAI). The code, the experiments, the analysis and this write-up
were developed with the help of Claude (Anthropic), working under the direction of Aarav Jaisingh, who set the goals,
the rules of the evaluation and the general-fixes-only policy, and reviewed the results. We thank the LIBERO and
LIBERO-PRO authors for their benchmarks, task files and leaderboard.

Aarav Jaisingh, Prolabs Robotics, Bengaluru · aaravjaisingh@gmail.com · prolabsrobotics@gmail.com
