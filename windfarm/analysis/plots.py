"""Anytime-performance figure: how far each configuration is from the best, over time.

`mzn-bench plot-primal-integral` assumes minimisation and sums raw objectives, so
for `windfarm`, a maximisation, its curves run backwards
and instances of different magnitude are added together. This plots the gap to
the best objective anyone reached on that instance, which is dimensionless, has
the same orientation for both senses, and can be averaged across instances.

    uv run python -m analysis.plots windfarm objectives.csv --out paper/

The x axis is wall-clock. Evaluation counts are the fairer currency for the
tables (see the README), but a reader also wants to know how quickly a method
becomes useful, and that is a question about time.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis.tables import benchmark_sense


def gap_curves(df: pd.DataFrame, sense: str, grid: np.ndarray) -> pd.DataFrame:
    """Mean gap to the best-known objective, per configuration, on a shared time grid."""
    better = max if sense == "max" else min
    best_known = df.groupby("data_file").objective.agg("max" if sense == "max" else "min")

    rows = []
    for (config, data_file), run in df.groupby(["configuration", "data_file"]):
        run = run.sort_values("time")
        best = best_known[data_file]
        incumbent, curve = None, []
        idx = 0
        times = run.time.to_numpy()
        objs = run.objective.to_numpy()
        for t in grid:
            while idx < len(times) and times[idx] <= t:
                incumbent = objs[idx] if incumbent is None else better(incumbent, objs[idx])
                idx += 1
            if incumbent is None:
                curve.append(np.nan)  # nothing found yet: a gap of 100% would be a lie
            else:
                curve.append(abs(best - incumbent) / abs(best) * 100)
        rows.append(pd.DataFrame({"t": grid, "gap": curve, "configuration": config}))

    return pd.concat(rows).groupby(["configuration", "t"]).gap.mean().reset_index()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("benchmark")
    p.add_argument("objectives_csv", type=Path)
    p.add_argument("--instances", type=Path, default=None)
    p.add_argument("--out", type=Path, default=Path("paper"))
    p.add_argument("--points", type=int, default=200)
    args = p.parse_args()

    root = Path(__file__).resolve().parent.parent
    instances_csv = args.instances or root / "models" / args.benchmark / "instances.csv"
    sense = benchmark_sense(args.benchmark, instances_csv)

    df = pd.read_csv(args.objectives_csv).dropna(subset=["objective", "time"])
    if df.empty:
        raise SystemExit(f"{args.objectives_csv} has no objectives")
    grid = np.linspace(0, df.time.max(), args.points)
    curves = gap_curves(df, sense, grid)

    fig, ax = plt.subplots(figsize=(6, 3.4))
    for config, run in curves.groupby("configuration"):
        style = "-" if config.startswith("mzn-") else "--"
        ax.plot(run.t, run.gap, style, label=config, linewidth=1.4)
    ax.set_xlabel("wall-clock (s)")
    ax.set_ylabel("gap to best known (%)")
    ax.set_title(f"{args.benchmark}: anytime performance")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=7, ncol=2)
    fig.tight_layout()

    args.out.mkdir(parents=True, exist_ok=True)
    for suffix in ("png", "pdf"):
        path = args.out / f"anytime_{args.benchmark}.{suffix}"
        try:
            fig.savefig(path, dpi=150)
            print(f"wrote {path}")
        except Exception as err:  # pdf needs no LaTeX, but never let a figure fail the run
            print(f"skipped {path}: {err}")


if __name__ == "__main__":
    main()
