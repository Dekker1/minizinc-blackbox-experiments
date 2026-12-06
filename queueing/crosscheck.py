#!/usr/bin/env python3
"""Cross-check every configuration on the small instances, through the campaign's path.

    uv run python queueing/crosscheck.py

The 12 small instances of instances/small (S = 6, 8, 10, 12; at most 924
policies) run in every configuration of bench.py with every formulation it
runs (both float models, the table and both blackboxes in Gecode; the table
and both blackboxes in Chuffed, Huub and CP-SAT; the model's search for
every solver and free search for all but Gecode), 20 s each, through
bench.run, common/bench.py and the collector, as a campaign run does.

The checks:

- no run errors and every solution passes the validator (validate.py,
  exact arithmetic);
- every proved optimum equals brute.py's, every instance has at least one
  proof, and no solution beats brute force;
- no run claims unsatisfiability (every instance is feasible), except as
  the known problem below.

Runs that reach the limit are listed, not failed: this checks answers, not
speed. One known problem is reported and not failed: Gecode reports the
PSums float model unsatisfiable on q-s012-3, because MiniZinc 2.11.0 prints
one of its float constants with 16 digits (README, "Correctness"). It
takes Gecode about 20 s of CPU time to get there, so at this limit the run
ends at the limit instead when the machine is busy. The check fails if PSums is wrong
anywhere else, and says when the known problem does not show.

Results go to queueing/results/crosscheck/, replaced on each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys

import pandas as pd

from common.bench import RunSet
from queueing import analysis, bench, brute
from queueing.instances import generate

OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 20
KNOWN = {("q-s012-3", "psums")}


def small_data(stem: str) -> str:
    return bench.data_file(stem, generate.SMALL)


def check(table: pd.DataFrame, optima: dict[str, int]) -> tuple[list[str], list[str]]:
    """(problems, known)."""
    problems, known = [], []
    for r in table.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        if r.status == "UNSATISFIABLE":
            if (r.problem, r.model_key) in KNOWN:
                known.append(f"{run}: UNSATISFIABLE (known PSums problem)")
            else:
                problems.append(f"{run}: claims unsatisfiable; brute force {optima[r.problem]}")
            continue
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{run}: {r.outcome} {r.invalid_reason or r.error or ''}".rstrip())
        if r.status == "OPTIMAL_SOLUTION" and r.objective != optima[r.problem]:
            problems.append(f"{run}: proved {r.objective}, brute force {optima[r.problem]}")
        if pd.notna(r.objective) and r.objective < optima[r.problem]:
            problems.append(f"{run}: {r.objective} beats brute force {optima[r.problem]}")
    for problem, group in table.groupby("problem"):
        if not (group["status"] == "OPTIMAL_SOLUTION").any():
            problems.append(f"{problem}: no run proves the optimum")
    return problems, known


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()

    stems = generate.small_stems()
    optima = {}
    for stem in stems:
        result = brute.optimum(brute.instance(generate.SMALL / f"{stem}.dzn"))
        if result is None:
            sys.exit(f"FAIL {stem}: brute force finds no solution")
        optima[stem] = result[0]

    shutil.rmtree(OUT, ignore_errors=True)
    cells = {s: [(i, m) for i in stems for m in ms] for s, ms in bench.FORMULATIONS.items()}
    bench.run(
        RunSet(cells, TIMEOUT_S),
        OUT,
        slurm=False,
        jobs=args.jobs,
        dry_run=False,
        data=small_data,
        run_set="crosscheck",
    )
    table = analysis.collect_runs(OUT)
    table.drop(columns=["trace", "objectives"]).to_csv(OUT / "collected.csv", index=False)

    cols = ["problem", "model_key", "configuration", "outcome", "status", "objective", "time_s"]
    print(table[cols].sort_values(cols[:3]).to_string(index=False))
    for r in table[table["outcome"] == "limit"].itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration} reached the limit ({r.status})")

    problems, known = check(table, optima)
    for line in known:
        print(f"KNOWN {line}")
    if not known:
        print(
            "note: the known PSums problem on q-s012-3 did not show in this run (Gecode needs"
            " about 20 s of CPU time to report it, as long as the limit here)"
        )
    for line in problems:
        print(f"FAIL {line}", file=sys.stderr)
    if problems:
        sys.exit(1)
    proved = int((table["status"] == "OPTIMAL_SOLUTION").sum())
    print(
        f"\ncross-check OK: {len(table)} runs, {proved} proofs, all equal to brute force on "
        f"{len(stems)} instances; {int(table['solutions'].sum())} solutions validated"
    )


if __name__ == "__main__":
    main()
