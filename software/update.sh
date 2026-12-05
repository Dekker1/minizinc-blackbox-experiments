#!/usr/bin/env bash
# Move a pinned dependency to another version, as one squashed subtree commit.
#
#   ./software/update.sh minizinc 2.11.1
#   ./software/update.sh gecode release-6.6.1
#
# Afterwards rebuild (./software/install.sh) and rerun every experiment whose
# results should be comparable: the version is part of the experiment.
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"

name=${1:?usage: update.sh <minizinc|gecode|chuffed|chuffed-ek|huub|or-tools|highs> <tag, branch or commit>}
ref=${2:?usage: update.sh <component> <tag, branch or commit>}
case "${name}" in
  minizinc)   remote=https://github.com/MiniZinc/libminizinc.git ;;
  gecode)     remote=https://github.com/Gecode/gecode.git ;;
  chuffed)    remote=https://github.com/chuffed/chuffed.git ;;
  chuffed-ek) remote=https://github.com/aekh/chuffed.git ;;
  huub)       remote=https://github.com/huub-solver/huub.git ;;
  or-tools)   remote=https://github.com/google/or-tools.git ;;
  highs)      remote=https://github.com/ERGO-Code/HiGHS.git ;;
  *) echo "unknown component: ${name}" >&2; exit 1 ;;
esac
git subtree pull --prefix "software/${name}" "${remote}" "${ref}" --squash \
  -m "Update software/${name} to ${ref}"
