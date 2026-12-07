#!/bin/bash
# Compare HiGHS with the blackbox, HiGHS on the plain model, and the pinned Gecode with the
# blackbox, on the toy models. Prints one line per instance with the three objectives.
here=$(cd "$(dirname "$0")" && pwd)
poc=$(cd "$here/../../software/install-poc" && pwd)
pinned=${PINNED:-/Users/zayenz/lab/projects/active/minizinc-blackbox-experiments}
highs="$poc/bin/minizinc --solver highs --highs-dll $poc/lib/libhighs.dylib"
# The last objective printed; Gecode gets a time limit and may stop before proving it.
obj() { grep -E '^obj = ' | tail -1 | sed 's/obj = //; s/;//'; }
# Gecode's default search cannot prove the larger instances in time. Its last objective is then
# only a lower bound (all models maximise), reported with a trailing "+".
gecode() {
  local out
  out=$(source "$pinned/env.sh"; minizinc --solver org.gecode.gecode --time-limit 20000 "$@" 2>&1)
  echo "$(echo "$out" | obj)$(echo "$out" | grep -q '^==========' || echo +)"
}
# HiGHS with and without the blackbox must agree; Gecode must agree when it finishes and must
# not exceed them when it times out.
check() {
  if [[ -n "$1" && "$1" == "$2" ]] && { [[ "$3" == "$1" ]] || { [[ "$3" == *+ ]] && (( ${3%+} <= $1 )); }; }; then
    echo ok
  else
    fail=1; echo MISMATCH
  fi
}
fail=0
for k in 12 30 47; do for n in 3 5 8; do
  d="k=$k;n=$n"
  a=$($highs "$here/prodle.mzn" -D "$d" 2>&1 | obj)
  b=$($highs "$here/prodle-plain.mzn" -D "$d" 2>&1 | obj)
  c=$(gecode "$here/prodle.mzn" -D "$d")
  ok=$(check "$a" "$b" "$c")
  echo "prodle $d  highs+bb=$a highs-plain=$b gecode+bb=$c $ok"
done; done
for n in 3 5 8 12; do
  d="n=$n"
  a=$($highs "$here/scramble.mzn" -D "$d" 2>&1 | obj)
  b=$($highs "$here/scramble-plain.mzn" -D "$d" 2>&1 | obj)
  c=$(gecode "$here/scramble.mzn" -D "$d")
  ok=$(check "$a" "$b" "$c")
  echo "scramble $d  highs+bb=$a highs-plain=$b gecode+bb=$c $ok"
done
exit $fail
