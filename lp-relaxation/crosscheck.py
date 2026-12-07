#!/usr/bin/env python3
"""Cross-check every configuration and model on the small instances.

    uv run python lp-relaxation/crosscheck.py            # one run at a time
    uv run python lp-relaxation/crosscheck.py --jobs 4

The 11 instances of instances/small (mknap1-01 to -05, weing1, pb5, gap1-1,
gap1-3, gap1-5, gap5-2) run in every configuration of bench.py with every
model key, 30 s each, through bench.run, common/bench.py and the collector,
as a campaign run does. `highs-noreason`, the ablation of HiGHS's
explanations, runs only the models with the blackbox.

The checks:

- every solution passes validate.py, and the objectives of a run improve;
- no run fails, except the known crashes in bench.KNOWN_CRASHES, which are
  reported by name whether or not they happen;
- every instance has one proved optimum across all runs, at least one run
  proves it, and it equals both the published optimum and the optimum HiGHS
  finds for the instance as a MIP (built here from the .dzn, sharing no code
  with the models or the blackbox).

Runs that reach the limit are listed, not failed: this is a check of
answers, not of speed. The results go to lp-relaxation/results/crosscheck/,
replaced on each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import analysis
import bench
import lpsolve
import validate

OUT = bench.RESULTS / "crosscheck"
SMALL = bench.INSTANCES_DIR / "small"
TIMEOUT_S = 30


def mip_optimum(inst: validate.Instance) -> int:
    """The optimum of the instance as a MIP, solved by HiGHS from the .dzn's data."""
    d = inst.data
    if inst.problem == "mkp":
        n = d["n_items"]
        r = lpsolve.solve(
            d["profit"],
            d["weight"],
            "L" * d["n_dims"],
            d["capacity"],
            [0] * n,
            [1] * n,
            maximise=True,
            integer=True,
        )
    else:
        m, n = d["n_agents"], d["n_jobs"]
        # Column i * n + j: job j goes to agent i.
        rows = [[1 if k % n == j else 0 for k in range(m * n)] for j in range(n)]
        rows += [
            [d["resource"][i][k % n] if k // n == i else 0 for k in range(m * n)] for i in range(m)
        ]
        r = lpsolve.solve(
            [d["value"][k // n][k % n] for k in range(m * n)],
            rows,
            "E" * n + "L" * m,
            [1] * n + d["capacity"],
            [0] * (m * n),
            [1] * (m * n),
            maximise=inst.maximise,
            integer=True,
        )
    if r.status != "optimal":
        raise RuntimeError(f"HiGHS: {r.status}")
    return round(r.objective)


def small_names() -> list[str]:
    return sorted(p.stem for p in SMALL.glob("*.dzn"))


def small_problem(name: str) -> dict:
    """The fields bench.py needs, from the .dzn alone."""
    inst = validate.load_instance(SMALL / f"{name}.dzn")
    return {"name": name, "problem": inst.problem, "maximise": inst.maximise}


def check(table: pd.DataFrame, published: dict[str, int], mip: dict[str, int]) -> list[str]:
    problems = []
    for r in table.itertuples():
        run = (r.problem, r.model_key, r.configuration)
        name = "/".join(run)
        if run in bench.KNOWN_CRASHES and r.outcome == "error":
            continue
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{name}: {r.outcome} {r.invalid_reason or ''}".rstrip())
        if not r.improving:
            problems.append(f"{name}: the objectives do not improve")
    for problem, group in table.groupby("problem"):
        proved = sorted(group[group["status"] == "OPTIMAL_SOLUTION"]["objective"].unique())
        if not proved:
            problems.append(f"{problem}: no run proves the optimum")
        elif proved != [published[problem]] or proved != [mip[problem]]:
            problems.append(
                f"{problem}: proved {proved}, published {published[problem]}, "
                f"HiGHS MIP {mip[problem]}"
            )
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
    args = p.parse_args()

    names = small_names()
    insts = {n: validate.load_instance(SMALL / f"{n}.dzn") for n in names}
    published = {n: i.known_optimum for n, i in insts.items()}
    mip = {n: mip_optimum(i) for n, i in insts.items()}
    for n in names:
        if not published[n]:
            sys.exit(f"FAIL {n}: no published optimum")

    shutil.rmtree(OUT, ignore_errors=True)
    problems_ = [small_problem(n) for n in names]
    keys = list(bench.MODELS)
    todo = {
        s: [(q, k) for q in problems_ for k in keys if s != "highs-noreason" or bench.MODELS[k].lp]
        for s in bench.SETTINGS
    }
    bench.run(
        todo,
        OUT,
        slurm=False,
        jobs=args.jobs,
        dry_run=False,
        timeout_s=TIMEOUT_S,
        directory=SMALL,
        run_set="crosscheck",
    )
    table = pd.concat(
        [analysis.collect_run(record.parent) for record in sorted(OUT.glob("*/run.json"))],
        ignore_index=True,
    )
    table.drop(columns=["objectives"]).to_csv(OUT / "collected.csv", index=False)

    cols = ["problem", "model_key", "configuration", "outcome", "objective", "time_s", "effort"]
    pd.set_option("display.width", 200)
    print(table[cols].sort_values(cols[:3]).to_string(index=False))
    for r in table[table["outcome"] == "limit"].itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration} reached the limit")
    for line in known_crash_report(table):
        print(line)

    problems = check(table, published, mip)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(
        f"\ncross-check OK: {len(table)} runs agree with the published optima and HiGHS "
        f"on {len(names)} instances"
    )


if __name__ == "__main__":
    main()
