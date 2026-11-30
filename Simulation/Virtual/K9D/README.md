# K9D

K9D is the planner and skills system of the Humanoid Operating System (HOS), by Prolabs Robotics. A language model
reads the task and what the cameras see and writes the steps; K9D's own skills turn the steps into arm motions.

## Versions

| Version | What it is | Result | Date | Code |
|---|---|---|---|---|
| **V1** | K9D-V: camera-only planner and skills, frozen for the benchmark | **88.3%** on LIBERO-PRO, official protocol, 10,000 episodes ([write-up](../../../Benchmarks/LIBERO-PRO/Readme.md)) | 30 Nov 2026 | [V1/](V1/) |
| V2 | All fixes from the V1 failure analysis | In development. It is committed here after its own full official run | - | - |

## Type a task

[`../K9D.py`](../K9D.py) is the place to type a task. K9D looks at the table with its two cameras (colour and depth),
numbers what it sees, gpt-6-luna writes the steps, and the V1 skills do them in the LIBERO simulator. The cameras check
the result and a video is saved in `K9D_runs/`.

```bash
export OPENAI_API_KEY=...        # the planner's key, read from the environment only
python K9D.py                    # then type tasks at the  K9D task>  prompt
python K9D.py --task "put the bowl on the plate" --scene libero_goal-0
python K9D.py --scenes           # the scenes you can use
```

You can also write the task in the `TASK = ""` line at the top of `K9D.py`. At the prompt, `reset` puts the scene back
to its start, `scene <name>` loads another scene and `quit` ends.

## Rerun the benchmark

```bash
python K9D/V1/vpractice.py --suites <suite,...>     # practice looks, once (fixed seeds, not the test setups)
python K9D.py --benchmark --plans plans_final.json --out results/official_eval.jsonl --workers 2
```

No language model is called during the run: the plans are fixed in `V1/plans_final.json`.

## What is in V1

| File | Role |
|---|---|
| `official_eval.py` | the official LIBERO-PRO protocol runner and the K9D policy |
| `vpractice.py` | the practice look: one random practice setup per task, never a test setup |
| `vplan.py` | the planner's instructions, its input (numbered views and depth table) and the plan check |
| `lpplan.py` | the call to the planner model (only `ask` is used by V1) |
| `perceive.py, vscene.py` | cameras to 3D points, segments, numbered (set-of-marks) views |
| `vinspect.py` | close looks at single objects with the hand camera |
| `vground.py` | finds the planner's things again in the live camera view |
| `vskills.py, vfixtures.py, skills.py` | the arm skills: grasps, placing, drawers, pushing, microwave, rack, stove knob |
| `plans_final.json` | the frozen plans used in the run |
| `SHA256SUMS.txt` | hashes of these files |

Every code file here and `plans_final.json` have the same SHA-256 hash as recorded in the benchmark's start manifest
(`Benchmarks/LIBERO-PRO/results/manifest_start.json`): 30 code files checked, all equal.
Some files are older tools kept because the run's manifest lists them; the camera-only path is the one above.
