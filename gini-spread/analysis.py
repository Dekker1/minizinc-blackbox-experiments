#!/usr/bin/env python3
"""Turn raw Gini/Spread results into a summary table and the objective figure.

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

The figure, primal_all.pgf, is the one in the CP 2026 draft: for each
objective and measure, the sum over instances of the incumbent objective (the
best objective found so far) at time t. An instance without a solution yet adds
its worst objective over all configurations, plus a penalty of
UNSOLVED_PENALTY times its size, so each curve starts at the same value and
only falls. The script that drew the draft's figure did not survive. This one draws the
same measure in the same layout (2 x 2 panels, the legend above them), read
back from the draft's primal_all.pgf. It is written as PGF only, for
the paper to \\input. The PGF backend measures text with LaTeX, so pdflatex,
xelatex or lualatex must be on PATH.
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
# An instance without a solution counts as its worst objective over all
# configurations, made worse by this fraction of its absolute value.
UNSOLVED_PENALTY = 0.1
# The figure's labels and order, as in the CP 2026 draft.
FIGURE_LABELS = {
    "chuffed-dcmp": "Decomposition",
    "chuffed-bbval": "BB (Value)",
    "chuffed-bb": "BB (Bounds)",
    "chuffed-native": "Propagator",
}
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


def unsolved_values(objs: pd.DataFrame, problem: str) -> pd.Series:
    """Per instance: the value an instance without a solution counts as.

    It is the worst objective any configuration found, plus a penalty. Both
    objectives are minimised, so the worst objective is the largest.
    """
    sols = objs[objs["problem"] == problem].dropna(subset=["objective"])
    worst = sols.groupby(instance_key(sols))["objective"].max()
    return worst + UNSOLVED_PENALTY * worst.abs()


def objective_curve(objs: pd.DataFrame, problem: str, config: str, grid: np.ndarray):
    """The sum over instances of the incumbent objective at each grid time.

    An instance without a solution yet adds its value from unsolved_values.
    """
    unsolved = unsolved_values(objs, problem)
    sols = objs[(objs["problem"] == problem) & (objs["configuration"] == config)]
    sols = sols.assign(instance=instance_key(sols)).dropna(subset=["objective"])
    runs = dict(tuple(sols.groupby("instance")))
    total = np.zeros_like(grid)
    for inst, fallback in unsolved.items():
        run = runs.get(inst)
        if run is None:
            total += fallback
            continue
        run = run.sort_values("time")
        times = run["time"].to_numpy(dtype=float)
        # Both objectives are minimised, so the incumbent is the running minimum.
        best = np.minimum.accumulate(run["objective"].to_numpy(dtype=float))
        idx = np.searchsorted(times, grid, side="right") - 1
        total += np.where(idx >= 0, best[np.maximum(idx, 0)], fallback)
    return total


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


def summary_tex(table: pd.DataFrame) -> str:
    """The summary as a LaTeX table: per objective and measure, and per
    configuration, the instances proved optimal, the instances with a solution
    and the mean primal integral."""
    configs = list(FIGURE_LABELS.values())
    by_label = {LABELS[k]: v for k, v in FIGURE_LABELS.items()}
    cols = "ll" + "rrr" * len(configs)
    head = [
        r"\begin{tabular}{@{}" + cols + "@{}}",
        r"\toprule",
        " & & " + " & ".join(rf"\multicolumn{{3}}{{c}}{{{c}}}" for c in configs) + r" \\",
        "".join(rf"\cmidrule(lr){{{3 + 3 * i}-{5 + 3 * i}}}" for i in range(len(configs))),
        "Objective & Measure & " + " & ".join(["Opt. & Sol. & PI"] * len(configs)) + r" \\",
        r"\midrule",
    ]
    body = []
    for objective in OBJECTIVES:
        for measure in MEASURES.values():
            rows = table[(table["objective"] == objective) & (table["measure"] == measure)]
            if rows.empty:
                continue
            cells = []
            for config in configs:
                r = rows[rows["configuration"].map(by_label) == config]
                if r.empty:
                    cells.append("-- & -- & --")
                    continue
                r = r.iloc[0]
                cells.append(f"{r['optimal']} & {r['solved']} & {r['primal_integral']:.2f}")
            n = rows["instances"].max()
            body.append(f"{objective} ($n={n}$) & {measure} & " + " & ".join(cells) + r" \\")
    return "\n".join(head + body + [r"\bottomrule", r"\end{tabular}", ""])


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
    p.add_argument("--timeout", type=float, default=300,
                   help="the time limit the runs used, in seconds")
    args = p.parse_args()

    # Fail before collecting results, not after.
    plt.rcParams["pgf.texsystem"] = latex()
    grid = np.linspace(0, args.timeout, 601)[1:]
    present = [o for o in OBJECTIVES if (args.results / o).is_dir()]
    if not present:
        raise SystemExit(f"no results under {args.results} (expected MinDis/ or MaxEff/)")

    # The draft's figure: 14 x 9 in, 16 pt ticks and legend, 18 pt axis labels,
    # 20 pt titles.
    plt.rcParams.update({"font.size": 16, "axes.labelsize": 18, "axes.titlesize": 20,
                         "xtick.labelsize": 16, "ytick.labelsize": 16, "legend.fontsize": 16})
    fig, axes = plt.subplots(len(present), 2, figsize=(14, 4.5 * len(present)), squeeze=False)
    tables = []
    for row, objective in enumerate(present):
        stats, objs = collect(args.results / objective)
        curves = primal_curves(stats, objs, args.timeout, grid)
        tables.append(summarise(objective, stats, curves))
        for col, (problem, measure) in enumerate(MEASURES.items()):
            ax = axes[row][col]
            for config, label in FIGURE_LABELS.items():
                if (objs["configuration"] == config).any():
                    ax.plot(grid, objective_curve(objs, problem, config, grid), label=label)
            ax.set_title(f"{measure}, {objective}")
            ax.set_xlabel("Time (s)")
            ax.set_ylabel("Objective")
    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=len(labels))
    fig.tight_layout(rect=(0, 0, 1, 0.95))

    args.out.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out / "primal_all.pgf")
    table = pd.concat(tables, ignore_index=True)
    if table["errors"].any():
        bad = table[table["errors"] > 0]
        print("WARNING: some runs ended in ERROR. Read their *_stats.yml before using these numbers:")
        print(bad[["objective", "measure", "configuration", "errors"]].to_string(index=False))
    table.to_csv(args.out / "summary_gini_spread.csv", index=False)
    (args.out / "summary_gini_spread.tex").write_text(summary_tex(table))
    print(table.to_string(index=False, float_format="%.3f"))
    print(f"wrote primal_all.pgf and summary_gini_spread.csv and .tex to {args.out}")


if __name__ == "__main__":
    main()
