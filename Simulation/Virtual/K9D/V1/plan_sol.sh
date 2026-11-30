#!/bin/bash
# gpt-6.2-sol planning (same prompt v3 as gpt-6-luna) for the task-cells given as one comma list in $2, into $1
cd /home/claude/libero/k9v
export OPENAI_API_KEY=$(cat /home/claude/k9d/.key2)
export K9D_MODEL=gpt-6.2-sol
export K9D_USAGE_LOG=/home/claude/libero/k9v/usage.jsonl K9D_REPLY_LOG=/home/claude/libero/k9v/replies.txt
../venv/bin/python vplan.py --keys $2 --out $1 --effort high
