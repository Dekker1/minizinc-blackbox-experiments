#!/usr/bin/env bash
# Interface conformance check for the MiniZinc blackbox extension.
#
# Split into two groups on purpose.
#
# REQUIRED is what the benchmarks actually rely on: a functional value propagator
# reached through `blackbox_dll`, returning an objective that arrives in the model
# intact. All three models in models/ use that and nothing else.
#
# REPORTED is the rest of the documented interface -- the `blackbox_exec`
# transport, and the bounds propagators. Worth measuring, because the paper
# describes them, but not worth failing a cluster install over: exec-mode support
# is platform- and build-dependent, and some builds answer
#
#   Error: BlackBoxExec: Persistent process blackboxes are not supported on this
#   platform
#
# which says nothing about whether the experiments can run. See FINDINGS.md #18.
set -u
cd "$(dirname "$0")"

command -v minizinc >/dev/null || {
  echo "minizinc is not on PATH." >&2
  echo "Build the pinned software and load it from the repository root:" >&2
  echo "  ./software/install.sh && source ./env.sh" >&2
  exit 1
}

required_fail=0 pass=0 reported_fail=0

check() { # check <required|reported> <name> <expected> <command...>
  local kind=$1 name=$2 want=$3; shift 3
  local err out
  err=$(mktemp)
  out=$("$@" 2>"$err")
  if [[ "$out" == *"$want"* ]]; then
    echo "  ok   $name"; pass=$((pass+1))
  elif [[ "$kind" == reported ]] && grep -qi 'not supported on this platform' "$err"; then
    echo "  n/a  $name: unsupported on this platform (does not affect the benchmarks)"
  else
    echo "  FAIL $name: wanted '$want', got '${out//$'\n'/ | }'"
    # The solver's own message is the whole diagnostic. Discarding it turns any
    # failure into an unactionable "=====ERROR=====".
    if [[ -s "$err" ]]; then
      sed 's/^/         /' "$err" | grep -v '^ *bb calls=' | head -8
    fi
    echo "         reproduce: (cd smoketest && $* )"
    if [[ "$kind" == required ]]; then
      required_fail=$((required_fail+1))
    else
      reported_fail=$((reported_fail+1))
    fi
  fi
  rm -f "$err"
}

cc -O2 -dynamiclib -o libbbshim.dylib ../bb/bbshim.c 2>/dev/null \
  || cc -O2 -shared -fPIC -o libbbshim.so ../bb/bbshim.c

for s in gecode chuffed; do
  echo "$s:"
  # --- required: the transport and propagator shape the benchmarks use --------
  # A functional value propagator over blackbox_dll, whose result must reach the
  # model. `var int: o = f(x)[1]` would silently report the par stub's value
  # instead (FINDINGS.md #1), so this checks the number as well as the plumbing.
  check required "dll transport + objective" "obj=-91" minizinc --solver $s dll.mzn

  # --- reported: the rest of the documented interface ------------------------
  check reported "relational value propagator (exec)" "x = [1, 2, 2" \
    minizinc --solver $s relational.mzn
  check reported "functional value propagator (exec)" "r = [12, 5]" \
    minizinc --solver $s functional.mzn
  check reported "bounds propagator (exec)"           "sum = 10" \
    minizinc --solver $s bounds.mzn
  check reported "bounds propagator + reason (exec)"  "sum = 10" \
    minizinc --solver $s bounds_reason.mzn
  check reported "objective reaches the model (exec)" "obj=-30" \
    minizinc --solver $s objective.mzn
done

# HiGHS takes only blackbox_dll with integer arguments, which is what the
# benchmarks use, so it runs only the required check.
echo "highs:"
check required "dll transport + objective" "obj=-91" \
  minizinc --solver org.minizinc.mip.highs.blackbox-poc dll.mzn

echo
echo "$pass passed, $required_fail required failed, $reported_fail reported failed"
if [[ $required_fail -gt 0 ]]; then
  echo "The benchmarks cannot run on this install." >&2
  exit 1
fi
if [[ $reported_fail -gt 0 ]]; then
  echo "Parts of the documented interface fail here; the benchmarks are unaffected," >&2
  echo "but the paper should not claim those parts work on this platform." >&2
fi
exit 0
