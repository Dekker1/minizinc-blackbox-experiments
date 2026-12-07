#!/usr/bin/env python3
"""Cross-check every configuration and model on the small instances.

    uv run python planning-scheduling/crosscheck.py            # one run at a time
    uv run python planning-scheduling/crosscheck.py --jobs 4

The prototype's 10 cross-check instances (bench.CROSSCHECK: c10j2m1,
c10j2m2, c10j3m1, c10j4m1, de10j3m1, de10j3m2, df14j3m1, df14j3m2, e10j2m1
and e10j2m2) run in every configuration of bench.py (those of the grid,
gecode-assign and HiGHS's) with every model key, 30 s each, through
bench.run, common/bench.py and the collector, as a campaign run does.
`highs-noreason`, the ablation of HiGHS's explanations, runs only the
models with the blackbox.

The checks:

- every solution passes validate.py, and the costs of a run decrease;
- no run fails, except the known crashes in bench.KNOWN_CRASHES, which are
  reported by name whether or not they happen;
- every instance has one proved answer across all runs (an optimum, or
  unsatisfiability), at least one run proves it, and it equals the answer
  of the time-indexed MIP (reference.py), solved here by HiGHS;
- every configuration proves that answer with at least one model, except
  those in NO_PROOF_NEEDED.

Runs that reach the limit are listed, not failed: this is a check of
answers, not of speed. Gecode with the jobs search reaches the limit on
c10j2m1, c10j3m1, e10j2m1 and e10j2m2 with every model, so `gecode` is in
NO_PROOF_NEEDED; its solutions are still validated, any answer it proves
must be the MIP's, and `gecode-assign` must prove every instance. The MIP
answers are also merged into
results/reference.csv. The runs go to planning-scheduling/results/crosscheck/,
replaced on each run. --collect-only checks the runs already there
without running anything (after a change to the checks or the validator).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "instances"))

import analysis
import bench
import hooker
import reference
import validate

OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 30
MIP_LIMIT_S = 120

# Configurations that need not prove every answer within TIMEOUT_S: what is
# known about why.
NO_PROOF_NEEDED = {
    "gecode": "the jobs search, without learning, does not prove c10j2m1, c10j3m1, e10j2m1 "
    "or e10j2m2 in 30 s with any model",
}


def mip_answers(names: list[str]) -> dict[str, dict]:
    """The reference MIP's answer for each instance, solved now."""
    out = {}
    for name in names:
        r = reference.solve(validate.parse_dzn(hooker.path_of(name)), MIP_LIMIT_S)
        if r["status"] not in reference.ANSWERED:
            sys.exit(f"FAIL {name}: the reference MIP gives no answer ({r['status']})")
        out[name] = {"instance": name, **r}
    return out


def expected(answer: dict) -> str:
    return "unsat" if answer["status"] == "infeasible" else str(answer["objective"])


def check(table: pd.DataFrame, mip: dict[str, dict]) -> list[str]:
    problems = []
    for r in table.itertuples():
        run = (r.problem, r.model_key, r.configuration)
        name = "/".join(run)
        if run in bench.KNOWN_CRASHES and r.outcome == "error":
            continue
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{name}: {r.outcome} {r.invalid_reason or ''}".rstrip())
        if not r.improving:
            problems.append(f"{name}: the costs do not decrease")
    for problem, group in table.groupby("problem"):
        proved = sorted({a for a in map(analysis._answer, group.itertuples()) if a is not None})
        want = expected(mip[problem])
        if not proved:
            problems.append(f"{problem}: no run proves an answer")
        elif proved != [want]:
            problems.append(f"{problem}: proved {proved}, reference MIP {want}")
        for config, g in group.groupby("configuration"):
            if config not in NO_PROOF_NEEDED and want not in {
                analysis._answer(r) for r in g.itertuples()
            }:
                problems.append(f"{problem}/{config}: no model proves {want}")
    return problems


def known_crash_report(table: pd.DataFrame) -> list[str]:
    lines = []
    for (problem, key, config), what in bench.KNOWN_CRASHES.items():
        hit = table[
            (table["problem"] == problem)
            & (table["model_key"] == key)
            & (table["configuration"] == config)
        ]
        if hit.empty:
            lines.append(f"known crash {problem}/{key}/{config}: not run")
            continue
        r = hit.iloc[0]
        happened = "crashed again" if r.outcome == "error" else f"did not crash ({r.outcome})"
        lines.append(
            f"known crash {problem}/{key}/{config}: {happened}, return code {r.returncode}. {what}"
        )
    return lines


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--collect-only", action="store_true", help="check the existing runs")
    args = p.parse_args()

    names = bench.CROSSCHECK
    missing = [n for n in names if not hooker.path_of(n).exists()]
    if missing:
        sys.exit(f"FAIL {len(missing)} instances missing: run instances/hooker.py prepare")
    mip = mip_answers(names)
    known = reference.load()
    for name, answer in mip.items():
        if known.get(name, {}).get("status") not in reference.ANSWERED:
            known[name] = answer
    reference.save(known)

    keys = list(bench.MODELS)
    if not args.collect_only:
        shutil.rmtree(OUT, ignore_errors=True)
        todo = {
            s: [(n, k) for n in names for k in keys if s != "highs-noreason" or bench.MODELS[k].lp]
            for s in bench.SETTINGS
        }
        bench.run(todo, OUT, slurm=False, jobs=args.jobs, dry_run=False, timeout_s=TIMEOUT_S,
                  run_set="crosscheck")  # fmt: skip
    optima = {n: a["objective"] for n, a in mip.items() if a["status"] == "optimal"}
    table = pd.concat(
        [analysis.collect_run(record.parent, optima) for record in sorted(OUT.glob("*/run.json"))],
        ignore_index=True,
    )
    table.drop(columns=["objectives"]).to_csv(OUT / "collected.csv", index=False)

    cols = ["problem", "model_key", "configuration", "outcome", "objective", "time_s", "effort"]
    pd.set_option("display.width", 200)
    print(table[cols].sort_values(cols[:3]).to_string(index=False))
    limits = table[table["outcome"] == "limit"]
    for r in limits.itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration} reached the limit")
    for line in known_crash_report(table):
        print(line)
    for config, why in NO_PROOF_NEEDED.items():
        g = table[table["configuration"] == config]
        print(f"note: {config} proves {(g['outcome'] == 'solved').sum()} of {len(g)}: {why}")

    problems = check(table, mip)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(
        f"\ncross-check OK: {len(table)} runs, {(table['outcome'] == 'solved').sum()} proved, "
        f"agree with the reference MIP on {len(names)} instances"
    )


if __name__ == "__main__":
    main()
