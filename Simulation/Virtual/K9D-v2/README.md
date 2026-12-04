# K9D-v2: the code that ran on LIBERO-PRO

These are exactly the 64 Python files of the frozen K9D-v2 code that ran the official LIBERO-PRO run
(3-5 December 2026, 93.80%): each file's SHA-256 is in
[results/manifest_start.json](../../../Benchmarks/LIBERO-PRO/K9D-v2/results/manifest_start.json) and was checked when
this folder was made. `catalog/` holds the reference card the planner sees.

The run's write-up, results and logs: [Benchmarks/LIBERO-PRO/K9D-v2](../../../Benchmarks/LIBERO-PRO/K9D-v2/README.md).

Main files: `official_run.py` (runs tasks in parallel and records results), `official_eval.py` (the evaluation loop
and the policy), `ksense.py` (the only gate to the observations), `vscene.py` / `vground.py` (3D segments and
grounding), `vskills.py` / `skills.py` (skills, checks and recoveries), `vplan_ff.py` / `ff_vote.py` (the planner
prompt and votes, used once before the run).

Running it needs a LIBERO-PRO checkout and its Python environment; the planner step needs an OpenAI API key and was
run once, before the official run.
