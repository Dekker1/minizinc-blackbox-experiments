#!/usr/bin/env python3
"""Cross-check every formulation and solver on small instances, through the campaign's path.

    uv run python dispersion/crosscheck.py

The 12 small instances of instances/small (n = 12, 16, 20; euclid and
uniform; two seeds) run in every configuration of bench.py with every
formulation it runs (FORMULATIONS and HIGHS_FORMULATIONS), 20 s each,
through bench.run, common/bench.py and the collector, as a campaign run
does.

The checks:

- no run fails, and every solution passes the validator;
- every instance has one proved optimum across all runs, at least one run
  proves it, and brute.py finds the same value;
- a proved optimum equals the smallest distance of its own solution (the
  blackbox formulations bound min_distance only from above).

Runs that reach the limit are listed, not failed: this is a check of
answers, not of speed. The results go to dispersion/results/crosscheck/,
replaced on each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys

import pandas as pd

from common import collect
from dispersion import analysis, bench, brute, validate
from dispersion.instances import generate

OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 20


def small_stems() -> list[str]:
    return sorted(p.name[: -len(".json")] for p in generate.SMALL.glob("*.json"))


def small_data(stem: str, key: str) -> str:
    return bench.data_files(stem, key, generate.SMALL)


def check(table: pd.DataFrame, optima: dict[str, int]) -> list[str]:
    problems = []
    for r in table.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{run}: {r.outcome} {r.invalid_reason or ''}".rstrip())
        if r.status == "OPTIMAL_SOLUTION":
            distance, _ = validate.load_instance(validate.instance_file(r.data_file))
            actual = validate.smallest_distance(distance, r.last_sites)
            if actual != r.objective:
                problems.append(f"{run}: proved {r.objective}, its solution has {actual}")
    for problem, group in table.groupby("problem"):
        proved = sorted(group[group["status"] == "OPTIMAL_SOLUTION"]["objective"].unique())
        if not proved:
            problems.append(f"{problem}: no run proves the optimum")
        elif proved != [optima[problem]]:
            problems.append(f"{problem}: proved {proved}, brute force {optima[problem]}")
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=6)
    args = p.parse_args()

    stems = small_stems()
    for stem in stems:
        generate.write_bb(generate.SMALL, stem)
    optima = {}
    for stem in stems:
        result = brute.optimum(*validate.load_instance(generate.SMALL / f"{stem}.dzn"))
        if result is None:
            sys.exit(f"FAIL {stem}: brute force finds no solution")
        optima[stem] = result[0]

    shutil.rmtree(OUT, ignore_errors=True)
    formulations = {**bench.FORMULATIONS, **bench.HIGHS_FORMULATIONS}
    cells = {s: [(i, m) for i in stems for m in ms] for s, ms in formulations.items()}
    bench.run(
        cells,
        OUT,
        slurm=False,
        jobs=args.jobs,
        dry_run=False,
        timeout_s=TIMEOUT_S,
        data=small_data,
        run_set="crosscheck",
    )
    table = collect.collect_tree(
        OUT, pattern="*/run.json", validator=validate.validate, keep_solutions=True
    )
    table = analysis.solution_columns(table)
    table["model_key"] = table["model"].map(bench.model_key)
    table.drop(columns=["objective_trace", "last_sites"]).to_csv(OUT / "collected.csv", index=False)

    cols = ["problem", "model_key", "configuration", "outcome", "objective", "time_s"]
    print(table[cols].sort_values(cols[:3]).to_string(index=False))
    for r in table[table["outcome"] == "limit"].itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration} reached the limit")

    problems = check(table, optima)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"\ncross-check OK: {len(table)} runs agree with brute force on {len(stems)} instances")


if __name__ == "__main__":
    main()
