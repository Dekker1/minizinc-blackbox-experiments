#!/usr/bin/env python3
"""Summarise a fixed-energy campaign from its raw results.

    uv run python energy/analysis.py --name prelim
    uv run python energy/analysis.py --name prelim --report energy/report/data

It reads only raw results: every run under energy/results/<name>/, as
bench.py wrote it, through common.collect with validate.validate run on every
solution; and the showcase study's runs that study.py imported, which
bench.py `gaps` does not repeat. A run of this campaign replaces an imported
run of the same instance, model, configuration and limit. The `source`
column says where each run comes from. Missing run sets are skipped, so a
partial campaign can be summarised.

Checks, which make the script exit non-zero after writing its output:

- every solution of every run passes the validator, except the known solver
  bug in KNOWN_INVALID, which is listed instead;
- no run fails, runs out of memory, or reports an instance unsatisfiable
  (every instance has a solution: stacking every rectangle, or running every
  task alone, is one);
- the optima proved for an instance agree across models, configurations and
  run sets, and no run finds a solution below a proved optimum.

The comparisons follow the experimental rules in the top-level README: a
solver is only compared with itself. A *variant* is a (model, configuration)
pair. For every solver and family, in run set main:

- best against best: the plain variant (table or alternative shapes, any
  search) that solves the most instances, ties broken by PAR2, against the
  best blackbox variant chosen the same way. The weak blackbox is an
  ablation and never the best blackbox;
- variants: per solver, family and search, every model against that
  search's best plain variant. These are the like-for-like pairs (the same
  model with and without the blackbox, under the same search annotations)
  and the ablation.

For each comparison: instances solved within the limit; instances where the
variant ends on the best objective any run found (the proved optimum where
there is one), which separates variants on the instances nothing proves;
PAR2 (time if solved, twice the limit otherwise); search effort per second
(nodes for Gecode and Chuffed, failures for Huub and CP-SAT); and the
geometric-mean speed-up and effort ratio on the instances both solved. Times
are mzn-bench's wall time, compilation included. PAR2, the best-variant
pick and the ratios come from common.metrics; times are floored at 0.01 s
and effort at 1 before a ratio or a rate is taken.

The long run set has the study's decisive pairs, rerun at 300 s where one
side did not finish within 60 s. A side that finished at 60 s was not rerun,
since its result cannot change.

The final grid (bench.py final) is one run set named main, at 300 s, so the
same comparisons read it; it has no long run set, so long.csv stays empty:

    uv run python energy/analysis.py --name final --no-import

Output, in energy/results/<name>/:

    collected.csv    one row per run, the collector's columns plus model_key and source
    summary.csv      best against best
    variants.csv     every model against the best plain variant of its search
    long.csv         the 300 s pairs

With --report, the LaTeX tables (summary.tex, variants.tex, long.tex) and the
figure (runtime.pgf) also go to that directory. The PGF backend measures text
with LaTeX, so pdflatex or lualatex must be on PATH.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from common import collect, metrics
from energy import bench, study, validate

SOLVERS = {"gecode": "Gecode", "chuffed": "Chuffed", "huub": "Huub", "cpsat": "CP-SAT"}
FAMILY_NAMES = {"pack": "packing", "sched": "scheduling"}
SEARCH_ORDER = {"pos": 0, "wdeg": 1, "shapes": 2, "free": 3}

# Invalid solutions from a known solver bug, by (instance, model, configuration).
# Empty since software/huub carries the fix for Huub 100.1.0's diffn bug, which
# made the study's run of ("rand-n24-s2", "table", "huub-free") invalid
# (README, "A Huub bug").
KNOWN_INVALID: dict[tuple[str, str, str], str] = {}

# The models of the long table, in column order.
LONG_MODELS = ["table", "altvars", "table-bb"]
# The limit of the long run set; a run at another limit is marked in long.tex.
LONG_LIMIT_S = bench.run_sets()["long"].timeout_s


# ---------------------------------------------------------------------------
# Collecting and checking
# ---------------------------------------------------------------------------


def bb_calls(stderr_tail: str | None) -> dict:
    """The library's call count, from the line energy_bb prints when it unloads."""
    calls = re.findall(r"energy_bb calls=(\d+)", stderr_tail or "")
    # One line per library instance that unloads; a model loads it once.
    return {"bb_calls": sum(int(c) for c in calls) if calls else None}


def load(results: Path, imported: Path | None = study.RECORDS) -> pd.DataFrame:
    """Every run under results/ (any depth), with the study's imported runs.

    A run this campaign made replaces the imported run of the same instance,
    model, configuration and limit.
    """
    new = collect.collect_tree(results, validator=validate.validate, stderr_parser=bb_calls)
    if not new.empty:
        new["model_key"] = new["model"].map(bench.model_key)
        new["source"] = results.name
    old = study.load(imported) if imported is not None else pd.DataFrame()
    table = collect.merge_imported(new, old, ["problem", "model_key", "configuration", "limit_s"])
    if table.empty:
        raise SystemExit(f"no run sets under {results} and no imported runs")
    table["solver_name"] = table["configuration"].str.split("-").str[0]
    table["search"] = table["configuration"].str.split("-").str[-1]
    table["family"] = table["problem"].map(bench.family)
    table["solved"] = metrics.solved(table["outcome"])
    table["par2"] = metrics.par2(table["time_s"], table["solved"], table["limit_s"])
    best = best_known(table)
    table["best_found"] = (
        table["objective"].notna()
        & (table["valid"] != False)  # valid is True, False or None
        & (table["objective"] == table["problem"].map(best))
    )
    return table


def best_known(table: pd.DataFrame) -> dict[str, int]:
    """Per instance, a proved optimum, or the best (lowest) valid objective found."""
    found = table[table["objective"].notna() & (table["valid"] != False)]
    best = found.groupby("problem")["objective"].min()
    optimal = found[found["status"] == "OPTIMAL_SOLUTION"]
    best.update(optimal.groupby("problem")["objective"].min())
    return best.to_dict()


def known_invalid(r) -> str | None:
    return KNOWN_INVALID.get((r.problem, r.model_key, r.configuration))


def problems(table: pd.DataFrame) -> tuple[list[str], list[str]]:
    """(problems, notes): problems fail the analysis; notes list the known bugs."""
    out, notes = [], []
    for r in table.itertuples():
        run = f"{r.run_set}/{r.problem}/{r.model_key}/{r.configuration}"
        if r.valid is False:
            bug = known_invalid(r)
            if bug:
                notes.append(f"{run}: invalid ({bug}): {r.invalid_reason}")
            else:
                out.append(f"{run}: invalid: {r.invalid_reason}")
        if r.outcome in ("error", "memout", "missing"):
            out.append(f"{run}: {r.outcome} ({r.status})")
        if r.status == "UNSATISFIABLE":
            out.append(f"{run}: reports a satisfiable instance unsatisfiable")
    optimal = table[table["status"] == "OPTIMAL_SOLUTION"]
    for problem, group in optimal.groupby("problem"):
        optima = sorted(group["objective"].unique())
        if len(optima) > 1:
            claims = group.groupby("objective")["configuration"].apply(list).to_dict()
            out.append(f"{problem}: different optima proved: {claims}")
        found = table[(table["problem"] == problem) & table["objective"].notna()]
        for r in found[found["objective"] < optima[0]].itertuples():
            out.append(
                f"{problem}/{r.model_key}/{r.configuration}: objective {r.objective} "
                f"below the proved optimum {optima[0]}"
            )
    return out, notes


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------


def variant_stats(runs: pd.DataFrame) -> dict:
    """The rate is effort per second, with both floored as in a ratio (common.metrics)."""
    rate = [
        max(float(e), metrics.EFFORT_FLOOR) / max(float(t), metrics.TIME_FLOOR_S)
        for e, t in zip(runs["effort"], runs["time_s"], strict=True)
    ]
    return {
        "instances": runs["problem"].nunique(),
        "solved": int(runs["solved"].sum()),
        "best_found": int(runs["best_found"].sum()),
        "par2": float(runs["par2"].mean()),
        "rate": metrics.geomean(rate),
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
    """The (model, configuration) among `models` that common.metrics.best_variant picks."""
    return metrics.best_variant(
        runs[runs["model_key"].isin(models)], ["model_key", "configuration"]
    )


def runs_of(runs: pd.DataFrame, variant: tuple[str, str]) -> pd.DataFrame:
    model, config = variant
    return runs[(runs["model_key"] == model) & (runs["configuration"] == config)]


def summary(table: pd.DataFrame) -> pd.DataFrame:
    main = table[table["run_set"] == "main"]
    rows = []
    for solver in SOLVERS:
        for fam in bench.FAMILIES:
            runs = main[(main["solver_name"] == solver) & (main["family"] == fam)]
            plain, bb = best_variant(runs, bench.PLAIN), best_variant(runs, bench.BLACKBOX)
            if plain is None or bb is None:
                continue
            a, b = runs_of(runs, plain), runs_of(runs, bb)
            row = {
                "solver": solver,
                "family": fam,
                "instances": runs["problem"].nunique(),
                "plain": "/".join(plain),
                "blackbox": "/".join(bb),
            }
            row |= {f"plain_{k}": v for k, v in variant_stats(a).items()}
            row |= {f"bb_{k}": v for k, v in variant_stats(b).items()}
            row |= compare(a, b)
            rows.append(row)
    return pd.DataFrame(rows)


def variants(table: pd.DataFrame) -> pd.DataFrame:
    main = table[table["run_set"] == "main"]
    rows = []
    keys = ["solver_name", "family", "search"]
    for (solver, fam, search), runs in main.groupby(keys, sort=False):
        plain = best_variant(runs, bench.PLAIN)
        base = runs_of(runs, plain) if plain else None
        for (model, config), v in runs.groupby(["model_key", "configuration"], sort=False):
            row = {
                "solver": solver,
                "family": fam,
                "search": search,
                "model": model,
                "configuration": config,
            }
            row["baseline"] = "/".join(plain) if plain else None
            row |= variant_stats(v)
            row |= compare(base, v) if base is not None else {}
            rows.append(row)
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    order = {m: k for k, m in enumerate([*bench.PLAIN, *bench.BLACKBOX, *bench.ABLATION])}
    out["_s"] = out["solver"].map(list(SOLVERS).index)
    out["_f"] = out["family"].map(bench.FAMILIES.index)
    out["_q"] = out["search"].map(SEARCH_ORDER)
    out["_m"] = out["model"].map(order)
    return out.sort_values(["_s", "_f", "_q", "_m"]).drop(columns=["_s", "_f", "_q", "_m"])


def long(table: pd.DataFrame) -> pd.DataFrame:
    """Per configuration and rerun instance, each model of the pair at 300 s or at 60 s."""
    rerun = table[table["run_set"] == "long"]
    main = table[table["run_set"] == "main"]
    rows = []
    if rerun.empty:  # the final grid has no long run set
        return pd.DataFrame(rows)
    for config, cells in bench.LONG.items():
        models = [m for m in LONG_MODELS if any(m == k for _, k in cells)]
        for problem in dict.fromkeys(i for i, _ in cells):
            row = {"configuration": config, "problem": problem}
            for model in models:
                run = runs_of(rerun[rerun["problem"] == problem], (model, config))
                if run.empty:  # finished within the main limit, so not rerun
                    run = runs_of(main[main["problem"] == problem], (model, config))
                r = run.iloc[0] if len(run) else None
                row |= {
                    f"{model}_limit_s": r["limit_s"] if r is not None else None,
                    f"{model}_solved": bool(r["solved"]) if r is not None else None,
                    f"{model}_invalid": r is not None and r["outcome"] == "invalid",
                    f"{model}_time_s": r["time_s"] if r is not None else None,
                    f"{model}_objective": r["objective"] if r is not None else None,
                }
            rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# LaTeX
# ---------------------------------------------------------------------------


def tex_variant(variant: str) -> str:
    model, config = variant.split("/")
    return rf"\texttt{{{model}}}, {config.split('-')[-1]}"


def fmt(x: float, digits: int = 1) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "--"
    return f"{x:.{digits}f}"


def summary_tex(s: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{llr lrr lrr rrr}",
        r"\toprule",
        (
            r" & & & \multicolumn{3}{c}{Best plain} & \multicolumn{3}{c}{Best blackbox}"
            r" & \multicolumn{3}{c}{Both solved} \\"
        ),
        r"\cmidrule(lr){4-6}\cmidrule(lr){7-9}\cmidrule(lr){10-12}",
        (
            r"Solver & Family & $n$ & Variant & Sol. & Best & Variant & Sol. & Best"
            r" & $n$ & Speed-up & Effort \\"
        ),
        r"\midrule",
    ]
    for solver, group in s.groupby("solver", sort=False):
        first = True
        for r in group.itertuples():
            label = SOLVERS[solver] if first else ""
            first = False
            lines.append(
                f"{label} & {FAMILY_NAMES[r.family]} & {r.instances} & {tex_variant(r.plain)} & "
                f"{r.plain_solved} & {r.plain_best_found} & {tex_variant(r.blackbox)} & "
                f"{r.bb_solved} & {r.bb_best_found} & {r.both_solved} & "
                f"{fmt(r.speedup)} & {fmt(r.effort_ratio)} \\\\"
            )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def variants_tex(v: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{lll l rrrr rrr}",
        r"\toprule",
        r" & & & & & & & & \multicolumn{3}{c}{vs best plain} \\",
        r"\cmidrule(lr){9-11}",
        (
            r"Solver & Family & Search & Model & Sol. & Best & PAR2 & Rate"
            r" & $n$ & Speed-up & Effort \\"
        ),
        r"\midrule",
    ]
    for (solver, fam, search), group in v.groupby(["solver", "family", "search"], sort=False):
        first = True
        for r in group.itertuples():
            label = f"{SOLVERS[solver]} & {FAMILY_NAMES[fam]} & {search}" if first else " & & "
            first = False
            is_base = r.baseline == f"{r.model}/{r.configuration}"
            vs = (
                r"\multicolumn{3}{c}{baseline}"
                if is_base
                else f"{r.both_solved} & {fmt(r.speedup)} & {fmt(r.effort_ratio)}"
            )
            lines.append(
                f"{label} & \\texttt{{{r.model}}} & {r.solved} & {r.best_found} & "
                f"{fmt(r.par2, 0)} & {fmt(r.rate / 1000, 1)} & {vs} \\\\"
            )
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


def long_tex(t: pd.DataFrame) -> str:
    head = " & ".join(rf"\texttt{{{m}}}" for m in LONG_MODELS)
    lines = [
        r"\begin{tabular}{ll" + "r" * len(LONG_MODELS) + "}",
        r"\toprule",
        rf"Configuration & Instance & {head} \\",
        r"\midrule",
    ]

    def result(r: dict, model: str) -> str:
        solved = r.get(f"{model}_solved")
        if solved is None or pd.isna(solved):
            return "--"
        mark = "" if r[f"{model}_limit_s"] == LONG_LIMIT_S else "$^*$"
        if r[f"{model}_invalid"]:
            return "invalid" + mark
        if solved:
            return f"{r[f'{model}_time_s']:.1f}\\,s{mark}"
        obj = r[f"{model}_objective"]
        return "t/o" + ("" if pd.isna(obj) else f" ({int(obj)})") + mark

    for config, group in t.groupby("configuration", sort=False):
        first = True
        for r in group.to_dict("records"):
            label = f"\\texttt{{{config}}}" if first else ""
            first = False
            cells = " & ".join(result(r, m) for m in LONG_MODELS)
            name = r["problem"].replace("_", r"\_")
            lines.append(f"{label} & {name} & {cells} \\\\")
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

    main = table[table["run_set"] == "main"]
    # Where an unsolved run is drawn, beyond the limit: 60 s in the preliminary
    # grid, 300 s in the final one.
    timeout = 200.0 if main["limit_s"].max() <= 60 else 1000.0
    ticks = [0.1, 1, 10] if timeout < 1000 else [0.1, 1, 10, 100]
    solvers = [k for k in SOLVERS if k in set(s["solver"])]
    fig, axes = plt.subplots(1, len(solvers), figsize=(5.3, 1.75), squeeze=False)
    markers = {"pack": "o", "sched": "s"}
    for ax, solver in zip(axes[0], solvers, strict=True):
        for k, fam in enumerate(bench.FAMILIES):
            pick = s[(s["solver"] == solver) & (s["family"] == fam)]
            if pick.empty:
                continue
            r = pick.iloc[0]
            runs = main[(main["solver_name"] == solver) & (main["family"] == fam)]
            a = runs_of(runs, tuple(r["plain"].split("/")))
            b = runs_of(runs, tuple(r["blackbox"].split("/")))
            both = a.merge(b, on="problem", suffixes=("_a", "_b"))
            ax.scatter(
                np.where(both["solved_a"], both["time_s_a"], timeout),
                np.where(both["solved_b"], both["time_s_b"], timeout),
                s=10,
                marker=markers[fam],
                label=FAMILY_NAMES[fam],
                facecolors="none",
                edgecolors=f"C{k}",
                linewidths=0.7,
            )
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(0.1, timeout * 1.4)
        ax.set_ylim(0.1, timeout * 1.4)
        ax.plot([0.1, timeout], [0.1, timeout], color="0.6", linewidth=0.5)
        labels = [f"{t:g}" for t in ticks] + ["t/o"]
        ax.set_xticks([*ticks, timeout], labels)
        ax.set_yticks([*ticks, timeout], labels)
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

    found, notes = problems(table)
    s, v, lg = summary(table), variants(table), long(table)
    for frame, name in ((s, "summary"), (v, "variants"), (lg, "long")):
        frame.to_csv(results / f"{name}.csv", index=False)

    counts = table.groupby(["run_set", "outcome"]).size().unstack(fill_value=0)
    print(counts.to_string(), end="\n\n")
    cols = [
        "solver",
        "family",
        "plain",
        "plain_solved",
        "plain_best_found",
        "blackbox",
        "bb_solved",
        "bb_best_found",
        "both_solved",
        "speedup",
        "effort_ratio",
    ]
    if not s.empty:
        print(s[cols].to_string(index=False, float_format="%.2f"), end="\n\n")
    if not v.empty:
        vcols = ["solver", "family", "search", "model", "instances", "solved"]
        vcols += ["best_found", "par2", "rate", "both_solved", "speedup", "effort_ratio"]
        print(v[vcols].to_string(index=False, float_format="%.2f"), end="\n\n")
    if not lg.empty:
        print(lg.to_string(index=False), end="\n\n")

    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
        if not s.empty:
            (args.report / "summary.tex").write_text(summary_tex(s))
            runtime_figure(table, s, args.report / "runtime.pgf")
        if not v.empty:
            (args.report / "variants.tex").write_text(variants_tex(v))
        if not lg.empty:
            (args.report / "long.tex").write_text(long_tex(lg))
        print(f"wrote the tables and figure to {args.report}")

    for line in notes:
        print(f"note: {line}")
    for line in found:
        print(f"FAIL {line}", file=sys.stderr)
    if found:
        sys.exit(1)
    print(f"{len(table)} runs, all valid but any known solver bug listed above, optima agree")


if __name__ == "__main__":
    main()
