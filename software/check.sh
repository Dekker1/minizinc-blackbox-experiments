#!/usr/bin/env bash
# Check that software/install holds the pinned stack and that it runs.
# install.sh calls this after a full build. Run it by hand after a partial one.
set -euo pipefail
SOFTWARE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${SOFTWARE}/install"
export PATH="${PREFIX}/bin:${PATH}"
# As env.sh does: the pinned solver configs come before any others.
export MZN_SOLVER_PATH="${PREFIX}/share/minizinc/solvers${MZN_SOLVER_PATH:+:${MZN_SOLVER_PATH}}"
fail=0
SOLVERS="org.gecode.gecode org.chuffed.chuffed org.chuffed.chuffed_ek solutions.huub.blackbox-poc
  com.google.ortools.sat.blackbox-poc org.minizinc.mip.highs.blackbox-poc"
# The solvers that implement MiniZinc's blackbox interface.
BLACKBOX_SOLVERS="org.gecode.gecode org.chuffed.chuffed solutions.huub.blackbox-poc
  com.google.ortools.sat.blackbox-poc org.minizinc.mip.highs.blackbox-poc"
check() { # check <description> <command...>
  local what=$1; shift
  if out=$("$@" 2>&1); then
    echo "  ok    ${what}"
  else
    echo "  FAIL  ${what}" >&2
    echo "${out}" | sed 's/^/        /' >&2
    fail=1
  fi
}
# resolves_to_prefix <solver id> <model>: the solver library MiniZinc reads
# for this id is under ${PREFIX}, and nothing comes from another installation.
resolves_to_prefix() {
  local libs
  libs=$(minizinc --solver "$1" -v "$2" 2>&1 \
    | sed -n "s/^processing file '\(.*\/share\/minizinc\/[^/']*\)\/.*/\1/p" \
    | grep -v '/share/minizinc/std$' | sort -u)
  echo "${libs}"
  [[ -n "${libs}" ]] && ! grep -qv "^${PREFIX}/" <<<"${libs}"
}

echo "software in ${PREFIX}:"
check "minizinc is 2.11.0" sh -c 'minizinc --version | grep -q "version 2.11.0"'
check "gecode is 6.6.2" \
  grep -q '"version": "6.6.2"' "${PREFIX}/share/minizinc/solvers/gecode.msc"
# The harness loads these with Python's json, which is stricter than MiniZinc.
for msc in "${PREFIX}"/share/minizinc/solvers/*.msc; do
  check "$(basename "${msc}") is valid JSON" python3 -m json.tool "${msc}"
done
for id in ${SOLVERS}; do
  check "solver ${id} is registered" sh -c "minizinc --solvers | grep -q '(${id},'"
done
probe=$(mktemp "${TMPDIR:-/tmp}/probe.XXXXXX")
printf 'var 1..3: x;\nconstraint x > 2;\nsolve satisfy;\n' > "${probe}.mzn"
for id in ${SOLVERS}; do
  # Another installation of the same solver (Homebrew's Gecode, say) must not
  # win: the solver library MiniZinc reads has to be the pinned one.
  check "solver ${id} resolves to ${PREFIX}" resolves_to_prefix "${id}" "${probe}.mzn"
  check "solver ${id} solves a model" sh -c "minizinc --solver ${id} ${probe}.mzn | grep -q 'x = 3'"
done

# Six rectangles of variable shape and total area 11 cannot fit a 2 x 5 strip.
# Huub 100.1.0's diffn, searching the corners before the shapes, reports a
# placement with overlapping rectangles; upstream's fix 18dd4f4, which
# software/huub carries, makes it report the instance unsatisfiable.
cat > "${probe}-diffn.mzn" <<'MZN'
include "globals.mzn";
array[1..6] of int: area = [1, 1, 1, 1, 3, 4];
array[1..6] of var 0..1: x;
array[1..6] of var 0..4: y;
array[1..6] of var 1..2: w;
array[1..6] of var 1..5: h;
constraint forall(i in 1..6)(w[i] * h[i] = area[i] /\ x[i] + w[i] <= 2 /\ y[i] + h[i] <= 5);
constraint diffn(x, y, w, h);
solve :: seq_search([
  int_search(y, smallest, indomain_min),
  int_search(x, smallest, indomain_min),
  int_search(w, input_order, indomain_min),
]) satisfy;
MZN
check "solver solutions.huub.blackbox-poc has the diffn fix" \
  sh -c "minizinc --solver solutions.huub.blackbox-poc ${probe}-diffn.mzn | grep -q UNSATISFIABLE"

# Stock MiniZinc 2.11.0 writes the bound 0.1 + 0.2 as 0.3, one ulp below the
# double it computed. With the backported float printing fix
# (software/minizinc-float-printing), it writes the double in full.
printf 'var 0.0..1.0: x;\nconstraint x >= 0.1 + 0.2;\nsolve minimize x;\n' > "${probe}-float.mzn"
check "minizinc prints floats exactly" \
  sh -c "minizinc --solver org.gecode.gecode -c --fzn /dev/stdout ${probe}-float.mzn | grep -q '0\.30000000000000004'"

# Stock fzn-cp-sat prints no node count; software/or-tools adds its branches
# as the nodes statistic, which the harness records.
check "solver com.google.ortools.sat.blackbox-poc reports nodes" \
  sh -c "minizinc --solver com.google.ortools.sat.blackbox-poc -s ${probe}.mzn | grep -q '^%%%mzn-stat: nodes='"

# Under free search, Huub 100.1.0 with CaDiCaL 2.1.3 prints the optimum of the
# knapsack instance pb5 and then crashes in CaDiCaL's conflict analysis. With
# the patched CaDiCaL that software/huub/vendor carries, it finishes the search.
check "huub has the CaDiCaL conflict analysis fix" \
  sh -c "'${PREFIX}/bin/huub' -f '${SOFTWARE}/huub/crates/huub-cli/corpus/mkp_pb5.fzn.json' | grep -q '^==========$'"

# A value blackbox (software/probe/bbprobe.c, y = (3*x1*x1 + x2) mod 13) must
# be called and its output used: once with fixed inputs, where y = 1, and
# inside an optimisation search, whose optimum is 32.
ext=so
[[ "$(uname -s)" == Darwin ]] && ext=dylib
bb="blackbox_dll(\"${PREFIX}/lib/libbbprobe.${ext}\", [\"3\", \"13\"])"
cat > "${probe}-bb.mzn" <<MZN
include "experimental/blackbox.mzn";
var 0..9: x;
var 0..12: y;
constraint x = 2;
constraint blackbox([x, x], [], [y], []) :: ${bb};
solve satisfy;
MZN
cat > "${probe}-bbopt.mzn" <<MZN
include "experimental/blackbox.mzn";
include "globals.mzn";
array[1..4] of var 0..9: x;
array[1..3] of var 0..12: y;
constraint forall(k in 1..3)(blackbox([x[k], x[k + 1]], [], [y[k]], []) :: ${bb});
constraint alldifferent(y) /\\ sum(x) >= 17;
solve maximize sum(y) - x[1];
output ["objective = \\(sum(y) - x[1])\\n"];
MZN
# A library that cannot be loaded must be reported as an error. A solver that
# reported the model unsatisfiable instead would turn a broken path into a
# wrong result. The marker is read from standard output alone: the loader's
# message on standard error lists every path it tried, and a long one can
# land in the middle of the marker's line.
sed "s#libbbprobe.${ext}#libbbprobe-missing.${ext}#" "${probe}-bb.mzn" > "${probe}-bbmissing.mzn"
for id in ${BLACKBOX_SOLVERS}; do
  check "solver ${id} rejects a missing blackbox library" \
    sh -c "minizinc --solver ${id} ${probe}-bbmissing.mzn 2>/dev/null | grep -q '^=====ERROR=====$'"
  check "solver ${id} calls a value blackbox" \
    sh -c "minizinc --solver ${id} ${probe}-bb.mzn | grep -q 'y = 1'"
  check "solver ${id} optimises through a value blackbox" \
    sh -c "minizinc --solver ${id} ${probe}-bbopt.mzn | grep 'objective' | tail -n 1 | grep -q 'objective = 32'"
done
rm -f "${probe}" "${probe}.mzn" "${probe}-diffn.mzn" "${probe}-float.mzn" "${probe}-bb.mzn" "${probe}-bbopt.mzn" "${probe}-bbmissing.mzn"
check "MiniZinc evaluator (test_mzn_eval)" test_mzn_eval
# The compiler's automatic LP relaxation (lp-auto/README.md): the LP is added,
# the propagator loads from its installed path and is called, and the optimum
# is right. The LP alone is fractional here (2/3 of item 2), so the search
# must still branch.
lpk=$(mktemp "${TMPDIR:-/tmp}/lpknap.XXXXXX")
cat > "${lpk}.mzn" <<'MZN'
array[1..4] of var 0..1: x;
constraint 5 * x[1] + 4 * x[2] + 3 * x[3] + 2 * x[4] <= 9;
solve maximize 10 * x[1] + 7 * x[2] + 4 * x[3] + 3 * x[4];
output ["objective = \(10 * x[1] + 7 * x[2] + 4 * x[3] + 3 * x[4])\n"];
MZN
for id in ${BLACKBOX_SOLVERS}; do
  check "solver ${id} runs the automatic LP relaxation" sh -c \
    "out=\$(LP_RELAX_STATS=1 minizinc --solver ${id} -s --lp-relax ${lpk}.mzn 2>&1) &&
     echo \"\$out\" | grep -q 'lpRelaxStatus=\"added\"' &&
     echo \"\$out\" | grep -q '^lp_relax calls=[1-9]' &&
     echo \"\$out\" | grep 'objective = ' | tail -n 1 | grep -q 'objective = 17'"
done
rm -f "${lpk}" "${lpk}.mzn"
# The LP solver behind the lp-relaxation blackbox (software/probe/highs_lp.py).
check "HiGHS 1.16.1 loads and solves an LP" python3 "${SOFTWARE}/probe/highs_lp.py" "${PREFIX}"
# HiGHS's user propagators on random small MIPs, against brute force
# (software/probe/highs_user_propagator.cpp).
check "HiGHS user propagators agree with brute force" test_highs_user_propagator 400
# HiGHS 1.16.0 declares both MIPs infeasible with presolve on: its
# enumeration presolve drops a substitution whose column it has fixed. 1.16.1
# fixes it (software/highs-presolve-enumeration).
repro="${SOFTWARE}/highs-presolve-enumeration"
check "HiGHS solves the MIPs that 1.16.0 presolved wrongly" python3 "${SOFTWARE}/probe/highs_mip_presolve.py" \
  "${PREFIX}" "${repro}/repro.mps" 10 "${repro}/g12m24-d4-s1.mps" 293
for lib in gini_bb spread_bb gini_val spread_val bbprobe lp_relax; do
  check "blackbox library ${lib}" sh -c "ls ${PREFIX}/lib/lib${lib}.* >/dev/null"
done
[[ ${fail} -eq 0 ]] || { echo "the installed software cannot run the experiments" >&2; exit 1; }
