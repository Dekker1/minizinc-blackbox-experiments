#!/bin/bash
# Run ReLU models on the patched HiGHS and compare with the dynamic-programming optima.
# usage: run_relu.sh <out.csv> <time limit ms> <model key>... (e.g. value bb-interval dec-bigm)
# Uses the relu/ directory of the pinned checkout (its blackbox_libs.mzn and library).
here=$(cd "$(dirname "$0")" && pwd)
poc=$(cd "$here/../../software/install-poc" && pwd)
relu=${RELU:-/Users/zayenz/lab/projects/active/minizinc-blackbox-experiments/relu}
out=$1; limit=$2; shift 2
echo "instance,model,optimum,objective,proved,nodes,solve_time,wall" > "$out"
tail -n +2 "$relu/instances/optima.csv" | while IFS=, read -r inst opt; do
  net=${inst%%-*}; name=${inst#*-}
  for key in "$@"; do
    start=$(date +%s.%N)
    log=$(nice -n 10 "$poc/bin/minizinc" --solver highs --highs-dll "$poc/lib/libhighs.dylib" \
      -p 1 -s --time-limit "$limit" "$relu/models/relu-$key.mzn" "$relu/models/search-step.mzn" \
      "$relu/nets/$net.dzn" "$relu/instances/$net/$name.dzn" 2>&1)
    wall=$(echo "$(date +%s.%N) - $start" | bc)
    obj=$(echo "$log" | grep -E '^%%%mzn-stat: objective=' | tail -1 | sed 's/.*=//')
    nodes=$(echo "$log" | grep -E '^%%%mzn-stat: nodes=' | tail -1 | sed 's/.*=//')
    st=$(echo "$log" | grep -E '^%%%mzn-stat: solveTime=' | tail -1 | sed 's/.*=//')
    proved=$(echo "$log" | grep -q '^==========' && echo 1 || echo 0)
    if echo "$log" | grep -qi 'error'; then echo "$log" | grep -i error | head -3 >&2; fi
    echo "$inst,$key,$opt,$obj,$proved,$nodes,$st,$wall" | tee -a "$out"
  done
done
