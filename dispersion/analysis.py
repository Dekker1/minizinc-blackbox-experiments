#!/usr/bin/env python3
"""Analyse the p-dispersion runs: memory first, then solution quality.

    uv run python dispersion/analysis.py --name prelim
    uv run python dispersion/analysis.py --name prelim --report dispersion/report/data

Reads only raw results: the run sets under results/<name>/pub/ (through the
collector, with validate.py on every solution) and the study's runs that
study.py imported. A cell run in both comes from the new run.

The measures, per run:

- the solver's peak resident memory (the wrapper's exact peak for new runs,
  the study's polled peak for imported ones), with a memout counted as at
  least the cap, so medians and ratios that include one are lower bounds. A run whose
  solver never started has no solver peak: MiniZinc was still compiling at
  the limit (a compile limit) or, in the study, ran out of memory doing so;
- the final objective, its gap to the best objective any run found for the
  instance, (best - objective) / best, with 1 for no solution;
- the primal integral: that gap integrated over the time limit and divided
  by it, with gap 1 before the first solution (0: the best value at once).

The tables:

- `summary`: per configuration and formulation, the runs with a solution,
  the memouts, the compile limits, the median and largest solver peak over
  the runs whose solver started, and the median gap and primal integral;
- `pairs`: the tuple set against the pairwise blackbox in each
  configuration (and Gecode's native propagator against both): memouts on
  each side, the geometric mean of the memory ratio over the instances where
  both solvers started, and the final objectives compared;
- `precision`: the instances run at k = 0, 1 and 2 decimals, where only the
  tuple set's distance domains change;
- `parser`: Gecode 6.6.1 against 6.6.2 on the formulations whose FlatZinc
  repeats an array parameter.

The checks, which fail the analysis: every new solution validates, the
objectives of a run never decrease, a proved optimum equals the smallest
distance of its solution, and no two runs prove different optima.
"""

from __future__ import annotations

import argparse
import itertools
import math
import sys
from pathlib import Path

import pandas as pd

from common import collect, metrics
from dispersion import bench, study, validate

CONFIG_ORDER = ["gecode", "gecode-6.6.1", "chuffed", "chuffed-free", "huub-free", "cpsat"]
MODEL_ORDER = ["tuple", "native", "bb", "bbpair"]
# (configuration, A, B): A against B, memory ratio A / B.
PAIRS = [
    ("gecode", "tuple", "bbpair"),
    ("gecode", "native", "bbpair"),
    ("gecode", "tuple", "native"),
    ("gecode", "bb", "bbpair"),
    ("chuffed", "tuple", "bbpair"),
    ("chuffed-free", "tuple", "bbpair"),
    ("huub-free", "tuple", "bbpair"),
    ("cpsat", "tuple", "bbpair"),
]
CONFIG_TEX = {
    "gecode": r"\Gecode",
    "gecode-6.6.1": r"\Gecode{} 6.6.1",
    "chuffed": r"\Chuffed",
    "chuffed-free": r"\Chuffed{} (free)",
    "huub-free": r"\Huub{} (free)",
    "cpsat": r"\CPSAT",
}


def precision(problem: str) -> int:
    return int(problem.rsplit("-k", 1)[1])


def instance_class(problem: str) -> str:
    return problem.rsplit("-i", 1)[0]


def sites(problem: str) -> int:
    return int(problem.split("-n", 1)[1].split("-", 1)[0])


def solution_columns(table: pd.DataFrame) -> pd.DataFrame:
    """Replaces the collector's `trace` with what the analysis needs of it.

    `objective_trace` lists each solution's (time, objective), and
    `last_sites` holds the sites of the last solution (None without one).
    The collector's `solutions` stays the number of solutions.
    """
    t = table.drop(columns=["trace"])
    t["objective_trace"] = [
        [(time, validate.objective_of(s)) for time, s in tr] for tr in table["trace"]
    ]
    t["last_sites"] = [tr[-1][1].get("site") if tr else None for tr in table["trace"]]
    return t


def collect_runs(name: str, run_set: str = bench.RUN_SET) -> pd.DataFrame:
    """The new runs of results/<name>/<run_set>/, one row per run."""
    t = collect.collect_tree(
        bench.RESULTS / name / run_set,
        pattern="*/run.json",
        validator=validate.validate,
        keep_solutions=True,
    )
    if t.empty:
        return t
    t = solution_columns(t)
    t["model_key"] = t["model"].map(bench.model_key)
    t["solver_started"] = t["peak_rss_mb"].notna() | t["memout"]
    t["source"] = name
    return t


def load(names: list[str], imported: bool = True, run_set: str = bench.RUN_SET) -> pd.DataFrame:
    """New runs and imported runs; a cell in both comes from the new runs."""
    new = pd.concat([collect_runs(n, run_set) for n in names], ignore_index=True) if names else None
    if new is None or new.empty:
        new = pd.DataFrame()
    old = study.load() if imported else pd.DataFrame()
    table = collect.merge_imported(new, old, ["problem", "model_key", "configuration"])
    if table.empty:
        return table
    table["k"] = table["problem"].map(precision)
    table["class"] = table["problem"].map(instance_class)
    table["n"] = table["problem"].map(sites)
    return table


def checks(table: pd.DataFrame) -> list[str]:
    """Whole-run checks; see the module docstring."""
    problems = []
    for r in table.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        if r.outcome in ("invalid", "error", "missing"):
            problems.append(f"{run}: {r.outcome} {r.invalid_reason or ''}".rstrip())
        objectives = [o for _, o in r.objective_trace]
        if any(b < a for a, b in itertools.pairwise(objectives)):
            problems.append(f"{run}: the objective decreases")
        last = getattr(r, "last_sites", None)
        if r.status == "OPTIMAL_SOLUTION" and isinstance(last, list):
            dzn = validate.instance_file(r.data_file)
            distance, _ = validate.load_instance(dzn)
            actual = validate.smallest_distance(distance, last)
            if actual != r.objective:
                problems.append(f"{run}: proved {r.objective}, the solution has {actual}")
    proved = table[table["status"] == "OPTIMAL_SOLUTION"]
    for problem, group in proved.groupby("problem"):
        if group["objective"].nunique() > 1:
            problems.append(f"{problem}: different proved optima {sorted(group['objective'])}")
    return problems


def primal_integral(solutions: list[tuple[float, int]], best: float, limit_s: float) -> float:
    if not best or math.isnan(best):
        return math.nan
    area, t_prev, gap = 0.0, 0.0, 1.0
    for t, o in solutions:
        t = min(t, limit_s)
        area += gap * (t - t_prev)
        t_prev, gap = t, (best - o) / best
    area += gap * (limit_s - t_prev)
    return area / limit_s


def measures(table: pd.DataFrame) -> pd.DataFrame:
    """Adds solver_mb, compile_limit, best, gap and pi (primal integral) to every run."""
    t = table.copy()
    started = t["solver_started"].astype(bool)
    peak = t["peak_rss_mb"].astype(float)
    t["solver_mb"] = peak.where(~t["memout"], peak.clip(lower=bench.MEM_CAP_MB)).where(started)
    t["compile_limit"] = ~started & ~t["memout"]
    ok = t["outcome"].isin(["solved", "limit"]) & t["objective"].notna()
    t["best"] = t["problem"].map(t[ok].groupby("problem")["objective"].max())
    obj = t["objective"].where(ok)
    t["gap"] = ((t["best"] - obj) / t["best"]).fillna(1.0)
    t["pi"] = [
        primal_integral(r.objective_trace if good else [], r.best, r.limit_s)
        for r, good in zip(t.itertuples(), ok, strict=True)
    ]
    t["has_solution"] = ok
    return t


def summary(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for c in CONFIG_ORDER:
        for m in MODEL_ORDER:
            g = t[(t["configuration"] == c) & (t["model_key"] == m)]
            if g.empty:
                continue
            rows.append(
                {
                    "configuration": c,
                    "model": m,
                    "runs": len(g),
                    "with_solution": int(g["has_solution"].sum()),
                    "optimal": int((g["outcome"] == "solved").sum()),
                    "memout": int(g["memout"].sum()),
                    "compile_limit": int(g["compile_limit"].sum()),
                    "peak_mb": g["solver_mb"].median(),
                    "max_peak_mb": g["solver_mb"].max(),
                    "compiler_mb": g["compiler_rss_mb"].median()
                    if "compiler_rss_mb" in g
                    else math.nan,
                    "gap": g["gap"].median(),
                    "pi": g["pi"].median(),
                }
            )
    return pd.DataFrame(rows)


def compare(t: pd.DataFrame, c: str, a: str, b: str, subset=None) -> dict:
    """Formulation a against b in configuration c, over the instances both ran."""
    g = t[t["configuration"] == c]
    if subset is not None:
        g = g[subset(g)]
    x = g[g["model_key"] == a].set_index("problem")
    y = g[g["model_key"] == b].set_index("problem")
    both = x.index.intersection(y.index)
    x, y = x.loc[both], y.loc[both]
    ran = both[x["solver_mb"].notna().to_numpy() & y["solver_mb"].notna().to_numpy()]
    xo, yo = x["objective"].where(x["has_solution"]), y["objective"].where(y["has_solution"])
    better = int(((xo > yo) | (xo.notna() & yo.isna())).sum())
    worse = int(((xo < yo) | (xo.isna() & yo.notna())).sum())
    return {
        "configuration": c,
        "a": a,
        "b": b,
        "instances": len(both),
        "memout_a": int(x["memout"].sum()),
        "memout_b": int(y["memout"].sum()),
        "both_started": len(ran),
        "memory_ratio": metrics.geomean(x.loc[ran, "solver_mb"] / y.loc[ran, "solver_mb"]),
        "solution_a": int(x["has_solution"].sum()),
        "solution_b": int(y["has_solution"].sum()),
        "a_better": better,
        "equal": len(both) - better - worse,
        "b_better": worse,
        # A primal-integral floor (0: the best value at once), not a time floor.
        "pi_ratio": metrics.geomean(x["pi"].clip(lower=1e-3) / y["pi"].clip(lower=1e-3)),
    }


def pairs(t: pd.DataFrame) -> pd.DataFrame:
    rows = [compare(t, c, a, b) for c, a, b in PAIRS]
    return pd.DataFrame([r for r in rows if r["instances"]])


def precision_table(t: pd.DataFrame) -> pd.DataFrame:
    """Per configuration, formulation and k, on the classes run at every k."""
    swept = t[t["class"].isin(t[t["k"] > 0]["class"].unique())]
    rows = []
    for c in CONFIG_ORDER:
        for m in ("tuple", "bbpair"):
            for k in (0, 1, 2):
                g = swept[
                    (swept["configuration"] == c) & (swept["model_key"] == m) & (swept["k"] == k)
                ]
                if g.empty:
                    continue
                rows.append(
                    {
                        "configuration": c,
                        "model": m,
                        "k": k,
                        "runs": len(g),
                        "memout": int(g["memout"].sum()),
                        "with_solution": int(g["has_solution"].sum()),
                        "peak_mb": g["solver_mb"].median(),
                    }
                )
    return pd.DataFrame(rows)


def parser_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for m in ("tuple", "bbpair"):
        for c in ("gecode-6.6.1", "gecode"):
            g = t[(t["configuration"] == c) & (t["model_key"] == m)]
            if g.empty:
                continue
            rows.append(
                {
                    "model": m,
                    "configuration": c,
                    "runs": len(g),
                    "memout": int(g["memout"].sum()),
                    "with_solution": int(g["has_solution"].sum()),
                    "peak_mb": g["solver_mb"].median(),
                }
            )
    return pd.DataFrame(rows)


# --- LaTeX ------------------------------------------------------------------


def _mb(x: float) -> str:
    if math.isnan(x):
        return "--"
    return f"{x:,.0f}".replace(",", "{,}")


def _num(x: float, fmt: str = "{:.2f}") -> str:
    return "--" if math.isnan(x) else fmt.format(x)


def _ratio(x: float) -> str:
    """One decimal from 1 up, two significant digits below."""
    if math.isnan(x):
        return "--"
    return f"{x:.1f}" if x >= 1 else f"{x:.2g}"


def summary_tex(s: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}llrrrrrrr@{}}",
        r"\toprule",
        r"Solver & Model & Solution & Memout & Compiling & Peak (MB) & Max (MB) & Gap & PI \\",
        r"\midrule",
    ]
    last = None
    for r in s.itertuples():
        solver = CONFIG_TEX[r.configuration] if r.configuration != last else ""
        if last is not None and r.configuration != last:
            lines.append(r"\addlinespace")
        last = r.configuration
        lines.append(
            f"{solver} & \\texttt{{{r.model}}} & {r.with_solution}/{r.runs} & {r.memout} & "
            f"{r.compile_limit} & "
            f"{_mb(r.peak_mb)} & {_mb(r.max_peak_mb)} & {_num(r.gap)} & {_num(r.pi)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def pairs_tex(p: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}lllrrrrr@{}}",
        r"\toprule",
        r"Solver & A & B & Memout A/B & Memory A/B & Solution A/B & A/=/B better & PI A/B \\",
        r"\midrule",
    ]
    for r in p.itertuples():
        lines.append(
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.a}}} & \\texttt{{{r.b}}} & "
            f"{r.memout_a}/{r.memout_b} & {_ratio(r.memory_ratio)} & "
            f"{r.solution_a}/{r.solution_b} & {r.a_better}/{r.equal}/{r.b_better} & "
            f"{_num(r.pi_ratio)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def precision_tex(p: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}llrrrrrrrrr@{}}",
        r"\toprule",
        (
            r" & & \multicolumn{3}{c}{Memout} & \multicolumn{3}{c}{Solution}"
            r" & \multicolumn{3}{c}{Median peak (MB)} \\"
        ),
        r"\cmidrule(lr){3-5}\cmidrule(lr){6-8}\cmidrule(l){9-11}",
        r"Solver & Model & $k=0$ & 1 & 2 & $k=0$ & 1 & 2 & $k=0$ & 1 & 2 \\",
        r"\midrule",
    ]
    for (c, m), g in p.groupby(["configuration", "model"], sort=False):
        g = g.set_index("k")

        def cell(col, f=str, g=g):
            return [f(g.loc[k, col]) if k in g.index else "--" for k in (0, 1, 2)]

        row = [CONFIG_TEX[c], f"\\texttt{{{m}}}"]
        row += cell("memout") + cell("with_solution") + cell("peak_mb", _mb)
        lines.append(" & ".join(row) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def parser_tex(p: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}llrrr@{}}",
        r"\toprule",
        r"Model & \Gecode & Memout & Solution & Median peak (MB) \\",
        r"\midrule",
    ]
    for r in p.itertuples():
        version = "6.6.1" if r.configuration == "gecode-6.6.1" else "6.6.2"
        lines.append(
            f"\\texttt{{{r.model}}} & {version} & {r.memout} & {r.with_solution}/{r.runs} & "
            f"{_mb(r.peak_mb)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def write_report(t: pd.DataFrame, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    s, p, k, g = summary(t), pairs(t), precision_table(t), parser_table(t)
    (out / "summary.tex").write_text(summary_tex(s))
    (out / "pairs.tex").write_text(pairs_tex(p))
    (out / "precision.tex").write_text(precision_tex(k))
    (out / "parser.tex").write_text(parser_tex(g))
    cols = [
        "problem",
        "configuration",
        "model_key",
        "outcome",
        "memout",
        "compile_limit",
        "objective",
        "best",
        "gap",
        "pi",
        "solver_mb",
        "time_s",
        "source",
    ]
    t[cols].sort_values(["problem", "configuration", "model_key"]).to_csv(
        out / "runs.csv", index=False
    )
    for name, frame in (("summary", s), ("pairs", p), ("precision", k), ("parser", g)):
        frame.to_csv(out / f"{name}.csv", index=False)


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--name", action="append", default=[], help="a run under results/")
    p.add_argument("--report", type=Path, help="write the LaTeX tables and CSVs here")
    p.add_argument("--no-import", action="store_true", help="leave out the study's imported runs")
    args = p.parse_args()

    table = load(args.name, imported=not args.no_import)
    if table.empty:
        raise SystemExit("no runs: run study.py and/or bench.py first")
    problems = checks(table)
    for line in problems:
        print(f"FAIL {line}", file=sys.stderr)
    t = measures(table)
    pd.set_option("display.width", 200)
    sources = t.groupby("source").size().to_dict()
    print(f"{len(t)} runs ({sources}), {t['problem'].nunique()} instances")
    print("\n== summary (solver peak MB over runs whose solver started, memouts at the cap)")
    print(summary(t).to_string(index=False, float_format=lambda x: f"{x:.2f}"))
    print("\n== pairs (memory ratio A/B: geometric mean over instances both solvers started)")
    print(pairs(t).to_string(index=False, float_format=lambda x: f"{x:.2f}"))
    print("\n== distance precision")
    print(precision_table(t).to_string(index=False, float_format=lambda x: f"{x:.0f}"))
    print("\n== Gecode's FlatZinc parser")
    print(parser_table(t).to_string(index=False, float_format=lambda x: f"{x:.0f}"))
    if args.report:
        write_report(t, args.report)
        print(f"\nwrote {args.report}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
