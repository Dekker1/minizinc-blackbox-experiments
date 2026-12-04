#!/usr/bin/env bash
# Check that software/install holds the pinned stack and that it runs.
# install.sh calls this after a full build. Run it by hand after a partial one.
set -euo pipefail
SOFTWARE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${SOFTWARE}/install"
export PATH="${PREFIX}/bin:${PATH}"
fail=0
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

echo "software in ${PREFIX}:"
check "minizinc is 2.11.0" sh -c 'minizinc --version | grep -q "version 2.11.0"'
# The harness loads these with Python's json, which is stricter than MiniZinc.
for msc in "${PREFIX}"/share/minizinc/solvers/*.msc; do
  check "$(basename "${msc}") is valid JSON" python3 -m json.tool "${msc}"
done
for id in org.gecode.gecode org.chuffed.chuffed org.chuffed.chuffed_ek; do
  check "solver ${id} is registered" sh -c "minizinc --solvers | grep -q '(${id},'"
done
probe=$(mktemp "${TMPDIR:-/tmp}/probe.XXXXXX")
printf 'var 1..3: x;\nconstraint x > 2;\nsolve satisfy;\n' > "${probe}.mzn"
for id in org.gecode.gecode org.chuffed.chuffed org.chuffed.chuffed_ek; do
  check "solver ${id} solves a model" sh -c "minizinc --solver ${id} ${probe}.mzn | grep -q 'x = 3'"
done
rm -f "${probe}" "${probe}.mzn"
check "MiniZinc evaluator (test_mzn_eval)" test_mzn_eval
for lib in gini_bb spread_bb gini_val spread_val; do
  check "blackbox library ${lib}" sh -c "ls ${PREFIX}/lib/lib${lib}.* >/dev/null"
done
[[ ${fail} -eq 0 ]] || { echo "the installed software cannot run the experiments" >&2; exit 1; }
