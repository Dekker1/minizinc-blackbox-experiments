#!/usr/bin/env python3
"""Cross-check every model and solver on small instances, through the campaign's own path.

    uv run python transitions/crosscheck.py

The test instances (instances/selection.json, "test") are rebuilt into
transitions/results/crosscheck/instances/ and run through bench.py's
configurations, common/bench.py and the collector, exactly as a campaign
run set is. Its run sets:

    igp             4 IGP instances x {table, pwl, bb-pwl, bb-pwl-coarse}  x MAIN
    sine            3 sine instances x the same plus {bb-sine, bb-sine-coarse}
                                                                   x MAIN
    highs           the igp and sine rows                          x highs
    highs-noreason  the igp and sine rows of the blackbox models   x highs-noreason
    control         every test instance x {bb-pwl with an incomplete blueprint}
                                                                   x LCG and highs

The checks:

- no run fails, proves a wrong optimum or reports a feasible instance
  unsatisfiable, and every solution passes the validator;
- every optimum proved for an instance is the brute-force optimum over all
  tours (sine instances) or the value recorded below (IGP instances), and
  every model of every instance is proved by at least one configuration.
  Runs that reach the limit are listed, not failed: this is a check of
  answers, not of speed (CP-SAT with the plain models needs more than a
  minute on sine-n8-T1000-s1);
- Gecode with the fixed search explores the same number of nodes with every
  model that solves an instance: the models propagate to the same fixpoint;
- the control: with the incomplete blueprint (tests/reason-incomplete.mzn),
  Chuffed, Huub, CP-SAT and HiGHS each give at least one wrong answer (an
  invalid solution, a wrong optimum, unsatisfiable, or an error), so they do
  build their explanations from the blueprint, and the coarse ablation
  measures something.

The results go to transitions/results/crosscheck/, replaced on each run.
"""

from __future__ import annotations

import argparse
import itertools
import shutil
import sys
from pathlib import Path

import pandas as pd

from common import collect
from transitions import bench, make_instances, tdlib, validate

HERE = Path(__file__).resolve().parent
OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 20

# Proved by every configuration in the study and here. ari18x is ari18r with
# exact speeds: rounding the speeds to 0.01 does not move this optimum.
KNOWN = {
    "ari18r-15_70_A_100_A1-S1": 599,
    "ari18x-15_70_A_100_A1-S1": 599,
    "ari15-15_70_A_A1-S1": 878,
    "ari15-15_70_A_A1-S10": 8771,
}

CONTROL = bench.Model(
    ("models/td-bb-pwl.mzn", "tests/reason-incomplete.mzn"), "-pwl.dzn", blackbox=True
)
MUST_FAIL_CONTROL = ("chuffed", "huub", "cpsat", "highs")


def brute_force(inst: tdlib.Instance) -> int | None:
    best = None
    for perm in itertools.permutations(range(inst.n)):
        v = tdlib.earliest_tour(inst, list(perm))
        if v is not None and (best is None or v < best):
            best = v
    return best


def run_sets(names: list[str]) -> dict[str, bench.RunSet]:
    igp = [n for n in names if not n.startswith("sine")]
    sine = [n for n in names if n.startswith("sine")]
    exact = ["table", "pwl", "bb-pwl", "bb-pwl-coarse"]
    sine_models = [*exact, "bb-sine", "bb-sine-coarse"]

    def rows(keep) -> list[tuple[str, str]]:
        """The igp and sine rows of the models that `keep` accepts."""
        grid = [(i, m) for i in igp for m in exact] + [(i, m) for i in sine for m in sine_models]
        return [(i, m) for i, m in grid if keep(m)]

    return {
        "igp": bench.RunSet(bench.grid(igp, exact, bench.MAIN), TIMEOUT_S),
        "sine": bench.RunSet(bench.grid(sine, sine_models, bench.MAIN), TIMEOUT_S),
        "highs": bench.RunSet({"highs": rows(lambda _m: True)}, TIMEOUT_S),
        "highs-noreason": bench.RunSet(
            {"highs-noreason": rows(lambda m: bench.MODELS[m].blackbox)}, TIMEOUT_S
        ),
        "control": bench.RunSet(
            bench.grid(names, ["bb-pwl-incomplete"], [*bench.LCG, "highs"]), TIMEOUT_S
        ),
    }


def expected_optima(names: list[str], directory: Path) -> dict[str, int]:
    out = {}
    for name in names:
        inst = tdlib.Instance.load(directory / f"{name}.json")
        out[name] = brute_force(inst) if inst.family == "sine" else KNOWN[name]
    return out


def check(table: pd.DataFrame, control: pd.DataFrame, optima: dict[str, int]) -> list[str]:
    problems = []
    for r in table.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{run}: {r.outcome} ({r.status})")
        if r.valid is False:
            problems.append(f"{run}: invalid: {r.invalid_reason}")
    problems += wrong_answers(table, optima)
    for (problem, model), group in table.groupby(["problem", "model_key"]):
        if not (group["outcome"] == "solved").any():
            problems.append(f"{problem}/{model}: no configuration proves the optimum")
    # Only solved runs: a run stopped at the limit has explored part of the tree.
    gecode = table[(table["configuration"] == "gecode-fixed") & (table["outcome"] == "solved")]
    for problem, group in gecode.groupby("problem"):
        if group["nodes"].nunique() != 1:
            trees = dict(zip(group["model_key"], group["nodes"], strict=True))
            problems.append(f"{problem}: Gecode trees differ between models: {trees}")
    for solver in MUST_FAIL_CONTROL:
        runs = control[control["configuration"].str.startswith(solver)]
        if not wrong_answers(runs, optima):
            problems.append(f"control: {solver} gave no wrong answer with an incomplete blueprint")
    return problems


def wrong_answers(runs: pd.DataFrame, optima: dict[str, int]) -> list[str]:
    """Runs that answered something false, or whose solver caught itself doing so."""
    wrong = []
    for r in runs.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        if r.valid is False:
            wrong.append(f"{run}: invalid solution")
        elif r.status == "UNSATISFIABLE":
            wrong.append(f"{run}: unsatisfiable")
        elif r.status == "OPTIMAL_SOLUTION" and r.objective != optima[r.problem]:
            wrong.append(f"{run}: optimum {r.objective}, expected {optima[r.problem]}")
        elif r.outcome == "error":
            wrong.append(f"{run}: error")
    return wrong


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=6)
    args = p.parse_args()

    shutil.rmtree(OUT, ignore_errors=True)
    make_instances.build("test", out=OUT / "instances", quiet=True)
    directory = OUT / "instances" / "test"
    names = sorted(p.stem for p in directory.glob("*.json") if not p.name.endswith(".stats.json"))
    optima = expected_optima(names, directory)

    bench.MODELS["bb-pwl-incomplete"] = CONTROL
    tables = {}
    for name, spec in run_sets(names).items():
        run_dir = OUT / name
        bench.run(
            name,
            bench.mzn_runs(name, spec)[name],
            spec.timeout_s,
            run_dir,
            slurm=False,
            jobs=args.jobs,
            dry_run=False,
            directory=lambda _name: directory,
        )
        t = collect.collect(run_dir, validator=validate.validate)
        t["model_key"] = t["model"].map(bench.model_key)
        t.to_csv(run_dir / "collected.csv", index=False)
        tables[name] = t

    campaign = ["igp", "sine", "highs", "highs-noreason"]
    table = pd.concat([tables[name] for name in campaign], ignore_index=True)
    cols = ["problem", "model_key", "configuration", "outcome", "objective", "effort", "time_s"]
    print(table[cols].to_string(index=False))
    print("\ncontrol, incomplete blueprint:")
    print(tables["control"][cols[:6]].to_string(index=False))
    for line in wrong_answers(tables["control"], optima):
        print(f"  wrong (as intended): {line}")
    for r in table[table["outcome"] == "limit"].itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration} reached the limit ({r.status})")

    problems = check(table, tables["control"], optima)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"\ncross-check OK: {len(table)} runs agree on {len(optima)} optima")


if __name__ == "__main__":
    main()
