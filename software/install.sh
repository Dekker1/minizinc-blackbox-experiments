#!/usr/bin/env bash
# Build the pinned software stack from the subtrees in software/ into
# software/install, then write env.sh at the repository root.
#
#   ./software/install.sh            # build everything
#   source ./env.sh                  # put it on PATH
#
# What is built, in order:
#   minizinc    MiniZinc 2.11.0 (compiler, libmzn and its headers)
#   gecode      Gecode 6.6.2 (fzn-gecode)
#   chuffed     Chuffed 0.14.0 (fzn-chuffed)
#   chuffed-ek  Ek's Chuffed with native Gini/Spread propagators, installed as
#               the separate solver org.chuffed.chuffed_ek (fzn-chuffed_ek)
#   huub        Huub 100.1.0 with the blackbox proof of concept, upstream's
#               diffn fix 18dd4f4 and a CaDiCaL fix for a crash in conflict
#               analysis (software/huub/CRASH-pb5.md), installed as the solver
#               solutions.huub.blackbox-poc (needs cargo)
#   or-tools    OR-Tools 9.15 CP-SAT with the blackbox proof of concept, in its
#               own prefix install/or-tools, as the solver
#               com.google.ortools.sat.blackbox-poc (fzn-cp-sat)
#   highs       HiGHS 1.16.1 with the blackbox proof of concept, as a shared
#               library (libhighs): the LP solver behind the lp-relaxation
#               blackbox, and the MIP solver org.minizinc.mip.highs.blackbox-poc
#               (fzn-highs, which runs MiniZinc's HiGHS interface on it)
#   mzn-eval    our MiniZinc evaluator library (not a subtree, see its README)
#   gini-spread/blackboxes  the Gini/Spread blackbox libraries
#   kakuro/blackboxes  the Kakuro bounds propagator, written in MiniZinc
#   transitions/blackboxes  the time-dependent transition blackbox libraries
#   relu/blackboxes  the ReLU network blackbox library
#   energy/blackboxes  the energetic-reasoning blackbox library
#   packing/blackboxes  the square-packing blackbox library
#   dispersion/blackboxes  the p-dispersion blackbox library
#   queueing/blackboxes  the queueing-control blackbox library
#   lp-relaxation/blackboxes  the LP-relaxation blackbox library (needs highs)
#   lp-relax    liblp_relax, the propagator of MiniZinc's automatic LP
#               relaxation (--lp-relax, lp-auto/README.md; needs highs)
#   probe       the value blackbox software/check.sh calls through each solver
#
#   ./software/install.sh gecode chuffed   # rebuild only some components
#
# Set JOBS to limit build parallelism. Set CMAKE_GENERATOR (e.g. Ninja) as usual.
set -euo pipefail

# pwd -P: the generated files (blackbox_libs.mzn, fzn-highs, env.sh) name the
# physical path. A SLURM task rewrites the paths into its local copy of
# software/install (common/task.py), and one spelling per file is simpler to
# check than a symlink and its target.
SOFTWARE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT="$(cd "${SOFTWARE}/.." && pwd -P)"
PREFIX="${SOFTWARE}/install"
BUILD="${SOFTWARE}/build"
JOBS="${JOBS:-}"

# The run path of the installed binaries and libraries. On Linux it is relative
# ($ORIGIN, the directory of the file itself), so that a copy of
# software/install on a node's local disk loads its libraries from the copy,
# not from shared storage (common/task.py). An absolute DT_RPATH comes before
# LD_LIBRARY_PATH, so the environment cannot change it later.
if [[ "$(uname -s)" == Darwin ]]; then
  INSTALL_RPATH="${PREFIX}/lib"
else
  INSTALL_RPATH='$ORIGIN/../lib'
fi

command -v cmake >/dev/null || { echo "error: cmake is required" >&2; exit 1; }

mkdir -p "${PREFIX}" "${BUILD}"

build() { # build <name> <source dir> [cmake args...]
  local name=$1 src=$2
  shift 2
  echo "==> ${name}"
  cmake -S "${src}" -B "${BUILD}/${name}" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="${PREFIX}" \
    -DCMAKE_PREFIX_PATH="${PREFIX}" \
    -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
    -DCMAKE_INSTALL_LIBDIR=lib \
    -DCMAKE_INSTALL_RPATH="${INSTALL_RPATH}" \
    "$@"
  cmake --build "${BUILD}/${name}" --config Release --parallel ${JOBS}
  cmake --install "${BUILD}/${name}" --config Release
}

# MiniZinc first, and told not to look for solvers: it would otherwise link
# Gecode or Chuffed into the compiler as in-process backends, and which ones it
# found would depend on what happens to be installed on the machine.
#
# MZN_MIMALLOC_OVERRIDE=OFF: libmzn is also linked into mzn-eval, which a solver
# loads with dlopen. A library that replaces malloc for the whole process must
# not be loaded into someone else's process. mimalloc still allocates AST nodes.
step_minizinc() {
build minizinc "${SOFTWARE}/minizinc" \
  -DMZN_MIMALLOC_OVERRIDE=OFF \
  -DCMAKE_DISABLE_FIND_PACKAGE_Gecode=ON \
  -DCMAKE_DISABLE_FIND_PACKAGE_chuffed=ON \
  -DCMAKE_DISABLE_FIND_PACKAGE_Geas=ON \
  -DCMAKE_DISABLE_FIND_PACKAGE_atlantis=ON \
  -DCMAKE_DISABLE_FIND_PACKAGE_OsiCBC=ON \
  -DCMAKE_DISABLE_FIND_PACKAGE_HIGHS=ON
}

step_gecode() {
build gecode "${SOFTWARE}/gecode" \
  -DGECODE_ENABLE_QT=OFF -DGECODE_ENABLE_GIST=OFF -DGECODE_ENABLE_EXAMPLES=OFF \
  -DGECODE_ENABLE_CPPROFILER=OFF -DGECODE_ENABLE_MPFR=OFF
}

# Chuffed's chuffed.msc ends a list with a trailing comma. MiniZinc accepts
# it; Python's json does not, and mzn-bench loads a job's solver config with
# minizinc.Solver.load. Drop the comma.
strict_json() { perl -0pi -e 's/,(\s*[\]}])/$1/g' "$@"; }

step_chuffed() {
build chuffed "${SOFTWARE}/chuffed"
strict_json "${PREFIX}/share/minizinc/solvers/chuffed.msc"
}

step_chuffed_ek() {
# Ek's Chuffed installs under the same names as Chuffed (fzn-chuffed,
# chuffed.msc, share/minizinc/chuffed), so it goes to its own prefix and is
# copied in under different names.
EK_PREFIX="${BUILD}/chuffed-ek-install"
echo "==> chuffed-ek"
cmake -S "${SOFTWARE}/chuffed-ek" -B "${BUILD}/chuffed-ek" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="${EK_PREFIX}" \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5
cmake --build "${BUILD}/chuffed-ek" --config Release --parallel ${JOBS}
rm -rf "${EK_PREFIX}"
cmake --install "${BUILD}/chuffed-ek" --config Release
install -m 755 "${EK_PREFIX}/bin/fzn-chuffed" "${PREFIX}/bin/fzn-chuffed_ek"
rm -rf "${PREFIX}/share/minizinc/chuffed_ek"
cp -R "${EK_PREFIX}/share/minizinc/chuffed" "${PREFIX}/share/minizinc/chuffed_ek"
# Its fzn_cumulative passes a 2-d calendar to a builtin. Current MiniZinc only
# accepts 1-d arrays for FlatZinc builtins, so flatten it (as bench_bb did).
sed -i.bak \
  -e 's/chuffed_cumulative_cal(s, d, r, b, index1, index2, cal, tc, rho, resCal)/chuffed_cumulative_cal(s, d, r, b, index1, index2, array1d(cal), tc, rho, resCal)/' \
  -e 's/array\[int,int\] of int: cal, array\[int\] of int: tc/array[int] of int: cal, array[int] of int: tc/' \
  "${PREFIX}/share/minizinc/chuffed_ek/fzn_cumulative.mzn"
rm -f "${PREFIX}/share/minizinc/chuffed_ek/fzn_cumulative.mzn.bak"
sed \
  -e 's/"id": "[^"]*"/"id": "org.chuffed.chuffed_ek"/' \
  -e 's/"name": "[^"]*"/"name": "Chuffed (Ek, Gini\/Spread)"/' \
  -e 's#"mznlib": "[^"]*"#"mznlib": "../chuffed_ek"#' \
  -e 's#"executable": "[^"]*"#"executable": "../../../bin/fzn-chuffed_ek"#' \
  "${EK_PREFIX}/share/minizinc/solvers/chuffed.msc" \
  > "${PREFIX}/share/minizinc/solvers/chuffed_ek.msc"
strict_json "${PREFIX}/share/minizinc/solvers/chuffed_ek.msc"
}

# Huub is a Cargo workspace, not CMake. --locked builds exactly Cargo.lock;
# the crates come from crates.io, so this step needs network access.
step_huub() {
echo "==> huub"
command -v cargo >/dev/null || { echo "error: cargo is required for Huub" >&2; exit 1; }
local manifest="${SOFTWARE}/huub/Cargo.toml" target="${BUILD}/huub"
mkdir -p "${PREFIX}/bin" "${PREFIX}/share/minizinc/solvers"
cargo build --release --locked -p huub-cli --manifest-path "${manifest}" \
  --target-dir "${target}" ${JOBS:+-j "${JOBS}"}
install -m 755 "${target}/release/huub" "${PREFIX}/bin/huub"
rm -rf "${PREFIX}/share/minizinc/huub"
cp -R "${SOFTWARE}/huub/share/minizinc/huub" "${PREFIX}/share/minizinc/huub"
# Huub's own generator writes the solver config, with every Huub option as an
# extra flag and paths relative to the config file. A separate id keeps it
# apart from a stock Huub installed elsewhere on the machine.
local msc="${BUILD}/huub/huub.msc"
cargo run --release --locked -p xtask --manifest-path "${manifest}" \
  --target-dir "${target}" -- mzn-config --output-path "${msc}" >/dev/null
sed -e 's/"id": "[^"]*"/"id": "solutions.huub.blackbox-poc"/' \
  -e 's/"name": "[^"]*"/"name": "Huub (blackbox PoC)"/' \
  "${msc}" > "${PREFIX}/share/minizinc/solvers/huub.msc"
}

# OR-Tools builds its dependencies itself (BUILD_DEPS), fetching them at pinned
# versions, so this step needs network access. fzn-cp-sat links them as shared
# libraries through an rpath to ../lib, so OR-Tools gets a prefix of its own
# rather than mixing its abseil, protobuf and zlib into install/lib.
step_or_tools() {
local prefix="${PREFIX}/or-tools"
echo "==> or-tools"
cmake -S "${SOFTWARE}/or-tools" -B "${BUILD}/or-tools" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="${prefix}" \
  -DCMAKE_INSTALL_LIBDIR=lib \
  -DBUILD_DEPS=ON -DBUILD_FLATZINC=ON \
  -DBUILD_SAMPLES=OFF -DBUILD_EXAMPLES=OFF -DBUILD_TESTING=OFF \
  -DBUILD_MATH_OPT=OFF -DBUILD_PYTHON=OFF -DBUILD_JAVA=OFF -DBUILD_DOTNET=OFF \
  -DUSE_COINOR=OFF -DUSE_HIGHS=OFF -DUSE_SCIP=OFF -DUSE_PDLP=OFF -DUSE_GLPK=OFF \
  -DUSE_GUROBI=OFF -DUSE_XPRESS=OFF -DUSE_CPLEX=OFF
cmake --build "${BUILD}/or-tools" --config Release --parallel ${JOBS}
rm -rf "${prefix}"
cmake --install "${BUILD}/or-tools" --config Release
# OR-Tools' own config has the id cp-sat and paths relative to its prefix.
# Point it at install/or-tools, give it an id of its own so that it cannot be
# mistaken for a stock CP-SAT, and pass the time limit on with -t (fzn-cp-sat
# accepts it), so that a timed-out run still reports its best solution. The
# version OR-Tools derives from git is meaningless in a subtree (9.15.9999).
mkdir -p "${PREFIX}/share/minizinc/solvers"
sed -e 's/"id": "[^"]*"/"id": "com.google.ortools.sat.blackbox-poc"/' \
  -e 's/"name": "[^"]*"/"name": "OR-Tools CP-SAT (blackbox PoC)"/' \
  -e 's/"version": "[^"]*"/"version": "9.15"/' \
  -e 's#"mznlib": "[^"]*"#"mznlib": "../../../or-tools/share/minizinc/cp-sat"#' \
  -e 's#"executable": "[^"]*"#"executable": "../../../or-tools/bin/fzn-cp-sat"#' \
  -e 's/"stdFlags": \["-a", "-i", "-f", "-p", "-r", "-s", "-v"\]/"stdFlags": ["-a", "-i", "-f", "-p", "-r", "-s", "-t", "-v"]/' \
  "${prefix}/share/minizinc/solvers/cp-sat.msc" \
  > "${PREFIX}/share/minizinc/solvers/cp-sat.msc"
grep -q '"-t"' "${PREFIX}/share/minizinc/solvers/cp-sat.msc" \
  || { echo "error: cp-sat.msc: could not add -t to stdFlags" >&2; exit 1; }
}

# HiGHS, as a shared library and nothing else: no executable, tests, examples
# or zlib (which only reads compressed model files). The lp-relaxation
# blackbox links it through the rpath that build() sets.
#
# As a MiniZinc solver, HiGHS runs inside MiniZinc (solvers/MIP), which loads
# the library at run time. fzn-highs runs the pinned MiniZinc's HiGHS
# interface on a FlatZinc file with this library, so that HiGHS is an
# executable with a solver config like the others: the harness wraps it the
# same way, and no other libhighs on the machine can be picked up. MiniZinc's
# -t limits compilation and solving together, so fzn-highs turns -t into the
# solver's own --solver-time-limit, and -a into -i (intermediate solutions).
# MiniZinc type-checks a FlatZinc file against the solver library, which does
# not declare the blackbox annotations (blackbox_dll), so fzn-highs passes a
# prelude that includes their declarations along with the file.
step_highs() {
build highs "${SOFTWARE}/highs" \
  -DBUILD_SHARED_LIBS=ON -DBUILD_CXX_EXE=OFF -DBUILD_TESTING=OFF -DBUILD_EXAMPLES=OFF \
  -DZLIB=OFF
local ext=so
[[ "$(uname -s)" == Darwin ]] && ext=dylib
cat > "${PREFIX}/bin/fzn-highs" <<SH
#!/bin/sh
# Generated by software/install.sh: absolute paths on this machine.
n=\$#
while [ "\$n" -gt 0 ]; do
  arg=\$1
  shift
  case \$arg in
    -t) set -- "\$@" --solver-time-limit ;;
    -a) set -- "\$@" -i ;;
    *) set -- "\$@" "\$arg" ;;
  esac
  n=\$((n - 1))
done
exec "${PREFIX}/bin/minizinc" --solver org.minizinc.mip.highs \\
  --highs-dll "${PREFIX}/lib/libhighs.${ext}" "\$@" "${PREFIX}/share/fzn-highs/prelude.mzn"
SH
chmod 755 "${PREFIX}/bin/fzn-highs"
mkdir -p "${PREFIX}/share/fzn-highs"
echo 'include "experimental/blackbox.mzn";' > "${PREFIX}/share/fzn-highs/prelude.mzn"
# The brute-force test of the user propagator interface, which check.sh runs.
c++ -std=c++17 -O2 -I"${PREFIX}/include/highs" "${SOFTWARE}/probe/highs_user_propagator.cpp" \
  -L"${PREFIX}/lib" -lhighs -Wl,-rpath,"${PREFIX}/lib" -o "${PREFIX}/bin/test_highs_user_propagator"
cat > "${PREFIX}/share/minizinc/solvers/highs.msc" <<'JSON'
{
  "id": "org.minizinc.mip.highs.blackbox-poc",
  "name": "HiGHS (blackbox PoC)",
  "description": "MiniZinc's HiGHS interface on HiGHS with user propagators",
  "version": "1.16.1",
  "mznlib": "../linear",
  "executable": "../../../bin/fzn-highs",
  "tags": ["mip", "float", "int", "highs"],
  "stdFlags": ["-a", "-i", "-p", "-r", "-s", "-t", "-v"],
  "supportsMzn": false,
  "supportsFzn": true,
  "needsSolns2Out": true,
  "needsMznExecutable": false,
  "needsStdlibDir": false,
  "isGUIApplication": false
}
JSON
}

step_mzn_eval() { build mzn-eval "${SOFTWARE}/mzn-eval"; }
step_blackboxes() {
  build gini-spread-blackboxes "${ROOT}/gini-spread/blackboxes"
  # The models name the libraries through this generated file, with absolute
  # paths. Resolving a bare name through the library path would also work, but
  # macOS removes DYLD_LIBRARY_PATH whenever a system binary (/bin/bash,
  # xargs, ...) starts a process, so it would fail depending on how a run
  # was started.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    for lib in gini_bb spread_bb gini_val spread_val; do
      echo "string: ${lib}_lib = \"${PREFIX}/lib/lib${lib}.${ext}\";"
    done
  } > "${ROOT}/gini-spread/models/blackbox_libs.mzn"
}

step_kakuro() {
  build kakuro-blackboxes "${ROOT}/kakuro/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: kakuro_bb_lib = \"${PREFIX}/lib/libkakuro_bb.${ext}\";"
  } > "${ROOT}/kakuro/models/blackbox_libs.mzn"
}

step_transitions() {
  build transitions-blackboxes "${ROOT}/transitions/blackboxes"
  # Absolute paths, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    for lib in tdpwl tdsine; do
      echo "string: ${lib}_lib = \"${PREFIX}/lib/lib${lib}.${ext}\";"
    done
  } > "${ROOT}/transitions/models/blackbox_libs.mzn"
}

step_relu() {
  build relu-blackboxes "${ROOT}/relu/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: nn_bb_lib = \"${PREFIX}/lib/libnn_bb.${ext}\";"
  } > "${ROOT}/relu/models/blackbox_libs.mzn"
}

step_energy() {
  build energy-blackboxes "${ROOT}/energy/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: energy_bb_lib = \"${PREFIX}/lib/libenergy_bb.${ext}\";"
  } > "${ROOT}/energy/models/blackbox_libs.mzn"
}

step_packing() {
  build packing-blackboxes "${ROOT}/packing/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: packing_bb_lib = \"${PREFIX}/lib/libpacking_bb.${ext}\";"
  } > "${ROOT}/packing/models/blackbox_libs.mzn"
}

step_dispersion() {
  build dispersion-blackboxes "${ROOT}/dispersion/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: pdisp_bb_lib = \"${PREFIX}/lib/libpdisp_bb.${ext}\";"
  } > "${ROOT}/dispersion/models/blackbox_libs.mzn"
}

step_queueing() {
  build queueing-blackboxes "${ROOT}/queueing/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: queue_bb_lib = \"${PREFIX}/lib/libqueue_bb.${ext}\";"
  } > "${ROOT}/queueing/models/blackbox_libs.mzn"
}

step_lp_relaxation() {
  build lp-relaxation-blackboxes "${ROOT}/lp-relaxation/blackboxes"
  # An absolute path, for the reason given in step_blackboxes.
  local ext=so
  [[ "$(uname -s)" == Darwin ]] && ext=dylib
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: lp_bb_lib = \"${PREFIX}/lib/liblp_bb.${ext}\";"
  } > "${ROOT}/lp-relaxation/models/blackbox_libs.mzn"
}

# The toy blackboxes of highs-blackbox/tests, which cross-check HiGHS with a
# blackbox against plain models of the same constraints.
step_highs_toys() {
  echo "==> highs-toys"
  local flags=(-shared -fPIC) ext=so
  [[ "$(uname -s)" == Darwin ]] && flags=(-dynamiclib) && ext=dylib
  mkdir -p "${PREFIX}/lib"
  cc -O2 "${flags[@]}" -o "${PREFIX}/lib/libhighs_testbb.${ext}" "${ROOT}/highs-blackbox/tests/testbb.c"
  {
    echo "% Generated by software/install.sh: absolute paths on this machine."
    echo "string: testbb_lib = \"${PREFIX}/lib/libhighs_testbb.${ext}\";"
  } > "${ROOT}/highs-blackbox/tests/blackbox_libs.mzn"
}

# The propagator of the compiler's automatic LP relaxation. MiniZinc finds it
# relative to its own share directory, so nothing is generated.
step_lp_relax() { build lp-relax "${SOFTWARE}/lp-relax"; }

step_probe() {
  echo "==> probe"
  local flags=(-shared -fPIC) ext=so
  [[ "$(uname -s)" == Darwin ]] && flags=(-dynamiclib) && ext=dylib
  mkdir -p "${PREFIX}/lib"
  cc -O2 "${flags[@]}" -o "${PREFIX}/lib/libbbprobe.${ext}" "${SOFTWARE}/probe/bbprobe.c"
}

ALL=(minizinc gecode chuffed chuffed_ek huub or_tools highs mzn_eval blackboxes kakuro transitions relu energy packing dispersion queueing lp_relaxation highs_toys lp_relax probe)
STEPS=("${@:-${ALL[@]}}")
for step in "${STEPS[@]}"; do
  step=${step//-/_}
  declare -F "step_${step}" >/dev/null || { echo "unknown component: ${step}" >&2; exit 1; }
  "step_${step}"
done

cat > "${ROOT}/env.sh" <<'EOF'
# Generated by software/install.sh. Source it before running anything:
#   source ./env.sh
_bb_prefix="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)/software/install"
case ":$PATH:" in
  *":$_bb_prefix/bin:"*) ;;
  *) export PATH="$_bb_prefix/bin:$PATH" ;;
esac
# lib/ holds libminizinc-eval and the blackbox libraries.
case ":${LD_LIBRARY_PATH:-}:" in
  *":$_bb_prefix/lib:"*) ;;
  *) export LD_LIBRARY_PATH="$_bb_prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" ;;
esac
# MiniZinc reads solver configs from MZN_SOLVER_PATH before ~/.minizinc, the
# user's mzn_solver_path and the system directories (such as Homebrew's), and
# the first config with a requested id wins. Putting ours first makes
# `--solver org.gecode.gecode` run the pinned Gecode on a machine with others.
case ":${MZN_SOLVER_PATH:-}:" in
  *":$_bb_prefix/share/minizinc/solvers:"*) ;;
  *) export MZN_SOLVER_PATH="$_bb_prefix/share/minizinc/solvers${MZN_SOLVER_PATH:+:$MZN_SOLVER_PATH}" ;;
esac
unset _bb_prefix
EOF

# A full build ends by checking that the result can actually run the experiments.
if [[ $# -eq 0 ]]; then
  "${SOFTWARE}/check.sh"
fi
