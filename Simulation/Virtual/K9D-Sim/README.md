# K9D-Sim

![A generated K9D-Sim scene (seed 21), front view](gallery/scene_21_frontview.png)

A physics simulator for running K9D-v2 (the Humanoid Operating System strategy) in large, cluttered table scenes,
far beyond the 2 to 8 objects of a LIBERO-PRO scene. It is built on the same stack the benchmark uses, so what K9D
does here is what it does there: MuJoCo physics, the Franka Panda arm with robosuite's operational-space controller
at 20 Hz, two RGB-D cameras (a fixed scene camera and the wrist camera), LIBERO's scene and goal language (BDDL).

## What is simulated

| Part | How |
|---|---|
| Physics | MuJoCo 2.3.7, every object a free rigid body with its own mass, friction and contacts. Multi-point contact between flat faces is switched on, so a can standing on the table rests on several points instead of one |
| Robot | Franka Panda, 7 joints, parallel gripper, operational-space control, one action every 50 ms |
| Motion | K9D-v2's own moves: speed limits on every move, the carry speed ramped while something is held, slanted moves where the way is clear. Nothing is ever teleported, attached or snapped: an object moves only when the fingers or other objects push it |
| Sensing | The two cameras' colour and depth pictures (256 x 256), the hand pose and the finger positions. Nothing else from the simulator reaches the policy |
| Objects | The catalog below: LIBERO's scanned and modelled objects plus procedural objects, placed at random with random turns |
| Goals | Checked by LIBERO's own predicates (In, On) on the simulator state, as in the benchmark |

## The object catalog

| Source | Families | Variants |
|---|---|---|
| Procedural | box, block, can, bottle, bowl, plate, mug, cup, tray, puck | 11,712 (size grids x 24 colours) |
| LIBERO meshes | bowls, plate, mugs, cans, bottles, boxes, ramekin, moka pot, books, frying pan, basket | 26 objects x 5 scales = 130 |
| **Total** | | **11,842** |

That is over 150 times the roughly 75 object types used in LIBERO-PRO. A procedural object's MJCF file and meshes
are written the first time a scene uses it (`assets/<id>/`), so the catalog costs nothing until used. Concave things
(bowls, cups, mugs, plates) get a smooth visual mesh (a surface of revolution) and a collision shell of boxes round a
floor disc, like LIBERO's own plate; mugs get a three-part handle.

A scene puts 35 to 50 of them on the 1.0 x 1.2 m kitchen table (about 10 times a benchmark scene), non-overlapping,
with a basket and/or a plate as the receptacles. The things of the task are placed within easy reach with room for
the fingers; the rest fill the table.

## How a run works (the HOS loop)

1. **Scene**: `scene.py` picks objects from the catalog, lays them out, writes a LIBERO BDDL problem with the task
   ("put the sky blue can in the basket and the popcorn on the plate") and its goal.
2. **Observe**: K9D-v2 takes the first camera frames, builds a coloured point cloud and splits it into segments.
3. **Plan**: which segments are which named thing, and the steps (pick, place in, place on). In the benchmark this
   is the planner model's job (gpt-6-luna, from the first frame). In K9D-Sim it is an **oracle planner**: it reads
   the generated task and matches K9D's own segments to the named objects. This is the only part that uses the
   simulator's knowledge; it is stated in every log.
4. **Act and check**: K9D-v2's skills run unchanged: grasp planning from the points, approach, close, lift, carry,
   place, with checks after each (did it hold, did it slip, is the way down clear) and recovery when a check fails
   (look again, another side, push a neighbour aside, pick it up again).
5. **Verdict**: the scene's goal predicates on the simulator state.

## Use it with any policy

`env.py` gives the plain environment, with the observation and action that VLA models use on LIBERO: two 256 x 256
colour pictures (depth optional), the hand pose, the fingers and the joint angles in; a 7-number action (hand move,
hand turn, gripper) out, 20 times a second; `done` when the task's goal holds. The object poses that LIBERO also puts
in its observation are left out unless asked for, so a policy sees only what a real robot would.

```
from env import make_env
env, task = make_env(seed=4, n_objects=45, n_task=2, receptacle="both")
obs = env.reset_scene()
obs, reward, done, info = env.step(action)
```

## Running K9D-v2 in it

```
cd Simulation/Virtual/K9D-Sim
MUJOCO_GL=egl python run.py --seed 4 --objects 60 --task 2 --receptacle both --video out/
```

`--video` writes an MP4 per run: the scene camera and the wrist camera side by side, with the task, the step and the
current plan step as a caption, and the verdict at the end.

It needs what the benchmark needs (LIBERO, robosuite, MuJoCo 2.3.7) and the K9D-v2 code from the folder next to this
one, [`../K9D-v2`](../K9D-v2). To use a copy kept elsewhere, set `K9D_CODE` to its path.

## First results

Demo scenes run with videos (41-54 objects on the table, a basket and a plate, 1-3 things to put away):

| Scene | Objects | Task | Result |
|---|---|---|---|
| 6 | 43 | put the pink cup in the basket | success |
| 7 | 52 | put the yellow bottle in the basket and the magenta block on the plate | failed: both were put down, but the goal check was not met |
| 11 | 54 | put the orange block in the basket and the beige cup on the plate | success, after two missed grasps and a fresh look |
| 12 | 42 | put the navy cup in the basket and the magenta can on the plate | failed: a narrow tall cup (4.8 cm) could not be taken by its rim |
| 13 | 48 | put the black bottle in the basket, the chocolate pudding on the plate and the alphabet soup in the basket | success |
| 15 | 41 | put the navy bottle in the basket and the chocolate pudding on the plate | success |

[`videos/K9D-Sim_showcase.mp4`](videos/K9D-Sim_showcase.mp4) strings the four solved scenes together, and each solved
scene has its own video in [`videos/`](videos/). A batch run over many seeds for a success rate is planned next.

Practical note: a 50-object scene needs about 3 GB of memory with 480-pixel videos; run one at a time next to
other simulations.

## Files

| File | What |
|---|---|
| `catalog.py` | the object families, size grids, colours, materials; writes each object's MJCF and meshes |
| `scene.py` | scene layout, LIBERO registration of the procedural objects, BDDL problem and instruction |
| `run.py` | builds the environment, the oracle plan, runs K9D-v2, records the video |
| `env.py` | the plain environment for any policy (see above) |
| `gallery.py` | high-resolution pictures of generated scenes |
| `check_buffer.py` | a quick check that a large scene builds |
| `gallery/` | pictures of a generated scene from four cameras |
| `videos/` | the showcase and the solved demo scenes |
| `assets/` | the objects, written on first use (not stored in the repository) |

## Limits (stated plainly)

- The planner is an oracle (see step 3). The policy itself sees only the cameras, the hand pose and the fingers.
- Only table-top pick-and-place tasks with a basket or a plate; drawers, doors and stoves stay in the benchmark scenes.
- The table holds about 50 objects at most with room between them; denser clutter (things touching, stacked) is not
  generated yet.
