#!/usr/bin/env python3
"""Analyse the queueing-control runs: proofs, time, nodes and failures.

    uv run python queueing/analysis.py --name final --report queueing/report/final
    uv run python queueing/analysis.py --name prelim --run-set prelim
    uv run python queueing/analysis.py --name prelim --run-set prelim --report queueing/report/data

Reads only raw results: the run sets under results/<name>/<run set>/, through
the collector, which runs validate.py on every solution. Only the
configurations of bench.SETTINGS are read; older runs may also hold
`gecode-free`, which repeats `gecode` and is left out.

Per run:

- proved: the run proved optimality within the limit, compilation included
  (solved as common.metrics defines it, with status OPTIMAL_SOLUTION). Every
  instance is feasible by construction, so a claim of unsatisfiability is
  wrong: the collector counts it as solved, but here it counts as not proved
  and is a failure of the analysis, except for the PSums float model, where
  it is the documented known problem (README, "Correctness") and is listed;
- time: mzn-bench's wall time, compilation included, for a proved run, and
  the limit otherwise (MiniZinc does not stop compiling at the limit, so a
  table that compiles past it still counts as the limit);
- par2: the same with twice the limit for a run that does not prove;
- nodes and failures as the solver reports them. Huub reports failures but
  no nodes. CP-SAT's failures are its conflicts and its nodes are its
  branches; runs on a stack predating the nodes patch to software/or-tools
  have no CP-SAT nodes.

Coverage counts every instance of the run set, for the formulations the run
set schedules (bench.formulations). A formulation that bench.py does not run
on an instance (the table past TABLE_MAX_POLICIES, PSums past
PSUMS_MAX_S) counts as not proved there, since that is the reason it is not
run.

The tables:

- `summary`: per solver, the best plain configuration against the best
  blackbox configuration. A configuration is a formulation with fixed or
  free search; the best is common.metrics.best_variant: the most proved,
  then the lowest mean PAR2. Proved counts and total time over all
  instances, and on the instances both prove, the geometric means of the
  time, node and failure ratios (plain over blackbox), floored as
  common.metrics floors them;
- `configs`: every configuration: proved, solutions, total time, median
  time, nodes and failures on proved runs;
- `pairs`: like for like, same solver and search, each plain formulation
  against the exact blackbox;
- `blueprint`: the exact blueprint against the dense one, same solver and
  search: proved, total time, and failures and nodes on the instances both
  prove;
- `runtime.pgf`: per solver, best plain against best blackbox time per
  instance.

The checks, which fail the analysis: every solution validates, no run
errors, the objectives of a run never increase, no two runs prove different
optima for an instance and no solution beats a proved optimum.
"""

from __future__ import annotations

import argparse
import itertools
import math
import sys
from pathlib import Path

import pandas as pd

from common import collect, metrics
from queueing import bench, validate
from queueing.instances import generate

SOLVERS = ["gecode", "chuffed", "huub", "cpsat"]
SOLVER_TEX = {
    "gecode": r"\Gecode",
    "chuffed": r"\Chuffed",
    "huub": r"\Huub",
    "cpsat": r"\CPSAT",
}
MODEL_ORDER = list(bench.MODELS)
KNOWN_WRONG = {"psums"}  # unsatisfiability claims that are a documented problem


def solver_of(setting: str) -> str:
    return setting.removesuffix("-free")


def capacity(problem: str) -> int:
    return int(problem.split("-s", 1)[1].split("-", 1)[0])


def collect_runs(root: Path) -> pd.DataFrame:
    """Every configuration's run set under `root`, one row per run.

    The collector validates every solution and keeps each run's trace, from
    which `objectives` lists the objective of every solution in order.
    """
    t = collect.collect_tree(
        root, pattern="*/run.json", validator=validate.validate, keep_solutions=True
    )
    if t.empty:
        return t
    t["model_key"] = t["model"].map(bench.model_key)
    t["objectives"] = [[validate.objective_of(sol) for _, sol in trace] for trace in t["trace"]]
    return t


def load(name: str, run_set: str) -> pd.DataFrame:
    t = collect_runs(bench.RESULTS / name / run_set)
    if t.empty:
        return t
    t = t[t["configuration"].isin(bench.SETTINGS)].reset_index(drop=True)
    if t.empty:
        return t
    t["setting"] = t["configuration"]
    t["solver_name"] = t["setting"].map(solver_of)
    t["free"] = t["setting"].str.endswith("-free")
    t["S"] = t["problem"].map(capacity)
    # Huub reports failures but no nodes.
    t.loc[t["solver_name"] == "huub", "nodes"] = float("nan")
    return t


def checks(t: pd.DataFrame) -> tuple[list[str], list[str]]:
    """(problems, known): problems fail the analysis, known ones are listed."""
    problems, known = [], []
    for r in t.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.setting}"
        if r.outcome in ("invalid", "error", "missing"):
            problems.append(f"{run}: {r.outcome} {r.invalid_reason or r.error or ''}".rstrip())
        if any(b > a for a, b in itertools.pairwise(r.objectives)):
            problems.append(f"{run}: the objective increases")
        if r.status == "UNSATISFIABLE":
            line = f"{run}: claims unsatisfiable, but every instance is feasible"
            (known if r.model_key in KNOWN_WRONG else problems).append(line)
    proved = t[t["status"] == "OPTIMAL_SOLUTION"]
    for problem, group in proved.groupby("problem"):
        optima = sorted(group["objective"].unique())
        if len(optima) > 1:
            problems.append(f"{problem}: different proved optima {optima}")
            continue
        found = t[(t["problem"] == problem) & t["objective"].notna()]["objective"]
        if found.min() < optima[0]:
            problems.append(f"{problem}: a solution beats the proved optimum {optima[0]}")
    return problems, known


def measures(t: pd.DataFrame, limit_s: float) -> pd.DataFrame:
    t = t.copy()
    t["proved"] = metrics.solved(t["outcome"]) & (t["status"] == "OPTIMAL_SOLUTION")
    t["time"] = t["time_s"].astype(float).where(t["proved"], limit_s).clip(upper=limit_s)
    t["par2"] = metrics.par2(t["time_s"], t["proved"], limit_s)
    t["has_solution"] = t["objective"].notna() & (t["status"] != "UNSATISFIABLE")
    best = t[t["has_solution"]].groupby("problem")["objective"].min()
    t["best_known"] = t["problem"].map(best)
    t["reached_best"] = t["has_solution"] & (t["objective"] == t["best_known"])
    t["config"] = t["model_key"] + t["free"].map({True: " free", False: ""})
    return t


def full_grid(
    t: pd.DataFrame,
    problems: list[str],
    limit_s: float,
    formulations: dict[str, list[str]] = bench.FORMULATIONS,
) -> pd.DataFrame:
    """Every (problem, setting, model) of `formulations`, filled with not-proved rows."""
    rows = []
    have = set(zip(t["problem"], t["setting"], t["model_key"], strict=True))
    for setting, models in formulations.items():
        if setting not in set(t["setting"]):
            continue
        for p in problems:
            for m in models:
                if (p, setting, m) not in have:
                    rows.append(
                        {
                            "problem": p,
                            "setting": setting,
                            "model_key": m,
                            "solver_name": solver_of(setting),
                            "free": setting.endswith("-free"),
                            "S": capacity(p),
                            "outcome": "not run",
                            "status": "NOT_RUN",
                            "proved": False,
                            "time": limit_s,
                            "par2": 2 * limit_s,
                            "has_solution": False,
                            "reached_best": False,
                            "nodes": math.nan,
                            "failures": math.nan,
                            "objective": math.nan,
                            "time_s": math.nan,
                            "config": m + (" free" if setting.endswith("-free") else ""),
                        }
                    )
    if not rows:
        return t
    return pd.concat([t, pd.DataFrame(rows)], ignore_index=True)


def configs(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for solver in SOLVERS:
        for free in (False, True):
            for m in MODEL_ORDER:
                g = t[(t["solver_name"] == solver) & (t["free"] == free) & (t["model_key"] == m)]
                if g.empty:
                    continue
                pr = g[g["proved"]]
                rows.append(
                    {
                        "solver": solver,
                        "search": "free" if free else "fixed",
                        "model": m,
                        "instances": len(g),
                        "run": int((g["outcome"] != "not run").sum()),
                        "proved": int(g["proved"].sum()),
                        "with_solution": int(g["has_solution"].sum()),
                        "reached_best": int(g["reached_best"].sum()),
                        "total_time": g["time"].sum(),
                        "median_time": pr["time"].median(),
                        "median_nodes": pr["nodes"].median(),
                        "median_failures": pr["failures"].median(),
                    }
                )
    return pd.DataFrame(rows)


def best_config(t: pd.DataFrame, solver: str, models: list[str]) -> str | None:
    """The configuration (formulation and search) that proves most, then has the lowest PAR2."""
    g = t[(t["solver_name"] == solver) & t["model_key"].isin(models)]
    return metrics.best_variant(g.assign(solved=g["proved"]), ["config"])


def effort_ratio(a: pd.Series, b: pd.Series) -> float:
    """metrics.effort_ratio over the pairs where both counts are known.

    Huub reports no nodes, and CP-SAT runs on a stack before the nodes patch
    have none, so a ratio over them is NaN rather than an error.
    """
    a, b = a.astype(float), b.astype(float)
    known = a.notna() & b.notna()
    return metrics.effort_ratio(a[known], b[known]) if known.any() else math.nan


def compare(t: pd.DataFrame, solver: str, a: str, b: str) -> dict:
    """Configuration a against configuration b of one solver, instance by instance."""
    g = t[t["solver_name"] == solver]
    x = g[g["config"] == a].set_index("problem")
    y = g[g["config"] == b].set_index("problem")
    both = x.index.intersection(y.index)
    x, y = x.loc[both], y.loc[both]
    bp = both[x["proved"].to_numpy() & y["proved"].to_numpy()]
    return {
        "solver": solver,
        "a": a,
        "b": b,
        "instances": len(both),
        "proved_a": int(x["proved"].sum()),
        "proved_b": int(y["proved"].sum()),
        "time_a": x["time"].sum(),
        "time_b": y["time"].sum(),
        "both_proved": len(bp),
        "time_ratio": metrics.time_ratio(x.loc[bp, "time"], y.loc[bp, "time"]),
        "node_ratio": effort_ratio(x.loc[bp, "nodes"], y.loc[bp, "nodes"]),
        "failure_ratio": effort_ratio(x.loc[bp, "failures"], y.loc[bp, "failures"]),
        "nodes_a": x.loc[bp, "nodes"].sum(min_count=1),
        "nodes_b": y.loc[bp, "nodes"].sum(min_count=1),
        "failures_a": x.loc[bp, "failures"].sum(min_count=1),
        "failures_b": y.loc[bp, "failures"].sum(min_count=1),
    }


def summary(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for solver in SOLVERS:
        plain = best_config(t, solver, bench.PLAIN)
        bb = best_config(t, solver, bench.BLACKBOX)
        if plain and bb:
            rows.append(compare(t, solver, plain, bb))
    return pd.DataFrame(rows)


def pairs(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for solver in SOLVERS:
        for suffix in ("", " free"):
            for m in bench.PLAIN:
                r = compare(t, solver, m + suffix, "bb" + suffix)
                if r["instances"]:
                    rows.append(r)
    return pd.DataFrame(rows)


def blueprint(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for solver in SOLVERS:
        for suffix in ("", " free"):
            r = compare(t, solver, "bb" + suffix, "bb-dense" + suffix)
            if r["instances"]:
                rows.append(r)
    return pd.DataFrame(rows)


def instances_table(t: pd.DataFrame, s: pd.DataFrame) -> pd.DataFrame:
    """Per instance and solver: the best plain and best blackbox runs."""
    rows = []
    policies = generate.paper_policies()
    for r in s.itertuples():
        g = t[t["solver_name"] == r.solver]
        for problem in sorted(g["problem"].unique()):
            out = {"solver": r.solver, "problem": problem, "policies": policies.get(problem)}
            for side, config in (("plain", r.a), ("bb", r.b)):
                x = g[(g["problem"] == problem) & (g["config"] == config)]
                if x.empty:
                    continue
                x = x.iloc[0]
                out |= {
                    f"{side}_config": config,
                    f"{side}_proved": bool(x["proved"]),
                    f"{side}_objective": x["objective"],
                    f"{side}_time": x["time"],
                    f"{side}_nodes": x["nodes"],
                    f"{side}_failures": x["failures"],
                }
            rows.append(out)
    return pd.DataFrame(rows)


# --- LaTeX ------------------------------------------------------------------


def _num(x, fmt: str = "{:.1f}") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return fmt.format(x)


def _ratio(x: float) -> str:
    if math.isnan(x):
        return "--"
    if x >= 100:
        return f"{x:,.0f}".replace(",", "{,}")
    return f"{x:.1f}" if x >= 1 else f"{x:.2g}"


def _cfg(c: str) -> str:
    m, _, free = c.partition(" ")
    return f"\\texttt{{{m}}}" + (" (free)" if free else "")


def summary_tex(s: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}lllrrrrrr@{}}",
        r"\toprule",
        (
            r" & & & \multicolumn{2}{c}{Proved} & \multicolumn{2}{c}{Total time (s)} & "
            r"\multicolumn{2}{c}{Plain/blackbox} \\"
        ),
        r"\cmidrule(lr){4-5}\cmidrule(lr){6-7}\cmidrule(l){8-9}",
        r"Solver & Plain & Blackbox & Plain & Bb & Plain & Bb & Time & Effort \\",
        r"\midrule",
    ]
    for r in s.itertuples():
        effort = r.failure_ratio if r.solver in ("huub", "cpsat") else r.node_ratio
        lines.append(
            f"{SOLVER_TEX[r.solver]} & {_cfg(r.a)} & {_cfg(r.b)} & "
            f"{r.proved_a}/{r.instances} & {r.proved_b}/{r.instances} & "
            f"{_num(r.time_a, '{:,.0f}').replace(',', '{,}')} & "
            f"{_num(r.time_b, '{:,.0f}').replace(',', '{,}')} & "
            f"{_ratio(r.time_ratio)} & {_ratio(effort)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def configs_tex(c: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}lllrrrrrr@{}}",
        r"\toprule",
        (
            r"Solver & Search & Model & Run & Proved & Best & Total (s) & Median nodes & "
            r"Median failures \\"
        ),
        r"\midrule",
    ]
    last = None
    for r in c.itertuples():
        solver = SOLVER_TEX[r.solver] if r.solver != last else ""
        if last is not None and r.solver != last:
            lines.append(r"\addlinespace")
        last = r.solver
        lines.append(
            f"{solver} & {r.search} & \\texttt{{{r.model}}} & {r.run}/{r.instances} & "
            f"{r.proved} & {r.reached_best} & {_num(r.total_time, '{:,.0f}').replace(',', '{,}')} & "
            f"{_num(r.median_nodes, '{:.0f}')} & {_num(r.median_failures, '{:.0f}')} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def pairs_tex(p: pd.DataFrame, b_label: str = "B") -> str:
    lines = [
        r"\begin{tabular}{@{}lllrrrrrr@{}}",
        r"\toprule",
        (r" & & & \multicolumn{3}{c}{Proved} & \multicolumn{3}{c}{A/" + b_label + r"} \\"),
        r"\cmidrule(lr){4-6}\cmidrule(l){7-9}",
        rf"Solver & A & {b_label} & A & {b_label} & Both & Time & Nodes & Failures \\",
        r"\midrule",
    ]
    for r in p.itertuples():
        lines.append(
            f"{SOLVER_TEX[r.solver]} & {_cfg(r.a)} & {_cfg(r.b)} & {r.proved_a}/{r.instances} & "
            f"{r.proved_b}/{r.instances} & {r.both_proved} & {_ratio(r.time_ratio)} & "
            f"{_ratio(r.node_ratio) if r.solver != 'huub' else '--'} & "
            f"{_ratio(r.failure_ratio)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def blueprint_tex(p: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{@{}llrrrrrrr@{}}",
        r"\toprule",
        (
            r" & & \multicolumn{2}{c}{Proved} & & \multicolumn{2}{c}{Failures (both proved)} & "
            r"\multicolumn{2}{c}{Total time (s)} \\"
        ),
        r"\cmidrule(lr){3-4}\cmidrule(lr){6-7}\cmidrule(l){8-9}",
        r"Solver & Search & Exact & Dense & Both & Exact & Dense & Exact & Dense \\",
        r"\midrule",
    ]
    for r in p.itertuples():
        search = "free" if r.a.endswith("free") else "fixed"
        lines.append(
            f"{SOLVER_TEX[r.solver]} & {search} & {r.proved_a}/{r.instances} & "
            f"{r.proved_b}/{r.instances} & {r.both_proved} & "
            f"{_num(r.failures_a, '{:,.0f}').replace(',', '{,}')} & "
            f"{_num(r.failures_b, '{:,.0f}').replace(',', '{,}')} & "
            f"{_num(r.time_a)} & {_num(r.time_b)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def runtime_figure(t: pd.DataFrame, s: pd.DataFrame, limit_s: float, out: Path) -> None:
    """Per solver, best plain time against best blackbox time, one point per instance."""
    import matplotlib

    matplotlib.use("pgf")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {"pgf.rcfonts": False, "font.size": 8, "pgf.texsystem": "pdflatex", "font.family": "serif"}
    )
    ink, mark, grid = "#52514e", "#2a78d6", "#d9d8d4"
    fig, axes = plt.subplots(1, len(s), figsize=(5.4, 1.9), sharex=True, sharey=True)
    if len(s) == 1:
        axes = [axes]
    lo = 0.05
    for ax, r in zip(axes, s.itertuples(), strict=True):
        g = t[t["solver_name"] == r.solver]
        x = g[g["config"] == r.a].set_index("problem")["time"]
        y = g[g["config"] == r.b].set_index("problem")["time"]
        both = x.index.intersection(y.index)
        ax.plot([lo, limit_s], [lo, limit_s], color=grid, lw=1, zorder=1)
        ax.scatter(
            x.loc[both].clip(lower=lo),
            y.loc[both].clip(lower=lo),
            s=12,
            color=mark,
            edgecolors="white",
            linewidths=0.6,
            zorder=2,
        )
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(lo, limit_s * 1.6)
        ax.set_ylim(lo, limit_s * 1.6)
        ax.set_title(r.solver.replace("cpsat", "CP-SAT").capitalize().replace("Cp-sat", "CP-SAT"))
        ax.set_xlabel(f"plain: {r.a} (s)", color=ink)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.tick_params(colors=ink)
    axes[0].set_ylabel("blackbox (s)", color=ink)
    fig.tight_layout(pad=0.3)
    fig.savefig(out / "runtime.pgf")
    plt.close(fig)


def write_report(t, c, s, p, b, inst, limit_s: float, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.tex").write_text(summary_tex(s))
    (out / "configs.tex").write_text(configs_tex(c))
    (out / "pairs.tex").write_text(pairs_tex(p, "Bb"))
    (out / "blueprint.tex").write_text(blueprint_tex(b))
    runtime_figure(t, s, limit_s, out)
    for name, frame in (
        ("summary", s),
        ("configs", c),
        ("pairs", p),
        ("blueprint", b),
        ("instances", inst),
    ):
        frame.to_csv(out / f"{name}.csv", index=False)
    cols = [
        "problem",
        "setting",
        "model_key",
        "outcome",
        "status",
        "objective",
        "time",
        "time_s",
        "flat_time_s",
        "nodes",
        "failures",
        "peak_rss_mb",
    ]
    t[[c for c in cols if c in t]].sort_values(["problem", "setting", "model_key"]).to_csv(
        out / "runs.csv", index=False
    )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--name", required=True, help="a run under results/")
    p.add_argument("--run-set", default="all", choices=["all", "prelim"])
    p.add_argument("--report", type=Path, help="write the LaTeX tables, figure and CSVs here")
    args = p.parse_args()

    raw = load(args.name, args.run_set)
    if raw.empty:
        raise SystemExit(f"no runs in {bench.RESULTS / args.name / args.run_set}")
    problems, known = checks(raw)
    if raw["limit_s"].nunique() != 1:
        raise SystemExit(f"run sets with different limits: {sorted(raw['limit_s'].unique())}")
    limit_s = float(raw["limit_s"].iloc[0])
    t = full_grid(
        measures(raw, limit_s),
        bench.stems(args.run_set),
        limit_s,
        bench.formulations(args.run_set),
    )
    pd.set_option("display.width", 220)
    print(
        f"{len(raw)} runs on {raw['problem'].nunique()} instances, "
        f"{int(raw['solutions'].sum())} solutions validated, limit {limit_s:.0f} s"
    )
    for line in known:
        print(f"KNOWN {line}")
    c, s, pr, b = configs(t), summary(t), pairs(t), blueprint(t)
    fmt = {"float_format": lambda x: f"{x:.2f}", "index": False}
    print("\n== configurations\n" + c.to_string(**fmt))
    print("\n== best plain (a) against best blackbox (b)\n" + s.to_string(**fmt))
    print("\n== like for like: plain (a) against bb (b)\n" + pr.to_string(**fmt))
    print("\n== blueprint: exact (a) against dense (b)\n" + b.to_string(**fmt))
    inst = instances_table(t, s)
    if args.report:
        write_report(t, c, s, pr, b, inst, limit_s, args.report)
        print(f"\nwrote {args.report}")
    for line in problems:
        print(f"FAIL {line}", file=sys.stderr)
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
