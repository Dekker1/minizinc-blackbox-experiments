#!/usr/bin/env python3
"""Compare HiGHS with blackboxes against plain HiGHS, in every experiment.

    uv run python highs-blackbox/analysis.py --name highs
    uv run python highs-blackbox/analysis.py --name highs --no-extract
    uv run python highs-blackbox/analysis.py --name highs --only relu queueing

First extract.py turns each experiment's raw HiGHS runs into a table in
highs-blackbox/results/<name>/, through the experiment's own loader and
validator (skipped with --no-extract). Then, for each experiment and run
set:

- the checks: no run is invalid or failed, and no two runs prove different
  optima for one instance. A failed check makes the script exit non-zero.
- the comparison, the experiments' rule of comparing a solver only with
  itself: the best plain model against the best blackbox model, both under
  `highs`, and the best blackbox model under any HiGHS configuration. The
  best variant solves the most instances, ties broken by mean PAR2
  (common/metrics.py) and then by `best`. Speed-up and node ratio are geometric means over the
  instances both variants solve, plain over blackbox, so above 1 favours the
  blackbox. `best` counts the instances where a variant ends with the best
  objective any HiGHS run found, which separates variants that solve
  nothing.
- the ablation: each blackbox model under `highs` against the same model
  with its explanations flipped (`highs-noreason` for bounds blackboxes,
  `highs-allreason` for value blackboxes).

The tables are printed as Markdown and written to
highs-blackbox/results/<name>/summary.md. With --report, the comparison
also goes to <report>/summary.tex (default highs-blackbox/report/data/), one
row per experiment and run set, for the common report.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common import metrics

HERE = Path(__file__).resolve().parent
EXTRACT = HERE / "extract.py"
RESULTS = HERE / "results"
REPORT = HERE / "report" / "data"
sys.path.insert(0, str(HERE))
from extract import EXPERIMENTS

FLIPPED = {"bounds": "highs-noreason", "value": "highs-allreason"}


def load(name: str, experiments: list[str], extract: bool) -> pd.DataFrame:
    parts = []
    for experiment in experiments:
        if extract:
            subprocess.run(
                [sys.executable, str(EXTRACT), experiment, "--name", name], check=True, cwd=ROOT
            )
        path = RESULTS / name / f"{experiment}.csv"
        if path.exists():
            part = pd.read_csv(path)
            if not part.empty:
                parts.append(part)
    if not parts:
        raise SystemExit(f"no HiGHS runs extracted under {RESULTS / name}")
    t = pd.concat(parts, ignore_index=True)
    t["run_set"] = t["run_set"].fillna("-")
    t["solved"] = metrics.solved(t["outcome"])
    t["par2"] = metrics.par2(t["time_s"], t["solved"], t["limit_s"].fillna(0))
    t["best"] = best_found(t)
    return t


def best_found(t: pd.DataFrame) -> pd.Series:
    """Whether a run ends with the best valid objective any HiGHS run found for its instance."""
    ok = t["objective"].notna() & (t["valid"] != False)  # True, False or NaN
    sign = t["method"].map({"minimize": 1, "maximize": -1}).fillna(0)
    score = (t["objective"] * sign).where(ok)
    best = score.groupby([t["experiment"], t["problem"]]).transform("min")
    return ok & (sign != 0) & (score == best)


def checks(t: pd.DataFrame) -> list[str]:
    problems = []
    for r in t[t["outcome"].isin(["invalid", "error", "missing", "memout"])].itertuples():
        what = r.invalid_reason if isinstance(r.invalid_reason, str) else r.status
        line = f"{r.experiment} {r.problem}/{r.model_key}/{r.configuration}: {r.outcome} {what}"
        # A memout is a result, not a failure (dispersion measures memory).
        if r.outcome != "memout":
            problems.append(line)
    proved = t[t["status"] == "OPTIMAL_SOLUTION"]
    for (experiment, problem), g in proved.groupby(["experiment", "problem"]):
        if g["objective"].nunique() > 1:
            problems.append(f"{experiment} {problem}: different optima {sorted(g['objective'])}")
    return problems


def stats(runs: pd.DataFrame) -> dict:
    return {
        "solved": int(runs["solved"].sum()),
        "best": int(runs["best"].sum()),
        "par2": float(runs["par2"].mean()),
    }


def pair(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    """b against a on the instances both solve: a's time and nodes over b's."""
    both = a.merge(b, on="problem", suffixes=("_a", "_b"))
    both = both[both["solved_a"] & both["solved_b"]]
    nodes = both[both["nodes_a"].notna() & both["nodes_b"].notna()]
    return {
        "both": len(both),
        "speedup": metrics.time_ratio(both["time_s_a"], both["time_s_b"]) if len(both) else None,
        "nodes": metrics.effort_ratio(nodes["nodes_a"], nodes["nodes_b"]) if len(nodes) else None,
    }


def variant(runs: pd.DataFrame, models: list[str], configs: list[str]):
    """The best variant: most solved, then lowest mean PAR2, then most best objectives.

    The last tie-break matters where no variant proves anything, so that every PAR2 is
    twice the limit."""
    pool = runs[runs["model_key"].isin(models) & runs["configuration"].isin(configs)]
    if pool.empty:
        return None, pool.iloc[:0]
    by = ["model_key", "configuration"]
    s = pool.groupby(by).agg(solved=("solved", "sum"), par2=("par2", "mean"), best=("best", "sum"))
    order = s.sort_values(["solved", "par2", "best"], ascending=[False, True, False])
    model, config = order.index[0]
    return (model, config), pool[(pool["model_key"] == model) & (pool["configuration"] == config)]


def fmt(x, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "–"
    return f"{x:.{digits}f}"


def label(v) -> str:
    return "–" if v is None else (v[0] if v[1] == "highs" else f"{v[0]} ({v[1]})")


def comparison(t: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(comparison_rows(t))


def comparison_rows(t: pd.DataFrame) -> list[dict]:
    rows = []
    for (experiment, run_set), runs in t.groupby(["experiment", "run_set"], sort=False):
        plain = sorted(runs.loc[runs["kind"] == "plain", "model_key"].unique())
        bb = sorted(runs.loc[runs["kind"].isin(["bounds", "value"]), "model_key"].unique())
        configs = sorted(runs["configuration"].unique())
        p, p_runs = variant(runs, plain, ["highs"])
        b, b_runs = variant(runs, bb, ["highs"])
        a, a_runs = variant(runs, bb, configs)
        row = {
            "experiment": experiment,
            "run set": run_set,
            "instances": runs["problem"].nunique(),
            "limit (s)": fmt(runs["limit_s"].max(), 0),
            "best plain": label(p),
        }
        for prefix, v, vr in (("plain", p, p_runs), ("bb", b, b_runs)):
            s = stats(vr) if v is not None else {}
            row[f"{prefix} solved"] = s.get("solved", "–")
            row[f"{prefix} best"] = s.get("best", "–")
            row[f"{prefix} PAR2"] = fmt(s.get("par2"), 1)
        row["best blackbox"] = label(b)
        c = pair(p_runs, b_runs) if p is not None and b is not None else {}
        row["both"] = c.get("both", "–")
        row["speed-up"] = fmt(c.get("speedup"))
        row["node ratio"] = fmt(c.get("nodes"))
        sa = stats(a_runs) if a is not None else {}
        row["best blackbox, any config"] = label(a)
        row["its solved"] = sa.get("solved", "–")
        rows.append(row)
    return rows


# Experiment names as the common report writes them.
TITLES = {
    "windfarm": "Wind farm",
    "transitions": "Transitions",
    "relu": "ReLU",
    "energy": "Energy",
    "packing": "Packing",
    "dispersion": "p-dispersion",
    "queueing": "Queueing",
    "lp-relaxation": "LP relaxation",
    "planning-scheduling": "Planning",
}


def tex(text) -> str:
    return str(text).replace("_", r"\_").replace("–", "--")


def tex_variant(v: str) -> str:
    """A label() as LaTeX: the model in typewriter, a configuration other than highs after it."""
    if v == "–":
        return "--"
    model, _, config = v.partition(" (")
    out = rf"\texttt{{{tex(model)}}}"
    return out + (rf" (\texttt{{{tex(config.rstrip(')'))}}})" if config else "")


def summary_tex(t: pd.DataFrame) -> str:
    """The comparison as a LaTeX table: best plain against best blackbox, both under `highs`."""
    lines = [
        r"\begin{tabular}{lrr lrr lrr rrr}",
        r"\toprule",
        (
            r" & & & \multicolumn{3}{c}{Best plain} & \multicolumn{3}{c}{Best blackbox}"
            r" & \multicolumn{3}{c}{Both solved} \\"
        ),
        r"\cmidrule(lr){4-6}\cmidrule(lr){7-9}\cmidrule(lr){10-12}",
        (
            r"Experiment & $n$ & Limit & Variant & Sol. & Best & Variant & Sol. & Best"
            r" & $n$ & Speed-up & Nodes \\"
        ),
        r"\midrule",
    ]
    for r in comparison_rows(t):
        name = TITLES.get(r["experiment"], r["experiment"])
        run_set = r["run set"].removeprefix("highs").strip("-")
        if t.loc[t["experiment"] == r["experiment"], "run_set"].nunique() > 1 and run_set:
            name += f" ({tex(run_set)})"
        lines.append(
            f"{name} & {r['instances']} & {tex(r['limit (s)'])}\\,s & "
            f"{tex_variant(r['best plain'])} & {tex(r['plain solved'])} & {tex(r['plain best'])} & "
            f"{tex_variant(r['best blackbox'])} & {tex(r['bb solved'])} & {tex(r['bb best'])} & "
            f"{tex(r['both'])} & {tex(r['speed-up'])} & {tex(r['node ratio'])} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def ablation(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    keys = ["experiment", "run_set", "model_key"]
    for (experiment, run_set, model), runs in t[t["kind"].isin(FLIPPED)].groupby(keys, sort=False):
        kind = runs["kind"].iloc[0]
        default = runs[runs["configuration"] == "highs"]
        flipped = runs[runs["configuration"] == FLIPPED[kind]]
        if default.empty or flipped.empty:
            continue
        d, f = stats(default), stats(flipped)
        c = pair(flipped, default)
        rows.append(
            {
                "experiment": experiment,
                "run set": run_set,
                "model": model,
                "kind": kind,
                "explained": "yes" if kind == "bounds" else "no",
                "solved": d["solved"],
                "best": d["best"],
                "PAR2": fmt(d["par2"], 1),
                "flipped solved": f["solved"],
                "flipped best": f["best"],
                "flipped PAR2": fmt(f["par2"], 1),
                "both": c["both"],
                "time ratio": fmt(c["speedup"]),
                "node ratio": fmt(c["nodes"]),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--name", default="highs", help="the run name under each results/")
    p.add_argument("--only", nargs="+", choices=EXPERIMENTS, help="these experiments only")
    p.add_argument("--no-extract", action="store_true", help="reuse the extracted tables")
    p.add_argument(
        "--report", type=Path, nargs="?", const=REPORT, help=f"write summary.tex (default {REPORT})"
    )
    args = p.parse_args()

    t = load(args.name, args.only or EXPERIMENTS, not args.no_extract)
    problems = checks(t)
    parts = [
        "## Best plain against best blackbox, HiGHS\n",
        "Speed-up and node ratio: plain over blackbox, on the instances both solve.\n",
        comparison(t).to_markdown(index=False),
        "\n## Explanation ablation\n",
        (
            "`explained` says whether the default `highs` explains the model's bounds. "
            "Time and node ratio: flipped over default, on the instances both solve, so "
            "above 1 favours the default.\n"
        ),
        ablation(t).to_markdown(index=False),
        "\n## Checks\n",
        "\n".join(f"- {line}" for line in problems)
        or "No invalid or failed runs, and no conflicting optima.",
    ]
    text = "\n".join(parts) + "\n"
    out = RESULTS / args.name / "summary.md"
    out.write_text(text)
    print(text)
    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
        (args.report / "summary.tex").write_text(summary_tex(t))
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
