#!/usr/bin/env python3
"""Reference answers from a time-indexed MIP, solved by HiGHS outside any CP solver.

    uv run python planning-scheduling/reference.py --sets crosscheck main
    uv run python planning-scheduling/reference.py --instances e30j6m1 --time-limit 600

x[m, j, t] = 1 when job j starts on facility m at time t, for every start
that keeps j inside its window on m. Each job starts once; at every time
point the jobs running on a facility use at most its capacity; the cost is
the sum of the chosen assignments' costs. The data are integers, so
discrete time is exact. It shares no code with the models, the blackbox or
the root LP, and every schedule it returns must pass validate.py.

The answers are raw results: results/reference.csv, one row per instance
(status optimal, infeasible or time_limit, the objective, the seconds and
the limit). An instance already answered (optimal or infeasible) is
skipped; one that hit a limit is tried again only with a longer limit.
analysis.py checks every proved optimum and every unsatisfiable answer
against this file. HiGHS runs single-threaded.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "instances"))

import hooker
import lpsolve
import validate

OUT = HERE / "results" / "reference.csv"
FIELDS = ["instance", "status", "objective", "seconds", "time_limit", "columns"]
ANSWERED = {"optimal", "infeasible"}


def build(d: dict) -> tuple:
    """The MIP: costs, sparse columns, row senses, right-hand sides and (m, j, t) per column."""
    n, m, horizon = d["n_jobs"], d["n_machines"], max(d["deadline"])
    # Rows 0 .. n-1: each job starts once. Then one capacity row per
    # facility and time point: row n + f * horizon + tau.
    cost, columns, starts = [], [], []
    for f in range(m):
        for j in range(n):
            p, c = d["duration"][f][j], d["demand"][f][j]
            if c > d["capacity"][f]:
                continue
            for t in range(d["release"][j], d["deadline"][j] - p + 1):
                col = [(j, 1)]
                if c:
                    col += [(n + f * horizon + tau, c) for tau in range(t, t + p)]
                cost.append(d["cost"][f][j])
                columns.append(col)
                starts.append((f, j, t))
    senses = "E" * n + "L" * (m * horizon)
    rhs = [1] * n + [d["capacity"][f] for f in range(m) for _ in range(horizon)]
    return cost, columns, senses, rhs, starts


def solve(d: dict, time_limit: float) -> dict:
    """{status, objective, seconds, columns, time_limit, schedule} for one instance's data."""
    cost, columns, senses, rhs, starts = build(d)
    t0 = time.perf_counter()
    r = lpsolve.solve_columns(
        cost,
        columns,
        senses,
        rhs,
        [0] * len(cost),
        [1] * len(cost),
        maximise=False,
        integer=True,
        time_limit=time_limit,
    )
    seconds = time.perf_counter() - t0
    # An instance with no possible start for some job has no columns for it,
    # and HiGHS then reports the empty row infeasible, as it should.
    objective = round(r.objective) if r.status == "optimal" else None
    schedule = None
    if objective is not None:
        if abs(r.objective - objective) > 1e-6:
            raise RuntimeError(f"fractional MIP objective {r.objective}")
        machine, start = [0] * d["n_jobs"], [0] * d["n_jobs"]
        for (f, j, t), v in zip(starts, r.x, strict=True):
            if v > 0.5:
                machine[j], start[j] = f + 1, t
        schedule = {"objective": objective, "machine": machine, "start_time": start}
        err = validate.check_solution(d, schedule)
        if err:
            raise RuntimeError(f"the MIP schedule is invalid: {err}")
    return {
        "status": r.status,
        "objective": objective,
        "seconds": round(seconds, 3),
        "time_limit": time_limit,
        "columns": len(cost),
        "schedule": schedule,
    }


def load(path: Path = OUT) -> dict[str, dict]:
    """results/reference.csv as {instance: row}, with objective an int or None."""
    if not path.exists():
        return {}
    out = {}
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            row["objective"] = int(row["objective"]) if row["objective"] else None
            row["time_limit"] = float(row["time_limit"])
            out[row["instance"]] = row
    return out


def optima(path: Path = OUT) -> dict[str, int]:
    return {k: r["objective"] for k, r in load(path).items() if r["status"] == "optimal"}


def infeasible(path: Path = OUT) -> set[str]:
    return {k for k, r in load(path).items() if r["status"] == "infeasible"}


def save(known: dict[str, dict], path: Path = OUT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for name in sorted(known):
            w.writerow(known[name])


def main() -> None:
    import bench

    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--sets", nargs="+", choices=sorted(bench.SETS), default=[])
    p.add_argument("--instances", nargs="+", default=[])
    p.add_argument("--time-limit", type=float, default=60, help="seconds per instance")
    args = p.parse_args()
    wanted = bench.select(args.sets, args.instances)
    if not wanted:
        raise SystemExit("name --sets or --instances")
    known = load()
    for name in wanted:
        old = known.get(name)
        if old and (old["status"] in ANSWERED or old["time_limit"] >= args.time_limit):
            continue
        r = solve(validate.parse_dzn(hooker.path_of(name)), args.time_limit)
        known[name] = {"instance": name, **r}
        save(known)
        print(f"{name}: {r['status']} {r['objective']} in {r['seconds']} s", flush=True)


if __name__ == "__main__":
    main()
