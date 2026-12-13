#!/usr/bin/env python3
"""Run the Kakuro example locally: each solver on each instance, with and
without the bounds propagator, and write one CSV row per pair.

    source ../env.sh
    uv run python bench.py                   # all solvers, one run each
    uv run python bench.py --solvers gecode --runs 12 --warmup 2

The search statistics are deterministic. With --runs above 1, the times are
the median over the runs kept after the warm-up runs.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from common import solvers  # noqa: E402

SOLVERS = {
    "gecode": solvers.GECODE,
    "chuffed": solvers.CHUFFED,
    "huub": solvers.HUUB,
    "cpsat": solvers.CPSAT,
}
STATS = ["flatTime", "solveTime", "nodes", "failures", "propagations", "solutions"]
TIMES = {"flatTime", "solveTime"}


def run(solver_id: str, instance: Path, bb: bool) -> dict[str, str]:
    cmd = [
        "minizinc", "--solver", solver_id, "-s",
        str(ROOT / "models" / "kakuro.mzn"), str(instance),
        f"-Dbb_enable={'true' if bb else 'false'};",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"{' '.join(cmd)} failed:\n{out.stderr}")
    stats = {}
    for line in out.stdout.splitlines():
        if line.startswith("%%%mzn-stat: "):
            key, _, value = line.removeprefix("%%%mzn-stat: ").partition("=")
            stats[key] = value.strip('"')
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solvers", nargs="+", choices=SOLVERS, default=list(SOLVERS))
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--warmup", type=int, default=0)
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "kakuro.csv")
    args = ap.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["solver", "instance", "bb_enable", *STATS])
        for name in args.solvers:
            for instance in sorted((ROOT / "instances").glob("*.dzn")):
                for bb in (False, True):
                    runs = [run(SOLVERS[name], instance, bb) for _ in range(args.warmup + args.runs)]
                    kept = runs[args.warmup:]
                    row = []
                    for key in STATS:
                        values = [r[key] for r in kept if key in r]
                        if not values:
                            row.append("")
                        elif key in TIMES:
                            row.append(f"{statistics.median(float(v) for v in values):.6g}")
                        else:
                            if len(set(values)) > 1:
                                print(f"warning: {name} {instance.name} bb={bb}: {key} varies", file=sys.stderr)
                            row.append(values[0])
                    writer.writerow([name, instance.stem, str(bb).lower(), *row])
                    print(name, instance.stem, bb, dict(zip(STATS, row)))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
