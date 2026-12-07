#!/usr/bin/env python3
"""Cross-check every model and solver on small instances, through the campaign's own path.

    uv run python energy/crosscheck.py

Thirteen small instances run through bench.py's configurations,
common/bench.py and the collector, exactly as a campaign run set does: seven
packing instances (free-5..7, rand-n6-s1, rand-n8-s2, and gap-s1 and gap-s10,
whose optimum is above the area bound) and six PSPLIB sub-projects
(j3013, j3014, j3029 and j3045 with their first 8 jobs, j3013 and j3029 with
their first 10). Every configuration runs every model it can: the table
model, its blackbox and weak-blackbox versions, and the alternative-shapes
model with its blackbox (the optional-task form for Gecode, the 0-or-w form
for the others, which have no optional cumulative). HiGHS runs the cells
of its run set: every model in `highs`, every blackbox model in
`highs-noreason`.

The checks:

- no run fails, and every solution passes the validator;
- every instance has one proved optimum across all runs, at least one run
  proves it, and it is the optimum the showcase study's own cross-check
  found (STUDY_OPTIMA). Runs that reach the limit are listed, not failed:
  this is a check of answers, not of speed.

The results go to energy/results/crosscheck/, replaced on each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys

import pandas as pd

from common import collect
from energy import bench, validate

OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 20

# The optima of the study's cross-check (results/energy-crosscheck), where
# Gecode, Chuffed and Huub proved the same value with every model.
STUDY_OPTIMA = {
    "free-5": 11,
    "free-6": 13,
    "free-7": 16,
    "rand-n6-s1": 9,
    "rand-n8-s2": 11,
    "gap-s1": 9,
    "gap-s10": 18,
    "j3013_1-f2-k8": 14,
    "j3014_1-f2-k8": 10,
    "j3029_1-f2-k8": 17,
    "j3045_1-f2-k8": 19,
    "j3013_1-f2-k10": 16,
    "j3029_1-f2-k10": 24,
}

ALTERNATIVE = {"gecode": ["altopt", "altopt-bb"]}
DEFAULT_ALTERNATIVE = ["altvars", "altvars-bb"]


def run_sets() -> dict[str, bench.RunSet]:
    cells: dict[str, list[tuple[str, str]]] = {}
    for setting in bench.SETTINGS:
        solver = setting.split("-")[0]
        models = ["table", "table-bb", "table-bbweak"]
        models += ALTERNATIVE.get(solver, DEFAULT_ALTERNATIVE)
        models = bench.HIGHS_CELLS.get(setting, models)
        cells[setting] = [(i, m) for i in STUDY_OPTIMA for m in models]
    return {"all": bench.RunSet(cells, TIMEOUT_S)}


def check(table: pd.DataFrame, optima: dict[str, int]) -> list[str]:
    problems = []
    for r in table.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{run}: {r.outcome} {r.invalid_reason or ''}".rstrip())
        if r.status == "UNSATISFIABLE":
            problems.append(f"{run}: unsatisfiable")
    for problem, group in table.groupby("problem"):
        proved = sorted(group[group["status"] == "OPTIMAL_SOLUTION"]["objective"].unique())
        if not proved:
            problems.append(f"{problem}: no run proves the optimum")
        elif proved != [optima[problem]]:
            problems.append(
                f"{problem}: proved {proved}, the study's cross-check {optima[problem]}"
            )
        below = group[group["objective"] < optima[problem]]
        for r in below.itertuples():
            problems.append(f"{problem}/{r.model_key}/{r.configuration}: below the optimum")
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=6)
    args = p.parse_args()

    shutil.rmtree(OUT, ignore_errors=True)
    parts = []
    for name, spec in run_sets().items():
        run_dir = OUT / name
        bench.run(name, spec, run_dir, slurm=False, jobs=args.jobs, dry_run=False)
        for record in sorted(run_dir.glob("*/*/run.json")):
            t = collect.collect(record.parent, validator=validate.validate)
            t["model_key"] = t["model"].map(bench.model_key)
            parts.append(t)
    table = pd.concat(parts, ignore_index=True)
    table.to_csv(OUT / "collected.csv", index=False)

    cols = ["problem", "model_key", "configuration", "outcome", "objective", "effort", "time_s"]
    print(table[cols].to_string(index=False))
    for r in table[table["outcome"] == "limit"].itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration} reached the limit ({r.status})")

    problems = check(table, STUDY_OPTIMA)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"\ncross-check OK: {len(table)} runs agree on {len(STUDY_OPTIMA)} optima")


if __name__ == "__main__":
    main()
