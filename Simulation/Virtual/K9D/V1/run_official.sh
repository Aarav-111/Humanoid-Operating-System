#!/bin/bash
# The official LIBERO-PRO run: the official code from github.com/Zxy-MLlab/LIBERO-PRO (commit in the manifest), its
# official task and init files (huggingface.co/datasets/zhouxueyang/LIBERO-Pro), 20 cells x 10 tasks x 50 trials.
# Safe to start again: it resumes from results_official/official_eval.jsonl (whole tasks are the unit).
cd /home/claude/libero/k9v
mkdir -p results_official/episode_logs
export K9D_PLANS_FILE=plans_final.json
unset OPENAI_API_KEY                     # plans are fixed before the run; no model is called during it
[ -f results_official/manifest_start.json ] || ../venv/bin/python make_manifest.py results_official/manifest_start.json
if [ -f results_official/run.pid ] && kill -0 $(cat results_official/run.pid) 2>/dev/null; then
  echo "already running (pid $(cat results_official/run.pid))"; exit 0
fi
echo "=== start $(date '+%Y-%m-%d %H:%M:%S %Z')" >> results_official/run.log
OMP_NUM_THREADS=1 LP_NUM_THREADS=1 K9D_EPISODE_LOGS=$PWD/results_official/episode_logs \
  nohup ../venv/bin/python official_eval.py --plans plans_final.json --out results_official/official_eval.jsonl --workers 2 \
  >> results_official/run.log 2>&1 &
echo $! > results_official/run.pid
echo "started pid $(cat results_official/run.pid)"
