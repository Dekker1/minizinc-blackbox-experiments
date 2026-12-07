#!/usr/bin/env python3
"""Summarise a square-packing campaign from its raw results.

    uv run python packing/analysis.py --name prelim
    uv run python packing/analysis.py --name prelim --report packing/report/data

It reads only raw results: every run under packing/results/<name>/, as
bench.py wrote it, through common.collect with validate.validate run on every
solution; and the showcase study's runs that study.py imported, which
bench.py `gaps` does not repeat. A run of this campaign replaces an imported
run of the same instance, model, configuration and limit. The `source`
column says where each run comes from. Missing run sets are skipped, so a
partial campaign can be summarised.

Checks, which make the script exit non-zero after writing its output:

- every solution of every run passes the validator, except known solver
  bugs listed in KNOWN_INVALID (none so far);
- no run fails or runs out of memory;
- no square or partridge instance is reported unsatisfiable (the board is
  large enough for a shelf packing), and every rectangle that a run decides
  gets the answer in instances/known.json;
- the optima proved for an instance agree across models, configurations and
  run sets, equal the optimum in known.json, and no run finds a solution
  below a proved optimum.

The comparisons follow the experimental rules in the top-level README: a
solver is only compared with itself. A *variant* is a (model, configuration)
pair, and the configuration says whether the search is fixed or free. In
run set main:

- best against best, per solver and family: on the instances where the
  solver ran so-split (the strongest plain model), or on all its instances
  of the family where it did not, the plain variant that solves the most
  instances, ties broken by PAR2, against the best blackbox variant chosen
  the same way. Only variants that ran on all those instances compete;
- pairs: every blackbox variant against the variant it extends (BLACKBOX in
  bench.py) under the same configuration, on the instances both ran. These
  are the like-for-like pairs and the ablations.

For each comparison: instances solved within the limit (an optimum proved,
or a rectangle decided); instances where the variant ends on the best side
any run found (the proved optimum where there is one), which is what
separates variants on the partridge family, where little is proved; PAR2
(time if solved, twice the limit otherwise); search effort per second
(nodes for Gecode and Chuffed, failures for Huub and CP-SAT); and the
geometric-mean speed-up and effort ratio on the instances both solved. Times
are mzn-bench's wall time, compilation included. PAR2, the best-variant
pick and the ratios come from common.metrics; times are floored at 0.01 s
and effort at 1 before a ratio or a rate is taken.

The long run set has the study's decisive pairs, rerun at 300 s where one
side did not finish within 60 s (a side that finished was not rerun, since
its result cannot change), and the partridge family at 300 s.

The final grid (bench.py final) is written as run set main, at 300 s, with
no long run set, so long.csv is left empty. Analyse it without the study's
runs:

    uv run python packing/analysis.py --name final --no-import

Output, in packing/results/<name>/:

    collected.csv    one row per run, the collector's columns plus model_key and source
    summary.csv      best against best
    pairs.csv        every blackbox variant against the variant it extends
    long.csv         the 300 s decisive pairs
    partridge.csv    the partridge sides at 60 s and 300 s

With --report, the LaTeX tables (summary.tex, pairs.tex, long.tex,
partridge.tex) and the figure (runtime.pgf) also go to that directory. The
PGF backend measures text with LaTeX, so pdflatex or lualatex must be on PATH.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from common import collect, metrics
from packing import bench, study, validate

SOLVERS = {"gecode": "Gecode", "chuffed": "Chuffed", "huub": "Huub", "cpsat": "CP-SAT"}
FAMILY_NAMES = {"sq": "squares", "rect": "rectangles", "partridge": "partridge"}

# Invalid solutions from a known solver bug, by (instance, model, configuration).
KNOWN_INVALID: dict[tuple[str, str, str], str] = {}

# The limit of the long run set; a run at another limit is marked in long.tex.
LONG_LIMIT_S = bench.run_sets()["long"].timeout_s

# The models of the partridge table, in column order.
PARTRIDGE_MODELS = [
    "lb-disj",
    "bb-colmajor",
    "cheb-shell",
    "bb-chebyshev",
    "bb-chebyshev-waste",
    "so-split",
    "so-split-strip",
]


# ---------------------------------------------------------------------------
# Collecting and checking
# ---------------------------------------------------------------------------


def load(results: Path, imported: Path | None = study.RECORDS) -> pd.DataFrame:
    """Every run under results/ (any depth), with the study's imported runs.

    A run this campaign made replaces the imported run of the same instance,
    model, configuration and limit.
    """
    new = collect.collect_tree(results, validator=validate.validate)
    if not new.empty:
        new["model_key"] = new["model"].map(bench.model_key)
        new["source"] = results.name
    old = study.load(imported) if imported is not None else pd.DataFrame()
    table = collect.merge_imported(new, old, ["problem", "model_key", "configuration", "limit_s"])
    if table.empty:
        raise SystemExit(f"no run sets under {results} and no imported runs")
    table["solver_name"] = table["configuration"].str.split("-").str[0]
    table["free"] = table["configuration"].str.endswith("-free")
    table["family"] = table["problem"].map(bench.family)
    table["solved"] = metrics.solved(table["outcome"])
    table["par2"] = metrics.par2(table["time_s"], table["solved"], table["limit_s"])
    best = best_known(table)
    optimisation = table["family"] != "rect"
    table["best_found"] = np.where(
        optimisation,
        table["objective"].notna()
        & (table["valid"] != False)  # valid is True, False or None
        & (table["objective"] == table["problem"].map(best)),
        table["solved"],
    )
    return table


def best_known(table: pd.DataFrame) -> dict[str, int]:
    """Per instance, a proved optimum, or the best (lowest) valid side found."""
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
    known = validate.known()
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
        feasible = known.get(r.problem, {}).get("feasible", r.family != "rect")
        if r.status == "UNSATISFIABLE" and feasible:
            out.append(f"{run}: reports a feasible instance unsatisfiable")
        if r.family == "rect" and r.status == "OPTIMAL_SOLUTION" and not feasible:
            out.append(f"{run}: reports a packing of an infeasible rectangle")
    optimal = table[(table["status"] == "OPTIMAL_SOLUTION") & (table["family"] != "rect")]
    for problem, group in optimal.groupby("problem"):
        optima = sorted(group["objective"].unique())
        if len(optima) > 1:
            claims = group.groupby("objective")["configuration"].apply(list).to_dict()
            out.append(f"{problem}: different optima proved: {claims}")
        expected = known.get(problem, {}).get("optimum")
        if expected is not None and optima[0] != expected:
            out.append(f"{problem}: proved optimum {optima[0]:.0f}, known optimum {expected}")
        found = table[(table["problem"] == problem) & table["objective"].notna()]
        for r in found[found["objective"] < optima[0]].itertuples():
            out.append(
                f"{problem}/{r.model_key}/{r.configuration}: side {r.objective:.0f} "
                f"below the proved optimum {optima[0]:.0f}"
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


def runs_of(runs: pd.DataFrame, variant: tuple[str, str]) -> pd.DataFrame:
    model, config = variant
    return runs[(runs["model_key"] == model) & (runs["configuration"] == config)]


def best_variant(runs: pd.DataFrame, models: list[str]) -> tuple[str, str] | None:
    """The (model, configuration) among `models` that common.metrics.best_variant picks."""
    return metrics.best_variant(
        runs[runs["model_key"].isin(models)], ["model_key", "configuration"]
    )


def common_runs(runs: pd.DataFrame) -> pd.DataFrame:
    """The runs on the instances where so-split ran, of the variants that ran on all of them.

    Where so-split did not run (the final grid's Gecode partridge runs), every
    instance of the runs counts.
    """
    base = set(runs[runs["model_key"] == "so-split"]["problem"]) or set(runs["problem"])
    if not base:
        return runs.iloc[0:0]
    runs = runs[runs["problem"].isin(base)]
    complete = runs.groupby(["model_key", "configuration"])["problem"].nunique() == len(base)
    keep = set(complete[complete].index)
    return runs[[v in keep for v in zip(runs["model_key"], runs["configuration"], strict=True)]]


def summary(table: pd.DataFrame) -> pd.DataFrame:
    main = table[table["run_set"] == "main"]
    rows = []
    for solver in SOLVERS:
        for fam in bench.FAMILIES:
            runs = common_runs(main[(main["solver_name"] == solver) & (main["family"] == fam)])
            plain = best_variant(runs, bench.PLAIN)
            bb = best_variant(runs, list(bench.BLACKBOX))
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


def pairs(table: pd.DataFrame) -> pd.DataFrame:
    """Every blackbox variant against the variant it extends, on the instances both ran."""
    main = table[table["run_set"] == "main"]
    rows = []
    for solver in SOLVERS:
        for fam in bench.FAMILIES:
            for config in bench.SETTINGS:
                runs = main[
                    (main["solver_name"] == solver)
                    & (main["family"] == fam)
                    & (main["configuration"] == config)
                ]
                for model, (base_model, adds) in bench.BLACKBOX.items():
                    b = runs_of(runs, (model, config))
                    a = runs_of(runs, (base_model, config))
                    shared = set(a["problem"]) & set(b["problem"])
                    if not shared:
                        continue
                    a, b = a[a["problem"].isin(shared)], b[b["problem"].isin(shared)]
                    row = {
                        "solver": solver,
                        "family": fam,
                        "configuration": config,
                        "base": base_model,
                        "model": model,
                        "adds": adds,
                    }
                    row |= {f"base_{k}": v for k, v in variant_stats(a).items()}
                    row |= {f"bb_{k}": v for k, v in variant_stats(b).items()}
                    row |= compare(a, b)
                    rows.append(row)
    return pd.DataFrame(rows)


def long(table: pd.DataFrame) -> pd.DataFrame:
    """The decisive pairs at 300 s (sq and rect): so-split and the strip blackbox.

    Empty without a long run set, as in the final grid, which runs every cell at 300 s.
    """
    rerun = table[table["run_set"] == "long"]
    if rerun.empty:
        return pd.DataFrame()
    main = table[table["run_set"] == "main"]
    rows = []
    for config, cells in bench.LONG.items():
        for problem in dict.fromkeys(i for i, _ in cells if bench.family(i) != "partridge"):
            row = {"configuration": config, "problem": problem}
            for model in bench.STRIP:
                run = runs_of(rerun[rerun["problem"] == problem], (model, config))
                if run.empty:  # finished within the main limit, so not rerun
                    run = runs_of(main[main["problem"] == problem], (model, config))
                r = run.iloc[0] if len(run) else None
                row |= {
                    f"{model}_limit_s": r["limit_s"] if r is not None else None,
                    f"{model}_solved": bool(r["solved"]) if r is not None else None,
                    f"{model}_time_s": r["time_s"] if r is not None else None,
                    f"{model}_status": r["status"] if r is not None else None,
                }
            rows.append(row)
    return pd.DataFrame(rows)


def partridge(table: pd.DataFrame) -> pd.DataFrame:
    """The side each partridge variant ends on, at 60 s and at 300 s."""
    runs = table[table["family"] == "partridge"]
    rows = []
    for (config, problem, limit), group in runs.groupby(
        ["configuration", "problem", "limit_s"], sort=False
    ):
        row = {"configuration": config, "problem": problem, "limit_s": limit}
        for r in group.itertuples():
            row[f"{r.model_key}_side"] = r.objective
            row[f"{r.model_key}_proved"] = r.status == "OPTIMAL_SOLUTION"
            row[f"{r.model_key}_time_s"] = r.time_s
        rows.append(row)
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["_c"] = out["configuration"].map(list(bench.SETTINGS).index)
    out["_p"] = out["problem"].str.extract(r"n(\d+)", expand=False).astype(int)
    out = out.sort_values(["limit_s", "_c", "_p"]).drop(columns=["_c", "_p"])
    return out.reset_index(drop=True)


# ---------------------------------------------------------------------------
# LaTeX
# ---------------------------------------------------------------------------


def config_tex(config: str) -> str:
    return "free" if config.endswith("-free") else "fixed"


def tex_variant(variant: str) -> str:
    """A model, marked with a superscript f under free search."""
    model, config = variant.split("/")
    mark = r"$^{\mathrm{f}}$" if config_tex(config) == "free" else ""
    return rf"\texttt{{{model}}}{mark}"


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


def pairs_tex(p: pd.DataFrame) -> str:
    lines = [
        r"\begin{tabular}{ll ll r rr rr rrr}",
        r"\toprule",
        (
            r" & & & & & \multicolumn{2}{c}{Solved} & \multicolumn{2}{c}{Best}"
            r" & \multicolumn{3}{c}{Both solved} \\"
        ),
        r"\cmidrule(lr){6-7}\cmidrule(lr){8-9}\cmidrule(lr){10-12}",
        (
            r"Family & Search & Base & Blackbox & $n$ & base & bb & base & bb"
            r" & $n$ & Speed-up & Effort \\"
        ),
        r"\midrule",
    ]
    for solver, group in p.groupby("solver", sort=False):
        lines.append(rf"\multicolumn{{12}}{{@{{}}l}}{{\textit{{{SOLVERS[solver]}}}}} \\")
        for r in group.itertuples():
            lines.append(
                f"{FAMILY_NAMES[r.family]} & {config_tex(r.configuration)} & "
                f"\\texttt{{{r.base}}} & \\texttt{{{r.model}}} & {r.bb_instances} & "
                f"{r.base_solved} & {r.bb_solved} & {r.base_best_found} & {r.bb_best_found} & "
                f"{r.both_solved} & {fmt(r.speedup)} & {fmt(r.effort_ratio)} \\\\"
            )
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


def long_tex(t: pd.DataFrame) -> str:
    head = " & ".join(rf"\texttt{{{m}}}" for m in bench.STRIP)
    lines = [
        r"\begin{tabular}{llr" + "r" * len(bench.STRIP) + "}",
        r"\toprule",
        rf"Configuration & Instance & Answer & {head} \\",
        r"\midrule",
    ]

    def result(r: dict, model: str) -> str:
        solved = r.get(f"{model}_solved")
        if solved is None or pd.isna(solved):
            return "--"
        mark = "" if r[f"{model}_limit_s"] == LONG_LIMIT_S else "$^*$"
        if solved:
            return f"{r[f'{model}_time_s']:.1f}\\,s{mark}"
        return "t/o" + mark

    known = validate.known()
    for config, group in t.groupby("configuration", sort=False):
        first = True
        for r in group.to_dict("records"):
            label = f"\\texttt{{{config}}}" if first else ""
            first = False
            entry = known.get(r["problem"], {})
            answer = {True: "feasible", False: "infeasible"}.get(entry.get("feasible"), "")
            if "optimum" in entry:
                answer = str(entry["optimum"])
            cells = " & ".join(result(r, m) for m in bench.STRIP)
            lines.append(f"{label} & {r['problem']} & {answer} & {cells} \\\\")
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


def partridge_tex(t: pd.DataFrame) -> str:
    """One row per configuration and model, one column per limit and size."""
    limits = sorted(t["limit_s"].unique())
    sizes = sorted(t["problem"].unique(), key=lambda p: int(p.removeprefix("partridge-n")))
    cols = [(lim, p) for lim in limits for p in sizes]
    groups = "".join(rf" & \multicolumn{{{len(sizes)}}}{{c}}{{{lim}\,s}}" for lim in limits)
    rules = "".join(
        rf"\cmidrule(lr){{{3 + k * len(sizes)}-{2 + (k + 1) * len(sizes)}}}"
        for k in range(len(limits))
    )
    ns = " & ".join(p.removeprefix("partridge-n") for _, p in cols)
    lines = [
        r"\begin{tabular}{ll" + "r" * len(cols) + "}",
        r"\toprule",
        rf" & {groups} \\",
        rules,
        rf"Configuration & Model & {ns} \\",
        r"\midrule",
    ]

    def result(r: dict | None, model: str) -> str:
        if r is None or f"{model}_proved" not in r or pd.isna(r[f"{model}_proved"]):
            return ""
        side = r.get(f"{model}_side")
        if side is None or pd.isna(side):
            return "--"
        return f"{int(side)}" + ("$^*$" if r[f"{model}_proved"] else "")

    for config, block in t.groupby("configuration", sort=False):
        rows = {(r["limit_s"], r["problem"]): r for r in block.to_dict("records")}
        models = [m for m in PARTRIDGE_MODELS if any(result(r, m) for r in rows.values())]
        for k, m in enumerate(models):
            label = rf"\texttt{{{config}}}" if k == 0 else ""
            cells = " & ".join(result(rows.get(c), m) for c in cols)
            lines.append(rf"{label} & \texttt{{{m}}} & {cells} \\")
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    return "\n".join(lines) + "\n"


def runtime_figure(table: pd.DataFrame, s: pd.DataFrame, path: Path) -> None:
    """Per solver, the time of best plain against best blackbox, on squares and rectangles."""
    import matplotlib

    matplotlib.use("pgf")
    import matplotlib.pyplot as plt

    tex = next((t for t in ("pdflatex", "lualatex", "xelatex") if shutil.which(t)), None)
    if tex is None:
        raise SystemExit("the PGF figure needs pdflatex, lualatex or xelatex on PATH")
    plt.rcParams.update(
        {"pgf.texsystem": tex, "font.size": 8, "font.family": "serif", "pgf.rcfonts": False}
    )

    timeout = 200.0  # where an unsolved run is drawn, beyond the limit
    main = table[table["run_set"] == "main"]
    solvers = [k for k in SOLVERS if k in set(s["solver"])]
    fig, axes = plt.subplots(1, len(solvers), figsize=(5.3, 1.75), squeeze=False)
    markers = {"sq": "o", "rect": "s"}
    for ax, solver in zip(axes[0], solvers, strict=True):
        for k, fam in enumerate(markers):
            pick = s[(s["solver"] == solver) & (s["family"] == fam)]
            if pick.empty:
                continue
            r = pick.iloc[0]
            runs = common_runs(main[(main["solver_name"] == solver) & (main["family"] == fam)])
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

    found, notes = problems(table)
    s, pr, lg, pt = summary(table), pairs(table), long(table), partridge(table)
    for frame, name in ((s, "summary"), (pr, "pairs"), (lg, "long"), (pt, "partridge")):
        frame.to_csv(results / f"{name}.csv", index=False)

    counts = table.groupby(["run_set", "outcome"]).size().unstack(fill_value=0)
    print(counts.to_string(), end="\n\n")
    cols = [
        "solver",
        "family",
        "instances",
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
    if not pr.empty:
        pcols = ["solver", "family", "configuration", "base", "model", "bb_instances"]
        pcols += ["base_solved", "bb_solved", "base_best_found", "bb_best_found"]
        pcols += ["both_solved", "speedup", "effort_ratio", "base_rate", "bb_rate"]
        print(pr[pcols].to_string(index=False, float_format="%.2f"), end="\n\n")
    if not lg.empty:
        print(lg.to_string(index=False), end="\n\n")
    if not pt.empty:
        side = ["configuration", "problem", "limit_s"]
        side += [f"{m}_side" for m in PARTRIDGE_MODELS if f"{m}_side" in pt]
        print(pt[side].to_string(index=False), end="\n\n")

    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
        if not s.empty:
            (args.report / "summary.tex").write_text(summary_tex(s))
            runtime_figure(table, s, args.report / "runtime.pgf")
        if not pr.empty:
            (args.report / "pairs.tex").write_text(pairs_tex(pr))
        if not lg.empty:
            (args.report / "long.tex").write_text(long_tex(lg))
        if not pt.empty:
            (args.report / "partridge.tex").write_text(partridge_tex(pt))
        print(f"wrote the tables and figure to {args.report}")

    for line in notes:
        print(f"note: {line}")
    for line in found:
        print(f"FAIL {line}", file=sys.stderr)
    if found:
        sys.exit(1)
    print(f"{len(table)} runs, all valid, answers and optima agree with known.json")


if __name__ == "__main__":
    main()
