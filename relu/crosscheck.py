#!/usr/bin/env python3
"""Cross-check every model and solver on small instances, through the campaign's own path.

    uv run python relu/crosscheck.py

The cross-check instances (t2a, t3a, t4c in instances/<net>/) run through
bench.py's configurations, common/bench.py and the collector, exactly as a
campaign run set does. Three run sets:

    all      t2a of every network x every model x every configuration that
             can run it (Chuffed with and without lazy literals)
    deep     h8x2-t3a, h8x2-t4c and h32x3-t4c x every blackbox model and
             every configuration, plus each solver's plain baselines
    control  h8x2-t2a, -t3a and -t4c x the interval propagator with an
             incomplete blueprint (tests/relu-bb-incomplete.mzn) x Chuffed,
             Huub, CP-SAT and HiGHS

The checks:

- no run fails, and every solution passes the validator;
- every optimum proved is the one optimum.py's dynamic program finds, and
  every model of every `all` instance is proved by at least one
  configuration. Runs that reach the limit are listed, not failed: this is a
  check of answers, not of speed;
- Gecode explores the same number of nodes with dec-max and dec-qmax, and no
  more than with bb-interval. The decompositions do bb-interval's forward
  reasoning and also propagate back from the temperature limit to the
  inputs. The step search is a static order, so stronger propagation can
  only remove nodes;
- the control: with the incomplete blueprint, Chuffed, Huub, CP-SAT and
  HiGHS each give at least one wrong answer (an invalid solution, a wrong
  optimum, unsatisfiable, or a failed internal solution check), so all four
  build their explanations, or their wake-ups, from the blueprint.

The results go to relu/results/crosscheck/, replaced on each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys

import pandas as pd

from common import collect
from relu import bench, optimum, validate

OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 20

ALL_MODELS = [*bench.PLAIN, *bench.BLACKBOX]
LCG = ["chuffed-step", "chuffed-free", "huub-step", "huub-free", "cpsat-step", "cpsat-free"]
BLACKBOX_SETTINGS = ["gecode-step", *LCG]
BASELINES = {
    "gecode-step": ["dec-max"],
    "chuffed-nolazy-step": ["dec-qmax"],
    "huub-step": ["dec-qmax"],
    "cpsat-step": ["dec-qmax", "dec-bigm"],
}
CONTROL_MODEL = "bb-incomplete"
MUST_FAIL_CONTROL = ("chuffed", "huub", "cpsat", "highs")
SAME_TREE = ["dec-max", "dec-qmax"]
WEAKER = "bb-interval"


def run_sets() -> dict[str, bench.RunSet]:
    t2a = [f"{net}-t2a" for net in bench.NETS]
    deep = ["h8x2-t3a", "h8x2-t4c", "h32x3-t4c"]
    every: dict[str, list[tuple[str, str]]] = {}
    for setting in bench.SETTINGS:
        models = bench.PLAIN if "nolazy" in setting else ALL_MODELS
        every[setting] = [(i, m) for i in t2a for m in models]
    deep_cells: dict[str, list[tuple[str, str]]] = {}
    for setting in bench.SETTINGS:
        models = [*BASELINES.get(setting, []), *(bench.BLACKBOX if "nolazy" not in setting else [])]
        if models:
            deep_cells[setting] = [(i, m) for i in deep for m in models]
    control = {
        s: [(i, CONTROL_MODEL) for i in ["h8x2-t2a", "h8x2-t3a", "h8x2-t4c"]]
        for s in [*LCG, "highs"]
    }
    return {
        "all": bench.RunSet(every, TIMEOUT_S),
        "deep": bench.RunSet(deep_cells, TIMEOUT_S),
        "control": bench.RunSet(control, TIMEOUT_S),
    }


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


def check(table: pd.DataFrame, control: pd.DataFrame, optima: dict[str, int]) -> list[str]:
    problems = []
    for r in table.itertuples():
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{r.problem}/{r.model_key}/{r.configuration}: {r.outcome}")
    problems += wrong_answers(table, optima)
    every = table[table["run_set"] == "all"]
    for (problem, model), group in every.groupby(["problem", "model_key"]):
        if not (group["outcome"] == "solved").any():
            problems.append(f"{problem}/{model}: no configuration proves the optimum")
    gecode = table[(table["configuration"] == "gecode-step") & table["solved"]]
    for problem, group in gecode.groupby("problem"):
        nodes = dict(zip(group["model_key"], group["nodes"], strict=True))
        same = {m: nodes[m] for m in SAME_TREE if m in nodes}
        if len(set(same.values())) > 1:
            problems.append(f"{problem}: Gecode trees differ: {same}")
        if WEAKER in nodes and any(n > nodes[WEAKER] for n in same.values()):
            problems.append(f"{problem}: a decomposition explores more than {WEAKER}: {nodes}")
    for solver in MUST_FAIL_CONTROL:
        runs = control[control["configuration"].str.startswith(solver)]
        if not wrong_answers(runs, optima):
            problems.append(f"control: {solver} gave no wrong answer with an incomplete blueprint")
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=6)
    args = p.parse_args()

    shutil.rmtree(OUT, ignore_errors=True)
    bench.MODELS[CONTROL_MODEL] = "../tests/relu-bb-incomplete.mzn"
    tables = {}
    for name, spec in run_sets().items():
        run_dir = OUT / name
        bench.run(name, spec, run_dir, slurm=False, jobs=args.jobs, dry_run=False)
        parts = []
        for record in sorted(run_dir.glob("*/run.json")):
            t = collect.collect(record.parent, validator=validate.validate)
            t["model_key"] = t["model"].map(bench.model_key)
            parts.append(t)
        t = pd.concat(parts, ignore_index=True)
        t["solved"] = t["outcome"] == "solved"
        t["run_set"] = name
        t.to_csv(run_dir / "collected.csv", index=False)
        tables[name] = t

    table = pd.concat([tables["all"], tables["deep"]], ignore_index=True)
    optima = {name: optimum.optimum(name) for name in sorted(set(table["problem"]))}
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
