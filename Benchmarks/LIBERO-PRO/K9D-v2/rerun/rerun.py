#!/usr/bin/env python3
"""Rerun K9D-v2 on LIBERO-PRO with one command: setup, task files, first-frame check, episodes, comparison.

  python3 rerun/rerun.py WORK                          one cell: LIBERO-Goal, language changes (500 episodes, ~2 h)
  python3 rerun/rerun.py WORK --suite libero_10 --set env --episodes 0-9
  python3 rerun/rerun.py WORK --all                    all 200 tasks (about 36 hours on 2 CPUs)
  python3 rerun/rerun.py WORK --dry-run                print the steps, run nothing

Run it from Benchmarks/LIBERO-PRO/K9D-v2. WORK is any empty folder. It does what RERUN.md describes, in order:
  1. rerun/setup.sh WORK      LIBERO-PRO at the run's commit, pinned packages, frozen code, code hash check
  2. task files               the official bddl and init files from Hugging Face (zhouxueyang/LIBERO-Pro),
                              or your own copy with --task-files DIR (a folder holding bddl_files/ and init_files/)
  3. first frames             regenerates the planner's first frames and compares them with the sealed hashes
  4. episodes                 official_run.py with the sealed plans (no model call, no API key)
  5. comparison               rerun/compare_results.py, your result against the official one, episode by episode,
                              and how many of the expected episodes, tasks and cells it covers
Setup and the task files are skipped when they are already in WORK, so the command can be run again after a stop.
Needs Linux, Python 3.10 (set PYTHON=/path/to/python3.10 if it is not on the path), git, unzip and the EGL
libraries (Ubuntu: sudo apt install libegl1 libgl1 libgles2).
"""
import argparse, os, shlex, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
K9D = os.path.dirname(HERE)
SETS = {"obj": "object", "pos": "swap", "sem": "lan", "task": "task", "env": "env"}
SUITES = ["libero_goal", "libero_spatial", "libero_10", "libero_object"]
HF_REPO = "zhouxueyang/LIBERO-Pro"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("work", help="an empty folder for the rerun")
    ap.add_argument("--suite", default="libero_goal", choices=SUITES)
    ap.add_argument("--set", default="sem", choices=list(SETS), help="obj, pos, sem, task or env")
    ap.add_argument("--all", action="store_true", help="all 4 suites x 5 sets (200 tasks)")
    ap.add_argument("--episodes", default="0-49", help="setups to run, e.g. 0-9")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--task-files", help="a folder holding bddl_files/ and init_files/ (skips the download)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    W = os.path.abspath(a.work)
    code = os.path.join(W, "K9D-v2_frozen_code")
    lib = os.path.join(W, "LIBERO-PRO", "libero", "libero")
    suites, sets = (SUITES, list(SETS)) if a.all else ([a.suite], [a.set])
    keys = [f"{su}_{SETS[st]}-{i}" for su in suites for st in sets for i in range(10)]
    ff, out = os.path.join(W, "ff_mine"), os.path.join(W, "run_mine")

    def sh(cmd, in_env=False, cwd=None):
        line = (f". {shlex.quote(W)}/env.sh && " if in_env else "") + cmd
        print(f"\n$ {line}" + (f"   (in {cwd})" if cwd else ""), flush=True)
        if not a.dry_run:
            r = subprocess.run(["bash", "-c", line], cwd=cwd)
            if r.returncode:
                sys.exit(f"step failed (exit code {r.returncode}): {cmd}")

    print(f"K9D-v2 rerun in {W}: {len(keys)} tasks, setups {a.episodes}")
    # 1. setup
    if not os.path.exists(os.path.join(W, "env.sh")):
        sh(f"bash {shlex.quote(os.path.join(HERE, 'setup.sh'))} {shlex.quote(W)}")
    # 2. task files
    have = os.path.isdir(os.path.join(lib, "bddl_files", f"{suites[0]}_{SETS[sets[0]]}"))
    if not have:
        src = os.path.abspath(a.task_files) if a.task_files else os.path.join(W, "libero_data")
        if not a.task_files:
            sh("python -m pip install -q huggingface_hub && python -c "
               + shlex.quote(f"from huggingface_hub import snapshot_download as d; d(repo_id={HF_REPO!r}, repo_type='dataset', "
                             f"allow_patterns=['bddl_files/**', 'init_files/**'], local_dir={src!r})"), in_env=True)
        for sub in ("bddl_files", "init_files"):
            print(f"\ncopy {src}/{sub}/* -> {lib}/{sub}/")
            if not a.dry_run:
                if not os.path.isdir(os.path.join(src, sub)):
                    sys.exit(f"{src}/{sub} not found: the task files must hold bddl_files/ and init_files/")
                shutil.copytree(os.path.join(src, sub), os.path.join(lib, sub), dirs_exist_ok=True)
    # 3. first frames
    sh(f"python capture_official.py {shlex.quote(ff)} --workers {a.workers} --keys {','.join(keys)}", in_env=True, cwd=code)
    sh(f"python {shlex.quote(os.path.join(HERE, 'compare_frames.py'))} {shlex.quote(ff)}", in_env=True)
    # 4. episodes
    sh(f"python official_run.py --plans {shlex.quote(os.path.join(K9D, 'proof', 'plans_official.json'))} "
       f"--practice {shlex.quote(ff)} --out {shlex.quote(out)} --keys {','.join(keys)} --episodes {a.episodes} "
       f"--workers {a.workers}", in_env=True, cwd=code)
    # 5. comparison
    sh(f"python {shlex.quote(os.path.join(HERE, 'compare_results.py'))} {shlex.quote(out)} "
       f"--keys {','.join(keys)} --episodes {a.episodes}", in_env=True)
    print("\nDone. Please send the comparison above, good or bad, to aaravjaisingh@gmail.com.")


if __name__ == "__main__":
    main()
