#!/usr/bin/env bash
. /tmp/work/env.sh
cd /tmp/envgen
mkdir -p init logs
i=0
for su in libero_goal libero_spatial libero_10 libero_object; do
  mkdir -p init/${su}_env
  for f in bddl/${su}_env/*.bddl; do
    n=$(basename "$f" .bddl); i=$((i+1))
    o=init/${su}_env/$n.pruned_init
    [ -f "$o" ] && continue
    echo "$f $o $((20261220*100+i))"
  done
done | xargs -P 4 -L 1 bash -c 'python -I gen_init.py "$0" "$1" "$2" > "logs/$(basename "$1").log" 2>&1'
echo GEN_DONE
