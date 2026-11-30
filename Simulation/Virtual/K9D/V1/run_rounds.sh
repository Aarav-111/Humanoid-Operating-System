#!/bin/bash
# run the named test rounds one after another; print one line per round
cd /home/claude/libero/k9v
for r in "$@"; do
  seed=$(python3 -c "import json; print(json.load(open('rounds.json'))['$r'][0])")
  items=$(python3 -c "import json; print(json.load(open('rounds.json'))['$r'][1])")
  out=$(OMP_NUM_THREADS=1 LP_NUM_THREADS=1 ../venv/bin/python devround.py $seed $items 2>&1 | grep "^OK\|^FAIL\|/10 in")
  echo "ROUND $r: $(echo "$out" | tail -1 | cut -d' ' -f1)  fails: $(echo "$out" | grep '^FAIL' | sed 's/FAIL //; s/: .*|/ |/' | tr '\n' ';')"
done
