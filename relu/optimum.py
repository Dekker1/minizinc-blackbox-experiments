#!/usr/bin/env python3
"""Exact optima by dynamic programming, as an independent reference.

    uv run python relu/optimum.py                  # every suite instance, writes instances/optima.csv
    uv run python relu/optimum.py h8x2-t3a ...     # print the optima of some instances

The network's only state is the temperature, so after each step a partial
schedule is summed up by (jobs used, temperature, fan used, last level). Two
partial schedules with the same summary have the same feasible completions,
so only the one with the larger total level needs keeping. The program
expands each step's states by every job, level and fan the budget and the
ramp limit allow, evaluates the network on the new inputs (vectorised, with
the integer weights of nets/<net>.json, like validate.py), drops states above
the limit, and keeps the best total per summary.

It reads no static bounds and no MiniZinc code. Every instance of the suite
takes under 2 s, the 20-step c20a about 15 s. crosscheck.py and analysis.py
check every proved optimum against instances/optima.csv.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np
import pandas as pd

from relu import bench, validate

OPTIMA = bench.HERE / "instances" / "optima.csv"
# The temperature domain's lower end in relu.mzn (trained_lower[Theta]).
THETA_FLOOR = 150


def forward_batch(layers: list, out: dict, x: np.ndarray) -> np.ndarray:
    """validate.forward on every row of x, in int64 (all values stay below 2^26)."""
    h = x
    for layer in layers:
        w = np.array(layer["W"], dtype=np.int64)
        h = np.maximum(h @ w.T + np.array(layer["b"], dtype=np.int64), 0) >> layer["s"]
    v = h @ np.array(out["w"], dtype=np.int64) + out["b"]
    return x[:, 0] + (v >> out["s"])  # arithmetic shift: floor division


def optimum(name: str, data=bench.data_files) -> int | None:
    """The largest total level of instance `name`, or None if it has no solution."""
    net_dzn, inst_dzn = data(name)
    inst = validate.load_instance(inst_dzn)
    layers, out = validate.load_net(net_dzn.with_suffix(".json"))
    n = inst["n_steps"]
    activity = np.array(inst["activity"], dtype=np.int64)
    choices = pd.DataFrame(
        [(lv, f) for lv in range(inst["max_level"] + 1) for f in range(inst["max_fan"] + 1)],
        columns=["level", "fan"],
    )
    summary = ["mask", "theta", "fan_used", "last"]
    states = pd.DataFrame(
        {"mask": [0], "theta": [inst["theta_initial"]], "fan_used": [0], "last": [-1], "total": [0]}
    )
    for t in range(n):
        jobs = [t] if inst["fixed_order"] else list(range(n))
        x = states.merge(pd.DataFrame({"job": jobs}), how="cross")
        x = x[(x["mask"].to_numpy() >> x["job"].to_numpy()) & 1 == 0]
        x = x.merge(choices, how="cross")
        ramp_ok = (x["last"] < 0) | ((x["level"] - x["last"]).abs() <= inst["ramp_limit"])
        x = x[(x["fan_used"] + x["fan"] <= inst["fan_budget"]) & ramp_ok]
        x = x.assign(activity=activity[x["job"].to_numpy()])
        inputs = ["theta", "level", "fan", "activity"]
        keys = x[inputs].drop_duplicates()
        ambient = np.full(len(keys), inst["ambient"][t], dtype=np.int64)
        points = np.column_stack([keys.to_numpy(np.int64), ambient])
        keys = keys.assign(theta_next=forward_batch(layers, out, points))
        x = x.merge(keys, on=inputs)
        x = x[(x["theta_next"] <= inst["theta_max"]) & (x["theta_next"] >= THETA_FLOOR)]
        states = pd.DataFrame(
            {
                "mask": x["mask"].to_numpy() | (1 << x["job"].to_numpy()),
                "theta": x["theta_next"],
                "fan_used": x["fan_used"] + x["fan"],
                "last": x["level"],
                "total": x["total"] + x["level"],
            }
        )
        states = states.groupby(summary, as_index=False)["total"].max()
    return int(states["total"].max()) if len(states) else None


def load(path: Path = OPTIMA) -> dict[str, int]:
    with path.open(newline="") as fh:
        return {r["instance"]: int(r["optimum"]) for r in csv.DictReader(fh)}


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("instances", nargs="*", help="instance names <net>-<spec>")
    args = p.parse_args()
    if args.instances:
        for name in args.instances:
            print(name, optimum(name))
        return
    names = sorted(
        {i for spec in bench.run_sets().values() for r in spec.cells.values() for i, _ in r}
    )
    with OPTIMA.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["instance", "optimum"])
        for name in names:
            value = optimum(name)
            print(name, value)
            w.writerow([name, value])
    print(f"wrote {OPTIMA}")


if __name__ == "__main__":
    main()
