#!/bin/bash
# gpt-6-luna planning for all 200 LIBERO-PRO task cells: one call per suite (10 tasks), 4 calls at a time
cd /home/claude/libero/k9v
export OPENAI_API_KEY=$(cat /home/claude/k9d/.key2)
export K9D_USAGE_LOG=/home/claude/libero/k9v/usage.jsonl K9D_REPLY_LOG=/home/claude/libero/k9v/replies.txt
mkdir -p plans_final
n=0
for su in "$@"; do
  keys=$(for i in 0 1 2 3 4 5 6 7 8 9; do printf "%s-%d," $su $i; done | sed 's/,$//')
  [ -f plans_final/$su.json ] && continue
  ../venv/bin/python vplan_v2.py --keys $keys --out plans_final/$su.json --effort high > plans_final/$su.log 2>&1 &
  n=$((n+1)); if [ $((n % 4)) -eq 0 ]; then wait; fi
done
wait
