#!/usr/bin/env python3
"""Turn raw Gini/Spread results into a summary table and a primal-integral figure.

    uv run python analysis.py                      # results/MinDis and results/MaxEff
    uv run python analysis.py --out ../paper       # where the table and figure go

For each objective it first runs `mzn-bench collect-statistics` and
`collect-objectives` on results/<objective>/, so it always works from the raw
per-run files. Then, per (objective, measure, configuration):

  - how many runs proved optimality, found a solution, or found none
  - the mean primal integral over the time limit

The primal integral (Berthold 2013) of a run is the area under its primal gap
over time, divided by the time limit, so 0 is "optimal from the start" and 1 is
"no solution all along". The gap at time t is 1 before the first solution, and
|z(t) - z*| / max(|z(t)|, |z*|) after it, where z* is the best objective any
configuration found on that instance. Both objectives are minimised.

The figure is written as PGF only, for the paper to \\input. The PGF backend
measures text with LaTeX, so pdflatex, xelatex or lualatex must be on PATH.

The figure plots, for each objective and measure, the mean over instances of the
primal integral accumulated up to time t. This script is new: the script that
drew the figure in the CP 2026 draft (primal_all.pgf) did not survive, so the
figure is a re-implementation of the same measure, not a copy of that plot.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("pgf")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parent

LABELS = {
    "chuffed-dcmp": "Decomposition",
    "chuffed-bb": "BB (bounds)",
    "chuffed-bbval": "BB (value)",
    "chuffed-native": "Native",
}
MEASURES = {"jobshop-spread": "Spread", "jobshop-gini": "Gini"}
OBJECTIVES = {"MinDis": "MinDis", "MaxEff": "MaxEff"}


def collect(results: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    stats, objs = results / "stats.csv", results / "objectives.csv"
    for cmd, out in (("collect-statistics", stats), ("collect-objectives", objs)):
        subprocess.run(["mzn-bench", cmd, str(results), str(out)], check=True)
    return pd.read_csv(stats), pd.read_csv(objs)


def instance_key(df: pd.DataFrame) -> pd.Series:
    # The first data file is the jobshop instance, the second its bound file.
    return df["problem"] + "|" + df["data_file"].str.split(":").str[0].map(lambda p: Path(p).stem)


def gap(z: np.ndarray, best: float) -> np.ndarray:
    denom = np.maximum(np.abs(z), abs(best))
    with np.errstate(divide="ignore", invalid="ignore"):
        g = np.where(denom == 0, 0.0, np.abs(z - best) / denom)
    return np.minimum(g, 1.0)


def primal_curves(stats: pd.DataFrame, objs: pd.DataFrame, limit: float, grid: np.ndarray):
    """Per run: the primal integral accumulated up to each grid time, divided by `limit`."""
    stats = stats.assign(instance=instance_key(stats))
    objs = objs.assign(instance=instance_key(objs)).dropna(subset=["objective"])
    best = objs.groupby("instance")["objective"].min()

    curves = {}
    for (config, inst), _ in stats.groupby(["configuration", "instance"]):
        sols = objs[(objs["configuration"] == config) & (objs["instance"] == inst)]
        sols = sols.sort_values("time")
        times = sols["time"].to_numpy(dtype=float)
        gaps = gap(sols["objective"].to_numpy(dtype=float), best.get(inst, np.nan))
        # Step function: gap 1 until the first solution, then each solution's gap.
        steps_t = np.concatenate([[0.0], times])
        steps_g = np.concatenate([[1.0], gaps])
        idx = np.searchsorted(steps_t, grid, side="right") - 1
        g = steps_g[idx]
        dt = np.diff(np.concatenate([[0.0], grid]))
        curves[(config, inst)] = np.cumsum(g * dt) / limit
    return curves


def summarise(objective: str, stats: pd.DataFrame, curves: dict) -> pd.DataFrame:
    stats = stats.assign(instance=instance_key(stats))
    rows = []
    for (problem, config), group in stats.groupby(["problem", "configuration"]):
        pis = [curves[(config, i)][-1] for i in group["instance"]]
        rows.append({
            "objective": objective,
            "measure": MEASURES.get(problem, problem),
            "configuration": LABELS.get(config, config),
            "instances": len(group),
            "optimal": int((group["status"] == "OPTIMAL_SOLUTION").sum()),
            "solved": int(group["status"].isin(["OPTIMAL_SOLUTION", "SATISFIED"]).sum()),
            # A run that crashed counts as "no solution" in the primal integral,
            # which looks like a weak configuration rather than a broken one.
            "errors": int((group["status"] == "ERROR").sum()),
            "primal_integral": float(np.mean(pis)),
        })
    return pd.DataFrame(rows)


def latex() -> str:
    """The LaTeX engine for the PGF backend, which measures text with it."""
    tex = next((t for t in ("pdflatex", "xelatex", "lualatex") if shutil.which(t)), None)
    if tex is None:
        raise SystemExit("writing the PGF figure needs pdflatex, xelatex or lualatex on PATH")
    return tex


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--results", type=Path, default=ROOT / "results")
    p.add_argument("--out", type=Path, default=ROOT / "results")
    p.add_argument("--timeout", type=float, default=1200,
                   help="the time limit the runs used, in seconds")
    args = p.parse_args()

    # Fail before collecting results, not after.
    plt.rcParams["pgf.texsystem"] = latex()
    grid = np.linspace(0, args.timeout, 601)[1:]
    present = [o for o in OBJECTIVES if (args.results / o).is_dir()]
    if not present:
        raise SystemExit(f"no results under {args.results} (expected MinDis/ or MaxEff/)")

    fig, axes = plt.subplots(len(present), 2, figsize=(9, 3.2 * len(present)),
                             squeeze=False, sharex=True)
    tables = []
    for row, objective in enumerate(present):
        stats, objs = collect(args.results / objective)
        curves = primal_curves(stats, objs, args.timeout, grid)
        tables.append(summarise(objective, stats, curves))
        stats = stats.assign(instance=instance_key(stats))
        for col, (problem, measure) in enumerate(MEASURES.items()):
            ax = axes[row][col]
            for config, label in LABELS.items():
                insts = stats[(stats["problem"] == problem) &
                              (stats["configuration"] == config)]["instance"]
                if insts.empty:
                    continue
                mean = np.mean([curves[(config, i)] for i in insts], axis=0)
                ax.plot(grid, mean, label=label)
            ax.set_title(f"{objective}, {measure}")
            ax.set_xlabel("Time (s)")
            ax.set_ylabel("Mean primal integral")
            ax.grid(alpha=0.3)
    axes[0][0].legend()
    fig.tight_layout()

    args.out.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out / "primal_gini_spread.pgf")
    table = pd.concat(tables, ignore_index=True)
    if table["errors"].any():
        bad = table[table["errors"] > 0]
        print("WARNING: some runs ended in ERROR. Read their *_stats.yml before using these numbers:")
        print(bad[["objective", "measure", "configuration", "errors"]].to_string(index=False))
    table.to_csv(args.out / "summary_gini_spread.csv", index=False)
    print(table.to_string(index=False, float_format="%.3f"))
    print(f"wrote primal_gini_spread.pgf and summary_gini_spread.csv to {args.out}")


if __name__ == "__main__":
    main()
