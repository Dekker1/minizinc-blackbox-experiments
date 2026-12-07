#!/usr/bin/env python3
"""Summarise a transition campaign from its raw results.

    uv run python transitions/analysis.py --name prelim
    uv run python transitions/analysis.py --name prelim --report transitions/report/data

It reads only raw results: every run under transitions/results/<name>/, as
bench.py wrote it, through common.collect with validate.validate run on every
solution; and the showcase study's runs that study.py imported, which bench.py
`gaps` does not repeat. A run of this campaign replaces an imported run of the
same instance, model, configuration and limit. The `source` column says where
each run comes from. Missing run sets are skipped, so a partial campaign can be
summarised.

Checks, which make the script exit non-zero after writing its output:

- every solution of every run passes the validator;
- no run fails or reports a feasible instance unsatisfiable (every instance
  has a tour);
- the optima proved for an instance agree across models, configurations and
  run sets, and no run finds a solution better than a proved optimum.

The comparisons follow the experimental rules in the top-level README: a
solver is only compared with itself. A *variant* is a (model, configuration)
pair, and for every solver and run set:

- best against best: the plain variant (table or pwl, any search) that solves
  the most instances, ties broken by PAR2, against the best blackbox variant
  (bb-pwl or bb-sine) chosen the same way;
- like-for-like pairs: each plain model against each blackbox model with the
  same configuration, so with the same search annotations.

For each comparison: instances solved within the limit, PAR2 (time if solved,
twice the limit otherwise), the geometric-mean speed-up and effort ratio on
the instances both solved (as common.metrics defines them), and the median
and largest peak memory. A run that exceeds the memory cap counts as
unsolved, and the script lists it. Times are mzn-bench's wall time,
compilation included: a table model pays for its table while it compiles.

The ablation compares the coarse blueprint (run set coarse) with the exact one
(the same instances and limit in run set ari18r). The LNS run set reports the
best tour each model finds with Gecode's LNS against the fixed search.

The long run set has the study's like-for-like pairs (bench.LONG_PAIRS) at
300 s, on the instances where one side did not finish within 60 s. A side
that finished at 60 s was not rerun, since its result cannot change; its
60 s run stands in. For each pair and instance, long.csv has both sides'
outcome, time and best tour.

The final grid (bench.py final) has the same run sets, all at 300 s and with
one plain and one blackbox model per configuration, and no long run set.
Analyse it with --no-import, so that no imported run is mixed in.

Output, in transitions/results/<name>/:

    collected.csv    one row per run, the collector's columns plus run_set and model_key
    summary.csv      best against best
    pairs.csv        like-for-like pairs
    ablation.csv     coarse against exact blueprint
    lns.csv          LNS against the fixed search
    long.csv         the 300 s pairs

With --report, the LaTeX tables (summary.tex, pairs.tex, ablation.tex,
lns.tex, long.tex) and the figure (runtime.pgf) also go to that directory. The PGF
backend measures text with LaTeX, so pdflatex or lualatex must be on PATH.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from common import collect, metrics
from transitions import bench, study, validate

FAMILIES = ["ari18r", "ari15", "sine"]
PLAIN = ["table", "pwl"]
BLACKBOX = ["bb-pwl", "bb-sine"]
SOLVERS = {"gecode": "Gecode", "chuffed": "Chuffed", "huub": "Huub", "cpsat": "CP-SAT"}
FAMILY_LABELS = {"ari18r": "IGP-18", "ari15": "IGP-15", "sine": "Sine"}


# ---------------------------------------------------------------------------
# Collecting and checking
# ---------------------------------------------------------------------------


def load(results: Path, imported: Path | None = study.RECORDS) -> pd.DataFrame:
    """Every run under results/<run set>/ (any depth), with the study's imported runs.

    A run this campaign made replaces the imported run of the same instance,
    model, configuration and limit.
    """
    tables = []
    for run_set in sorted(bench.run_sets()):
        t = collect.collect_tree(results / run_set, validator=validate.validate)
        if not t.empty:
            # run.json names the mzn-bench run: the run set, or <run set>-<setting>.
            t["run_set"] = run_set
            t["model_key"] = t["model"].map(bench.model_key)
            t["source"] = results.name
            tables.append(t)
    new = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
    old = study.load(imported) if imported is not None else pd.DataFrame()
    table = collect.merge_imported(new, old, ["problem", "model_key", "configuration", "limit_s"])
    if table.empty:
        raise SystemExit(f"no run sets under {results} and no imported runs")
    table["solver_name"] = table["configuration"].str.split("-").str[0]
    table["family"] = table["problem"].str.split("-").str[0]
    table["solved"] = metrics.solved(table["outcome"])
    table["par2"] = metrics.par2(table["time_s"], table["solved"], table["limit_s"])
    return table


def memouts(table: pd.DataFrame) -> list[str]:
    """The runs stopped at the memory cap. They count as unsolved, and are listed."""
    return [
        f"{r.run_set}/{r.problem}/{r.model_key}/{r.configuration}: memout"
        for r in table[table["outcome"] == "memout"].itertuples()
    ]


def problems(table: pd.DataFrame) -> list[str]:
    out = []
    for r in table.itertuples():
        run = f"{r.run_set}/{r.problem}/{r.model_key}/{r.configuration}"
        if r.valid is False:
            out.append(f"{run}: invalid: {r.invalid_reason}")
        if r.outcome in ("error", "missing"):
            out.append(f"{run}: {r.outcome} ({r.status})")
        if r.status == "UNSATISFIABLE":
            out.append(f"{run}: reports a feasible instance unsatisfiable")
    optimal = table[table["status"] == "OPTIMAL_SOLUTION"]
    for problem, group in optimal.groupby("problem"):
        optima = sorted(group["objective"].unique())
        if len(optima) > 1:
            claims = group.groupby("objective")["configuration"].apply(list).to_dict()
            out.append(f"{problem}: different optima proved: {claims}")
        found = table[(table["problem"] == problem) & table["objective"].notna()]
        better = found[found["objective"] < optima[0]]
        for r in better.itertuples():
            out.append(
                f"{problem}/{r.model_key}/{r.configuration}: tour {r.objective} "
                f"below the proved optimum {optima[0]}"
            )
    return out


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------


def variant_stats(runs: pd.DataFrame) -> dict:
    return {
        "solved": int(runs["solved"].sum()),
        "par2": float(runs["par2"].mean()),
        "peak_median_mb": float(runs["peak_rss_mb"].median()),
        "peak_max_mb": float(runs["peak_rss_mb"].max()),
    }


def compare(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    """b against a, per problem: speed-up and effort ratio on the problems both solved."""
    both = a.merge(b, on="problem", suffixes=("_a", "_b"))
    both = both[both["solved_a"] & both["solved_b"]]
    return {
        "both_solved": len(both),
        "speedup": metrics.time_ratio(both["time_s_a"], both["time_s_b"]),
        "effort_ratio": metrics.effort_ratio(both["effort_a"], both["effort_b"]),
    }


def best_variant(runs: pd.DataFrame, models: list[str]) -> tuple[str, str] | None:
    """The (model, configuration) among `models` that solves the most, ties broken by lower PAR2."""
    return metrics.best_variant(
        runs[runs["model_key"].isin(models)], ["model_key", "configuration"]
    )


def runs_of(runs: pd.DataFrame, variant: tuple[str, str]) -> pd.DataFrame:
    model, config = variant
    return runs[(runs["model_key"] == model) & (runs["configuration"] == config)]


def summary(table: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for family in FAMILIES:
        fam = table[(table["run_set"] == family)]
        for solver in SOLVERS:
            runs = fam[fam["solver_name"] == solver]
            plain, bb = best_variant(runs, PLAIN), best_variant(runs, BLACKBOX)
            if plain is None or bb is None:
                continue
            a, b = runs_of(runs, plain), runs_of(runs, bb)
            row = {
                "family": family,
                "solver": solver,
                "instances": runs["problem"].nunique(),
                "limit_s": int(runs["limit_s"].iloc[0]),
                "plain": "/".join(plain),
                "blackbox": "/".join(bb),
            }
            row |= {f"plain_{k}": v for k, v in variant_stats(a).items()}
            row |= {f"bb_{k}": v for k, v in variant_stats(b).items()}
            row |= compare(a, b)
            rows.append(row)
    return pd.DataFrame(rows)


def pairs(table: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for family in FAMILIES:
        fam = table[table["run_set"] == family]
        for config, runs in fam.groupby("configuration", sort=False):
            for plain in PLAIN:
                for bb in BLACKBOX:
                    a = runs[runs["model_key"] == plain]
                    b = runs[runs["model_key"] == bb]
                    if a.empty or b.empty:
                        continue
                    row = {"family": family, "configuration": config, "plain": plain, "bb": bb}
                    row |= {f"plain_{k}": v for k, v in variant_stats(a).items()}
                    row |= {f"bb_{k}": v for k, v in variant_stats(b).items()}
                    row |= compare(a, b)
                    rows.append(row)
    return pd.DataFrame(rows)


def ablation(table: pd.DataFrame) -> pd.DataFrame:
    coarse = table[table["run_set"] == "coarse"]
    exact = table[(table["run_set"] == "ari18r") & (table["model_key"] == "bb-pwl")]
    exact = exact[exact["problem"].isin(coarse["problem"])]
    rows = []
    for config, c in coarse.groupby("configuration", sort=False):
        e = exact[exact["configuration"] == config]
        if e.empty:
            continue
        row = {"configuration": config, "instances": c["problem"].nunique()}
        row |= {f"exact_{k}": v for k, v in variant_stats(e).items()}
        row |= {f"coarse_{k}": v for k, v in variant_stats(c).items()}
        # The exact blueprint against the coarse one: > 1 means exact is faster.
        row |= compare(c, e)
        rows.append(row)
    return pd.DataFrame(rows)


def lns(table: pd.DataFrame) -> pd.DataFrame:
    with_lns = table[table["run_set"] == "lns"]
    fixed = table[(table["run_set"] == "ari18r") & (table["configuration"] == "gecode-fixed")]
    rows = []
    for (problem, model), g in with_lns.groupby(["problem", "model_key"]):
        f = fixed[(fixed["problem"] == problem) & (fixed["model_key"] == model)]
        best = table[(table["problem"] == problem) & table["objective"].notna()]["objective"].min()
        rows.append(
            {
                "problem": problem,
                "model": model,
                "best_known": best,
                "fixed_objective": f["objective"].iloc[0] if len(f) else None,
                "fixed_status": f["status"].iloc[0] if len(f) else None,
                "lns_objective": g["objective"].iloc[0],
                "lns_status": g["status"].iloc[0],
            }
        )
    return pd.DataFrame(rows)


def long(table: pd.DataFrame) -> pd.DataFrame:
    """Per like-for-like pair and rerun instance, both sides at 300 s.

    A side without a 300 s run finished within 60 s, and its 60 s run stands
    in. An instance where such a side did not finish is not a pair at 300 s,
    since the study reran its other side for another pair only.
    """
    rerun = table[table["run_set"] == "long"]
    rows = []
    for config, plain, bb in bench.LONG_PAIRS:
        mine = rerun[(rerun["configuration"] == config) & rerun["model_key"].isin([plain, bb])]
        for problem in sorted(mine["problem"].unique()):
            row = {"configuration": config, "problem": problem}
            for side, model in (("plain", plain), ("bb", bb)):
                run = mine[(mine["problem"] == problem) & (mine["model_key"] == model)]
                if run.empty:
                    family = problem.split("-")[0]
                    main = table[(table["run_set"] == family) & (table["problem"] == problem)]
                    run = runs_of(main, (model, config))
                    if run.empty or not run["solved"].iloc[0]:
                        row = None
                        break
                r = run.iloc[0]
                row |= {
                    f"{side}_model": model,
                    f"{side}_limit_s": int(r["limit_s"]),
                    f"{side}_solved": bool(r["solved"]),
                    f"{side}_time_s": r["time_s"],
                    f"{side}_objective": r["objective"],
                }
            if row is not None:
                rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# LaTeX
# ---------------------------------------------------------------------------


def tex_name(variant: str) -> str:
    model, config = variant.split("/")
    search = config.split("-", 1)[1]
    return rf"\texttt{{{model}}}, {search}"


def fmt(x: float, digits: int = 1) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "--"
    return f"{x:.{digits}f}"


def summary_tex(s: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{llr lr lr rrr}",
        r"\toprule",
        (
            r" & & & \multicolumn{2}{c}{Best plain} & \multicolumn{2}{c}{Best blackbox}"
            r" & \multicolumn{3}{c}{Both solved} \\"
        ),
        r"\cmidrule(lr){4-5}\cmidrule(lr){6-7}\cmidrule(lr){8-10}",
        (
            r"Set & Solver & $n$ & Variant & Solved & Variant & Solved"
            r" & $n$ & Speed-up & Effort \\"
        ),
        r"\midrule",
    ]
    for family, group in s.groupby("family", sort=False):
        first = True
        for r in group.itertuples():
            label = f"{FAMILY_LABELS[family]} ({r.limit_s}\\,s)" if first else ""
            first = False
            lines.append(
                f"{label} & {SOLVERS[r.solver]} & {r.instances} & {tex_name(r.plain)} & "
                f"{r.plain_solved} & {tex_name(r.blackbox)} & "
                f"{r.bb_solved} & {r.both_solved} & "
                f"{fmt(r.speedup)} & {fmt(r.effort_ratio)} \\\\"
            )
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


# The blackbox each family's like-for-like table compares with.
MAIN_BLACKBOX = {"ari18r": "bb-pwl", "ari15": "bb-pwl", "sine": "bb-sine"}


def pairs_tex(p: pd.DataFrame) -> str:
    """One row per configuration: solved per model, and the blackbox against each plain model."""
    lines = [
        r"\begin{tabular}{ll rrr rr rr}",
        r"\toprule",
        (
            r" & & \multicolumn{3}{c}{Solved} & \multicolumn{2}{c}{vs \texttt{table}}"
            r" & \multicolumn{2}{c}{vs \texttt{pwl}} \\"
        ),
        r"\cmidrule(lr){3-5}\cmidrule(lr){6-7}\cmidrule(lr){8-9}",
        r"Set & Configuration & \texttt{table} & \texttt{pwl} & bb & $n$ & Speed-up & $n$ & Speed-up \\",
        r"\midrule",
    ]
    for family in FAMILIES:
        group = p[(p["family"] == family) & (p["bb"] == MAIN_BLACKBOX[family])]
        first = True
        order = {c: k for k, c in enumerate(bench.SETTINGS)}
        configs = sorted(group["configuration"].unique(), key=order.get)
        for config in configs:
            rows = group[group["configuration"] == config]
            # The final grid runs one plain model per configuration; the other shows as --.
            by = {r.plain: r for r in rows.itertuples()}
            label = FAMILY_LABELS[family] if first else ""
            first = False
            t, w = by.get("table"), by.get("pwl")
            cells = [*("--" if r is None else str(r.plain_solved) for r in (t, w))]
            cells.append(str((t or w).bb_solved))
            for r in (t, w):
                cells += ["--", "--"] if r is None else [str(r.both_solved), fmt(r.speedup)]
            lines.append(f"{label} & {config} & " + " & ".join(cells) + r" \\")
        if not first:
            lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


def ablation_tex(a: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{l r rr rrr}",
        r"\toprule",
        r"Configuration & $n$ & \multicolumn{2}{c}{Solved} & Both & Speed-up & Effort \\",
        r" & & exact & coarse & & & \\",
        r"\midrule",
    ]
    order = {c: k for k, c in enumerate(bench.SETTINGS)}
    for r in sorted(a.itertuples(), key=lambda r: order[r.configuration]):
        lines.append(
            f"{r.configuration} & {r.instances} & {r.exact_solved} & {r.coarse_solved} & "
            f"{r.both_solved} & {fmt(r.speedup)} & {fmt(r.effort_ratio)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def lns_tex(t: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{ll rrr}",
        r"\toprule",
        r"Instance & Model & Best known & Fixed & LNS \\",
        r"\midrule",
    ]

    def obj(v, status):
        if v is None or pd.isna(v):
            return "--"
        return f"{int(v)}" + ("*" if status == "OPTIMAL_SOLUTION" else "")

    for r in t.itertuples():
        name = r.problem.removeprefix("ari18r-").replace("_", r"\_")
        lines.append(
            f"{name} & \\texttt{{{r.model}}} & {int(r.best_known)} & "
            f"{obj(r.fixed_objective, r.fixed_status)} & {obj(r.lns_objective, r.lns_status)} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def long_tex(t: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{lll ll}",
        r"\toprule",
        r"Configuration & Model & Instance & Plain & \texttt{bb-pwl} \\",
        r"\midrule",
    ]

    def result(r, side):
        if getattr(r, f"{side}_solved"):
            t = getattr(r, f"{side}_time_s")
            return f"{t:.1f}\\,s" + ("" if getattr(r, f"{side}_limit_s") == 300 else "$^*$")
        obj = getattr(r, f"{side}_objective")
        return "t/o" + ("" if pd.isna(obj) else f" ({int(obj)})")

    shown = None
    for (config, plain), group in t.groupby(["configuration", "plain_model"], sort=False):
        first = True
        for r in group.itertuples():
            label = config if config != shown else ""
            model = f"\\texttt{{{plain}}}" if first else ""
            shown, first = config, False
            name = r.problem.removeprefix("ari18r-").replace("_", r"\_")
            lines.append(
                f"{label} & {model} & {name} & {result(r, 'plain')} & {result(r, 'bb')} \\\\"
            )
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


def runtime_figure(table: pd.DataFrame, s: pd.DataFrame, path: Path) -> None:
    """Per solver, the time of best plain against best blackbox for every instance."""
    import matplotlib

    matplotlib.use("pgf")
    import matplotlib.pyplot as plt

    tex = next((t for t in ("pdflatex", "lualatex", "xelatex") if shutil.which(t)), None)
    if tex is None:
        raise SystemExit("the PGF figure needs pdflatex, lualatex or xelatex on PATH")
    plt.rcParams.update(
        {"pgf.texsystem": tex, "font.size": 8, "font.family": "serif", "pgf.rcfonts": False}
    )

    # Where an unsolved run is drawn, beyond every limit: 200 s for the preliminary
    # run sets, twice the limit for the final grid's 300 s.
    timeout = max(200.0, 2.0 * float(s["limit_s"].max()))
    solvers = [k for k in SOLVERS if k in set(s["solver"])]
    fig, axes = plt.subplots(1, len(solvers), figsize=(5.3, 1.75), squeeze=False)
    markers = {"ari18r": "o", "ari15": "s", "sine": "^"}
    for ax, solver in zip(axes[0], solvers, strict=True):
        for r in s[s["solver"] == solver].itertuples():
            runs = table[(table["run_set"] == r.family) & (table["solver_name"] == solver)]
            a = runs_of(runs, tuple(r.plain.split("/")))
            b = runs_of(runs, tuple(r.blackbox.split("/")))
            both = a.merge(b, on="problem", suffixes=("_a", "_b"))
            x = np.where(both["solved_a"], both["time_s_a"], timeout)
            y = np.where(both["solved_b"], both["time_s_b"], timeout)
            ax.scatter(
                x,
                y,
                s=10,
                marker=markers[r.family],
                label=FAMILY_LABELS[r.family],
                facecolors="none",
                edgecolors=f"C{FAMILIES.index(r.family)}",
                linewidths=0.7,
            )
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(0.1, timeout * 1.4)
        ax.set_ylim(0.1, timeout * 1.4)
        ax.plot([0.1, timeout], [0.1, timeout], color="0.6", linewidth=0.5)
        ax.set_xticks([0.1, 1, 10, timeout], ["0.1", "1", "10", "t/o"])
        ax.set_yticks([0.1, 1, 10, timeout], ["0.1", "1", "10", "t/o"])
        ax.set_title(SOLVERS[solver])
        ax.set_xlabel("plain (s)")
        ax.set_aspect("equal")
    axes[0][0].set_ylabel("blackbox (s)")
    axes[0][-1].legend(loc="lower right", fontsize=6, handletextpad=0.2, borderpad=0.3)
    fig.tight_layout()
    fig.savefig(path)


# ---------------------------------------------------------------------------


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--name", required=True, help="reads results/<name>/")
    p.add_argument("--report", type=Path, help="also write the LaTeX tables and figure here")
    p.add_argument("--no-import", action="store_true", help="leave out the study's imported runs")
    args = p.parse_args()

    results = bench.RESULTS / args.name
    results.mkdir(parents=True, exist_ok=True)
    table = load(results, None if args.no_import else study.RECORDS)
    table.to_csv(results / "collected.csv", index=False)

    found = problems(table)
    s, pr, ab, ln, lg = summary(table), pairs(table), ablation(table), lns(table), long(table)
    frames = {"summary": s, "pairs": pr, "ablation": ab, "lns": ln, "long": lg}
    for name, frame in frames.items():
        frame.to_csv(results / f"{name}.csv", index=False)

    counts = table.groupby(["run_set", "outcome"]).size().unstack(fill_value=0)
    print(counts.to_string(), end="\n\n")
    cols = [
        "family",
        "solver",
        "plain",
        "plain_solved",
        "blackbox",
        "bb_solved",
        "both_solved",
        "speedup",
        "effort_ratio",
        "plain_peak_median_mb",
        "bb_peak_median_mb",
    ]
    if not s.empty:
        print(s[cols].to_string(index=False, float_format="%.2f"), end="\n\n")
    if not ab.empty:
        print(ab.to_string(index=False, float_format="%.2f"), end="\n\n")
    if not ln.empty:
        print(ln.to_string(index=False), end="\n\n")
    if not lg.empty:
        print(lg.to_string(index=False, float_format="%.1f"), end="\n\n")

    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
        if not s.empty:
            (args.report / "summary.tex").write_text(summary_tex(s))
            runtime_figure(table, s, args.report / "runtime.pgf")
        if not pr.empty:
            (args.report / "pairs.tex").write_text(pairs_tex(pr))
        if not ab.empty:
            (args.report / "ablation.tex").write_text(ablation_tex(ab))
        if not ln.empty:
            (args.report / "lns.tex").write_text(lns_tex(ln))
        if not lg.empty:
            (args.report / "long.tex").write_text(long_tex(lg))
        print(f"wrote the tables and figure to {args.report}")

    for line in memouts(table):
        print(f"note: {line}")
    for line in found:
        print(f"FAIL {line}", file=sys.stderr)
    if found:
        sys.exit(1)
    print(f"{len(table)} runs, all valid, optima agree")


if __name__ == "__main__":
    main()
