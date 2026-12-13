# K9D build guide: from planning to the end of execution

K9D is a one-armed robot with a two-finger gripper and a wrist camera, working at a table in its own numpy physics simulator. This guide follows one task from the moment you press Send until the arm stops.

It covers planning and execution only. It does not cover the web page's layout, scene files or the object library.

**Where the code is.** Everything runs from `K9D_v3_Public_Use.py`, which embeds the development modules in `Other/more/K9D_dev/`. Edit a module there, then run `embed.py` to copy it into the single file.

| Module | Job |
|---|---|
| `k9dweb.py` | Takes the task, runs the agent, reports progress, paces playback |
| `k9dskills.py` | Planner prompt, skills, scene description, plan parser, agent loop |
| `k9dllm.py` | Model calls, API keys, cost meter |
| `k9dworld.py`, `k9dlab.py` | Physics, kinematics, collision checks and the actions themselves |

---

## 1. The whole path at a glance

```
task text
  -> choose skills          (keyword match, usually no model call)
  -> describe the scene     (what the cameras have seen)
  -> ask Claude for a plan  (one action per line)
  -> parse the plan         (strict; unreadable means ask again)
  -> run each action        (path, collision check, motion, physics)
  -> check for surprises    (after every action)
  -> done, or plan again    (at most 4 replans)
```

The language model decides **which actions, in what order, with what arguments**. The robot code decides **how** each action is done: the grip, the arm path, obstacle avoidance, balance and re-grasping. The model never outputs joint angles.

---

## 2. Before you send a task: scene load

When a scene loads, the app does two things early so that they do not delay your first task:

1. **`reach_rows`** finds, row by row across the table, the nearest and farthest spot the gripper can reach.
2. **One full scene description** is built and thrown away. This fills two caches: the reachable stretch of each table edge, and the reachability of the open patches of table.

Both rest on inverse kinematics, which is the slow part. On a busy Mac the description once took 9.4 s; with the caches filled the same call took 0.05 s. After objects move, a few new spots may still have to be computed.

---

## 3. The agent loop

`run_agent` (in `k9dweb.py`) creates an `Agent` for the task and calls `Agent.step` until the status is `done` or `failed`.

| Status | Meaning |
|---|---|
| `plan` | A plan is needed: choose skills, describe the scene, call the model |
| `plan_wait` | A batch call has been sent and not yet returned (test runs only) |
| `dry` | The plan is being tried in a copy of the world (test runs only) |
| `run` | The plan is running on the robot |
| `done` | The task finished |
| `failed` | The replan limit was reached, or no readable plan came back |

**The physics copy.** `Agent` can first run a whole plan in a copy of the world and move the real arm only if it succeeds. The test suite uses this. The web page and command line turn it **off** (`dry_run=False`), so the arm starts as soon as the plan arrives. The trade-off: a step that fails halfway leaves the earlier steps already done, and Claude plans again from that state.

---

## 4. Planning

### 4.1 Choosing skills

A **skill** is a short instruction file for one kind of task, such as `stacking`, `pour`, `sorting` or `drawers-doors`. Each lives in its own folder under `Other/more/K9D_data/planner-skills/` as a `SKILL.md` with a name, a "use when" line, trigger words, numbered steps, a worked example and known failure cases.

`choose_skills` picks them in three tiers, stopping at the first that works:

1. **Keyword match.** The task's words are matched against each skill's triggers. No model call.
2. **Model pick.** A small model (`claude-haiku-5-5`) reads the index and names 1–3 skills.
3. **Closest match.** The two nearest skills by shared words are used, and the task is noted in `_drafts/needed.md` so a skill can be written later.

At most 5 skills are loaded. No plan is ever made without a skill. When planning again after a failure, the `recovery` skill is added.

You can edit a built-in skill: an edited file is kept, while an untouched one is refreshed from the code.

### 4.2 Describing the scene

The model sees text, not pictures. `scene_lines` builds it from the robot's **memory**, which holds only what the cameras have seen. An object hidden under a bowl is not listed until something reveals it.

Coordinates are in centimetres in the robot's frame: x points away from the robot, y to its left, and yaw is in degrees about the vertical.

Each object gets one line: name, kind and colour, size, the space it takes, centre and height, yaw, pose (upright, on its side, upside down), what it rests on, and whether it is seen, hidden or held. Then come:

- **FIXTURES**: drawers, doors and knobs, and how open each is
- **TABLE**: height, extent, and which stretches of each edge the arm reaches
- **HAND**, reach and open space
- **UNSEEN**: places the camera cannot see because something taller is in front
- **NOT IN SCENE**: added when the task names a kind of object that is not listed, telling the model to search for it with `find`

After the scene, the request carries the task and, on a replan, what was already done, what was said, earlier failures and what just happened.

### 4.3 The request to Claude

The request has three parts, in this order:

1. **Core prompt** (identical every time, so it is cached): the coordinate system, what the scene fields mean, every action with its arguments, and the rules.
2. **Skills** chosen for this task.
3. **Task and scene.**

The order matters for cost and speed: the unchanging part comes first, so the cache can reuse it.

The default model is `claude-sonnet-5-5` at low effort. For live use, **fast mode** is on: the model is told to begin with `PLAN:`, give no explanation and keep thinking very short. Test runs do not use fast mode. Every call is counted by a meter with a cap on calls and dollars.

### 4.4 The rules the model is held to

The most important ones:

- Use only names from SCENE and FIXTURES, written exactly.
- The hand holds one thing at a time.
- Leave about 2 cm between objects, and about 5 cm from fixtures and tall things.
- To take something from under a stack, unstack from the top.
- Do what the task asks, to the objects it names, in the way it says. If it says "with the X", use the X.
- A question is answered with `say()`. An impossible task gets `say()` with the reason and no motion.
- End every plan with `done()`.

### 4.5 The actions

| Group | Actions |
|---|---|
| Take and put | `pick`, `place_on`, `place_in`, `place_at`, `place_next_to`, `drop_here` |
| Change pose | `stand`, `lay`, `flip`, `rotate`, `turn_to`, `face` |
| Move without lifting | `push`, `tap`, `drag`, `pivot`, `lever`, `scoop` |
| Containers and tools | `dump`, `pour`, `hang` |
| Fixtures | `open`, `close`, `turn_on`, `turn_off` |
| Sensing and checks | `look`, `find`, `check` |
| Talking and ending | `home`, `say`, `done` |

The live app also adds `wipe`, for wiping a surface with a held sponge.

A reply for "put the cream cheese in the bowl, then the bowl on the plate" looks like this:

```
PLAN:
pick("cream_cheese_1")
place_in("akita_black_bowl_1")
pick("akita_black_bowl_1")
place_on("plate_1")
done()
```

### 4.6 Reading the plan

`parse_plan` is strict. It reads only what follows the last `PLAN:`, parses each line as a single function call with literal arguments (nothing is executed as code), and checks the action name and argument count. Anything wrong rejects the whole plan, and the model is asked again with the exact problem. That counts as a replan. Lines after `done()` are ignored.

---

## 5. Execution

### 5.1 Running the actions

For each line, `_run_steps` calls `run_action`, which:

1. **Resolves names.** An exact name wins; a unique partial match is accepted; an ambiguous one fails with the candidates listed.
2. **Converts coordinates** from robot centimetres to world metres.
3. **Calls the skill** on the world.

The planner also passes a look-ahead. If a `pick` is followed by `place_at`, the grip is chosen to suit the destination too.

### 5.2 How a pick works

`pick` shows how much the robot code handles by itself:

1. Clear the way to the object if needed.
2. **List candidate grips** (`grasp_cands`): grip point, finger direction, width, and a score. It includes grips shifted along the object for when the middle grip would hit a neighbour.
3. **Order them**: best first, with flipped-wrist versions, preferring those the arm can reach exactly.
4. For each candidate (up to 8 real attempts):
   - check the arm can reach it, 2 cm and 12 cm above the grip point
   - check the hand would not hit anything there
   - open the fingers only as wide as needed
   - travel above the object, settle, and confirm a straight descent is possible
   - descend slowly (0.08 m/s)
   - confirm the hand really is where intended, and straight
   - close the fingers and attach the object to the hand
5. If a grip is blocked or slips, try the next one.

Only if every candidate fails does the action fail, with a reason such as "that grasp would hit the plate". That reason goes back to the model.

### 5.3 Getting from A to B

`transit` moves the hand **up, across, then down**, with no part of the arm or the held object passing through anything.

It builds several routes: three heights, then detours 15 cm and 25 cm to either side. Each whole route is checked **before the arm moves at all**. If every route is blocked, it can:

- close an open drawer or door that is in the way, then retry
- swing the elbow round the obstacle, reaching the same hand pose with a different arm shape
- return home and try again from there

### 5.4 One straight line

`move` and `plan_line` handle each straight segment:

1. Split the line into small steps, easing in and out.
2. For each step, solve **inverse kinematics** (damped least squares) for the seven joint angles.
3. **Collision-check** the pose: the arm links, the hand and the held object, as oriented boxes, against objects, fixtures and drawers.
4. Only when the whole line is clear and reaches the target, send the joint angles one by one to the simulator.

If the end is out of reach, or something is in the way, the arm does not set off.

### 5.5 The physics

Each step advances 0.05 s of robot time, in small sub-steps:

1. Joints move toward their targets, no faster than 1.5 rad/s.
2. The fingers move toward open or closed.
3. A held object follows the hand.
4. Dragged drawers and doors move, carrying what rests on them.
5. Falling objects fall.
6. **Contacts:** what the hand runs into slides just clear, or tips over if pushed high on a tall, narrow object.
7. **Gravity:** anything without support drops.

Falls, knocks and slides are recorded as events. These are how the agent notices that something went wrong.

### 5.6 Putting down

Before letting go, a place action checks that the object would **balance** at the target, and shifts to a nearby balanced spot if there is one. If it would not balance anywhere there, the action fails and the model is told why.

---

## 6. When things go wrong

After every action, `surprise` looks for:

- a new object that has appeared and is visible
- something that fell, was knocked or slid without being meant to

A tapped domino falling, and the chain it sets off, counts as intended and is not a surprise.

A surprise or a failed action triggers a **replan**. The model receives:

- what already ran, so it does not repeat it
- the exact failure, for example `pick("yellow puck") failed: ...`
- earlier failures, so a fix for one does not reintroduce another
- a note if something this plan moved is now in the way, and where it was before
- the scene as it is **now**

There are at most **4 replans**. After that the task stops and reports the last reason.

A plan that ends with `look` or `find` and no `done()` is deliberate: the robot looked in order to decide the rest. It plans again, up to 3 times, without counting it as a failure.

---

## 7. The end of a task

The task ends in one of three ways:

| Ending | What you see |
|---|---|
| The plan reaches `done()`, or runs out of actions | "Done", with the number of model calls and the cost |
| Replan limit reached, or no readable plan | "Could not finish", with the reason |
| You press Stop | "Stopped", at the next motion step |

"Done" means the plan ran to its end without a failed action. The live app does **not** separately check that the goal was achieved.

---

## 8. Speed

**Planning.** The reply from Claude dominates. In fast mode, timed replies ranged from about 2 to 12 s, mostly under 5 s. A cloud model's reply time cannot be capped.

**Execution.** Playback now defaults to **Max**, so the arm is not slowed to real time. In a test pick-and-place, 12 s of robot motion took roughly 3–6 s to compute, depending on how busy the Mac was. Most of that is collision checking. The speed menu on the page still offers 0.5×, 1×, 2× and 4× if you want to watch the motion.

---

## 9. Where to change things

| To change | Look at |
|---|---|
| What the model is told | `CORE` in `k9dskills.py` |
| How a kind of task is done | that skill's `SKILL.md` |
| A new action | `ACTIONS`, `run_action` and `CORE` in `k9dskills.py`, and the method in `k9dlab.py` |
| Replan limit | `MAX_REPLANS` |
| Model and effort | `K9D_MODEL`, `K9D_EFFORT` |
| Grips and placing | `grasp_cands`, `pick` and `_release_over` in `k9dlab.py` |
| Arm paths and collisions | `transit`, `plan_line` and `collides` in `k9dworld.py` |
