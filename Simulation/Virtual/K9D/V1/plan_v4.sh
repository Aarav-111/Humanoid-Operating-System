#!/bin/bash
# gpt-6-luna planning (prompt v4) for all 200 LIBERO-PRO cells into the folder $1: one call per suite (10 tasks), 4 at a time
cd /home/claude/libero/k9v
export OPENAI_API_KEY=$(cat /home/claude/k9d/.key2)
export K9D_USAGE_LOG=/home/claude/libero/k9v/usage.jsonl K9D_REPLY_LOG=/home/claude/libero/k9v/replies.txt
out=$1; shift
mkdir -p $out
n=0
for su in "$@"; do
  keys=$(for i in 0 1 2 3 4 5 6 7 8 9; do printf "%s-%d," $su $i; done | sed 's/,$//')
  [ -f $out/$su.json ] && continue
  ../venv/bin/python vplan_v4.py --keys $keys --out $out/$su.json --effort high > $out/$su.log 2>&1 &
  n=$((n+1)); if [ $((n % 4)) -eq 0 ]; then wait; fi
done
wait
