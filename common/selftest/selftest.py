#!/usr/bin/env python3
"""Run a small run set through the whole harness and check what comes out.

    uv run python common/selftest/selftest.py             # locally, 2 runs at a time
    uv run python common/selftest/selftest.py --slurm --dry-run

Golomb rulers with 5, 8 and 11 marks, on the four pinned solvers through the
wrapper, plus Gecode under a 1 MB memory cap, with a 3 s limit. The checks:

- every run has its mzn-bench files and a side file with a peak RSS;
- every solution passes the validator, and no two configurations disagree
  about an optimum;
- 5 and 8 marks are solved, to the known optima 11 and 34;
- 11 marks is either out of reach in 3 s or solved to 72;
- the capped Gecode runs on 11 marks are memouts.

The results go to common/selftest/results/, which is replaced on each run.
"""

from __future__ import annotations

import argparse
import itertools
import shutil
import sys
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, collect, solvers

HERE = Path(__file__).resolve().parent
OPTIMA = {"golomb-5": 11, "golomb-8": 34, "golomb-11": 72}
TIMEOUT = timedelta(seconds=3)
CAP_MB = 1


def validate(instance: dict, solution: dict) -> str | None:
    """A Golomb ruler: starts at 0, increasing, all distances distinct."""
    mark = solution["solution"]["mark"]
    m = int(instance["problem"].split("-")[1])
    if len(mark) != m:
        return f"{len(mark)} marks, expected {m}"
    if mark[0] != 0 or any(a >= b for a, b in itertools.pairwise(mark)):
        return f"marks {mark} do not start at 0 and increase"
    distances = [b - a for i, a in enumerate(mark) for b in mark[i + 1 :]]
    if len(set(distances)) != len(distances):
        return f"marks {mark} repeat a distance"
    if solution["solution"].get("objective", mark[-1]) != mark[-1]:
        return f"objective {solution['solution']['objective']} is not the length {mark[-1]}"
    return None


def configurations(run_dir: Path) -> list[Configuration]:
    plain = {
        "gecode": solvers.GECODE,
        "chuffed": solvers.CHUFFED,
        "huub": solvers.HUUB,
        "cpsat": solvers.CPSAT,
    }
    configs = [
        Configuration(name=name, solver=solvers.wrapped_solver(sid, name, run_dir))
        for name, sid in plain.items()
    ]
    configs.append(
        Configuration(
            name="gecode-capped",
            solver=solvers.wrapped_solver(solvers.GECODE, "gecode-capped", run_dir, CAP_MB),
        )
    )
    return configs


def check(table) -> list[str]:
    problems = []

    def expect(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    for r in table.itertuples():
        run = f"{r.problem}/{r.configuration}"
        expect(r.outcome != "missing", f"{run}: no mzn-bench results")
        expect(r.peak_rss_mb is not None and r.peak_rss_mb > 0, f"{run}: no side file")
        expect(r.valid is not False, f"{run}: invalid: {r.invalid_reason}")
        if r.configuration == "gecode-capped":
            if r.problem == "golomb-11":
                expect(r.outcome == "memout", f"{run}: {r.outcome}, expected memout")
            continue
        if r.problem in ("golomb-5", "golomb-8"):
            expect(r.outcome == "solved", f"{run}: {r.outcome}, expected solved")
        else:
            expect(r.outcome in ("solved", "limit"), f"{run}: {r.outcome}")
        if r.status == "OPTIMAL_SOLUTION":
            expect(
                r.objective == OPTIMA[r.problem],
                f"{run}: optimum {r.objective}, expected {OPTIMA[r.problem]}",
            )
        expect(r.effort is not None, f"{run}: no effort statistic")
    expect(not table["optimum_conflict"].any(), "configurations disagree about an optimum")
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--slurm", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--jobs", type=int, default=2)
    args = p.parse_args()

    run_dir = HERE / "results"
    shutil.rmtree(run_dir, ignore_errors=True)
    bench.run(
        instances=HERE / "instances.csv",
        base=HERE,
        configurations=configurations(run_dir),
        out_dir=run_dir,
        timeout=TIMEOUT,
        job_name="harness-selftest",
        mem_cap_mb=None,
        slurm=args.slurm,
        jobs=args.jobs,
        dry_run=args.dry_run,
    )
    if args.dry_run or args.slurm:
        return

    table = collect.collect(run_dir, validator=validate)
    table.to_csv(run_dir / "collected.csv", index=False)
    cols = ["problem", "configuration", "outcome", "objective", "time_s", "effort", "peak_rss_mb"]
    print(table[cols].to_string(index=False))
    problems = check(table)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print("self-test OK")


if __name__ == "__main__":
    main()
