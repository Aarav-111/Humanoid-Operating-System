# Rerun K9D-v2 on LIBERO-PRO yourself

This guide lets anyone outside Prolabs Robotics rerun the frozen K9D-v2 code and compare the result with the
official run (93.80%, 9,380 of 10,000 episodes), episode by episode. It needs no GPU and no API key: the sealed
plans in `proof/plans_official.json` are reused, so no language model is called. A spot check of one cell
(10 tasks x 50 episodes = 500 episodes) took about 2 hours on the 2-CPU machine of the official run.

If you also want to make fresh plans with the planner instead of reusing ours, write to aaravjaisingh@gmail.com:
we pay the API cost.

## Quick check (no simulator)

Check the published records (no LIBERO install, no simulator, a few seconds; needs only Python 3, tested with 3.13):

```
python3 rerun/verify.py
```

It checks that the evaluation log is complete (10,000 episodes, setups 0-49 of all 200 tasks), recomputes the 93.80%
and every count line of `results/SCORE.txt`, compares the per-task logs with the evaluation log, checks the code,
plans and first-frame hashes against the manifests and `proof/SEAL.txt`, checks the planner record, and reports the
process restarts. It prints PASS or FAIL for each of 17 checks and exits with code 0 only when all pass.

## One-command rerun

Rerun episodes with one command, run from this folder's parent (`Benchmarks/LIBERO-PRO/K9D-v2`). It does steps 2 to 6
of the long way below, in order, and still needs what step 1 lists (Linux, Python 3.10, git, unzip, EGL libraries):

```
python3 rerun/rerun.py WORK                 # one cell: LIBERO-Goal with language changes, 500 episodes
python3 rerun/rerun.py WORK --suite libero_10 --set env --episodes 0-9
python3 rerun/rerun.py WORK --all           # all 200 tasks
python3 rerun/rerun.py WORK --dry-run       # print the steps, run nothing
```

**Env tasks (added 2 January 2027):** the Hugging Face dataset has no Env files, and the 40 that our run used were
generated with LIBERO-PRO's own code and are not published here. So `--set env` and `--all` need Env files of your own,
and their setups can differ from ours. The 160 Obj, Pos, Sem and Task tasks are not affected.

`rerun.py` runs `setup.sh`, downloads the task files from Hugging Face (or takes your copy with
`--task-files DIR`), regenerates and compares the first frames, runs the episodes with the sealed plans and compares
them with the official run. **So far `rerun.py` has been tested only as a dry run** (13 Dec 2026): the machine it was
written on had no Python 3.10 and could not reach Hugging Face. If a step fails, run that step by hand as described
below, and please tell us.

## The long way, step by step

The same rerun, one step at a time.

## 1. What you need

- Linux (Ubuntu 22.04 tested) with Python 3.10, git and unzip.
- The system EGL libraries for offscreen rendering: `sudo apt install libegl1 libgl1 libgles2`.
- About 10 GB of free disk.
- This folder (`Benchmarks/LIBERO-PRO/K9D-v2` of this repository).

## 2. Get the LIBERO-PRO task files

For the 160 Obj, Pos, Sem and Task tasks, the official run used the task files published by the LIBERO-PRO team on Hugging Face
([zhouxueyang/LIBERO-Pro](https://huggingface.co/datasets/zhouxueyang/LIBERO-Pro)), as their README says.
Download the `bddl_files` and `init_files` folders now. Step 3 clones LIBERO-PRO; after it, move them in as the
LIBERO-PRO README says:

```
mv libero_data/bddl_files/* WORK/LIBERO-PRO/libero/libero/bddl_files/
mv libero_data/init_files/* WORK/LIBERO-PRO/libero/libero/init_files/
```

## 3. Set up

```
bash rerun/setup.sh WORK
```

`WORK` is any empty folder. The script:

1. clones LIBERO-PRO and checks out commit `eafdb809426b13153aa1e4c42d6601844217dfec`, the one in the run manifest;
2. builds a Python 3.10 venv with the pinned packages in `rerun/requirements.txt` (numpy 1.24.4, mujoco 2.3.7 and
   robosuite 1.4.0 as in the manifest) and torch 2.3.1 for CPU; set `PYTHON=/path/to/python3.10` if it is not on
   your path;
3. installs LIBERO-PRO and writes its config, so no question is asked;
4. unzips `code/K9D-v2_frozen_code.zip` and runs `rerun/check_code.py`, which checks the 64 code files, the code
   tree hash and the sealed plans against `results/manifest_start.json`. It must print three matches.
5. writes `WORK/env.sh`.

Before every step below, run `. WORK/env.sh`. It sets `K9D_RGB_ONLY=0`. This matters: the code's default is colour
only, but the official run used depth (see `settings` in the manifest). Without it, the frame capture fails.

A Dockerfile does the same: from this folder, `docker build -f rerun/Dockerfile -t k9d-v2-rerun .`
(you still add the task files of step 2).

## 4. Check that your simulator shows the planner's exact first frames

The plans were made once per task from the first frame of setup 0. Regenerate those frames and compare them with
the sealed hashes:

```
cd WORK/K9D-v2_frozen_code
python capture_official.py ../ff_mine --workers 3
python /path/to/K9D-v2/rerun/compare_frames.py ../ff_mine
```

For one cell only, add `--keys libero_goal_lan-0,libero_goal_lan-1,...,libero_goal_lan-9`.
The `.json` file of each task holds `frame_sha`, the hash of the raw camera pixels. When it matches, your simulator
and task files give exactly the frame the planner saw. The `.png` and `.npz` files can differ in their last bits
across machines even when the frame matches.

## 5. Run a cell

```
python official_run.py --plans /path/to/K9D-v2/proof/plans_official.json --practice ../ff_mine \
    --out ../run_mine --sets sem --suites libero_goal --workers 2
```

Sets: `obj`, `pos`, `sem`, `task`, `env`. Suites: `libero_goal`, `libero_spatial`, `libero_10`, `libero_object`.
`--keys libero_goal_lan-3` runs one task, `--episodes 0-9` the first ten setups. With no `--sets` and `--suites`
it runs all 200 tasks (about 36 hours on 2 CPUs).

## 6. Compare with the official run

```
python /path/to/K9D-v2/rerun/compare_results.py ../run_mine
```

It prints, per suite and overall, your success rate, the official rate for the same episodes, and how many
episodes ended the same way. It then shows how many of the expected episodes, tasks and cells your run holds, says
PARTIAL when some are missing, and gives the coverage of the full 200-task grid. If you ran less than whole cells, give
the scope too, for example `--suites libero_goal --sets sem --episodes 0-9`. Please send us the output, good or bad: we publish every outside result unchanged
next to ours.

## 7. One thing the records do not show

The run manifest says `libero_pro_dirty: true`. That flag was computed as "git status shows any change" in the
LIBERO-PRO checkout, and the list of changed files was not saved. Downloading the Hugging Face task files into the
checkout (step 2) is enough to set it. The run protocol (`proof/OFFICIAL_RUN_PROTOCOL.md`) says the task files were
used as published (correct for 160 tasks; the 40 Env files were generated, see above), and the only change to the environment was depth from the two cameras (`camera_depths=True`,
done in the frozen code, not in LIBERO-PRO). The repaired task files live outside the checkout and are used only
with `K9D_REPAIRED=1`. We cannot prove from the records alone that nothing else changed. Step 4 is the check:
if your first-frame hashes match the sealed list, your task files and simulator give the same scenes.

## 8. What was tested

On 13 Dec 2026, on a clean Ubuntu machine with Python 3.10.20: `setup.sh` ran to the end, all 64 code files, the
code tree hash and the plans hash matched, a LIBERO-PRO scene rendered with depth, `capture_official.py` saved a
first frame, and `official_run.py` ran episodes end to end. The Hugging Face task files could not be downloaded on
that machine, so steps 4 to 6 were not run on the official tasks there, and the Docker image was not built.
