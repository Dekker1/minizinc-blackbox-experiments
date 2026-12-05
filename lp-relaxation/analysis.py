#!/usr/bin/env python3
"""Analyse the LP-relaxation runs.

    uv run python lp-relaxation/analysis.py --name prelim
    uv run python lp-relaxation/analysis.py --name prelim-cb1 --name prelim-gap \
        --report lp-relaxation/report/data

Reads only raw results: the run sets under results/<name>/<run set>/, through
the collector, with validate.py on every solution and the blackbox's
counters parsed from each run's stderr. A configuration is compared only
with itself. Times are mzn-bench's wall time, compilation included, so the
cost of compiling the blackbox's reason blueprint counts. Effort is nodes
for Gecode and Chuffed and failures for Huub and CP-SAT; both are reported
where the solver gives them.

Instance families: `mknap` (mknap1, mknap2), `cb` (Chu and Beasley), `gap`
(gap1 to gap12) and `gapad` (gapa to gapd).

The tables (each as .tex and .csv, and all of them in summary.tex):

- `best`: per family and configuration, the best plain model (plain or
  rootcut) against the best blackbox model (lp or lp-noroot), each chosen
  by common.metrics.best_variant: instances solved, then mean PAR2. The ratios of wall time (with
  compilation), of solve time (without) and of effort are geometric means
  over the instances both solve;
- `pairs`: the like-for-like pairs, plain against lp-noroot and rootcut
  against lp;
- `effort`: per family, configuration and model, the instances solved and
  the geometric means of time, nodes and failures over the common
  instances: those that every main model solving at least one instance
  solves in that configuration;
- `ablation`: lp against lp-bound (reduced-cost fixing against the bound
  alone) and against lp-cold (warm against cold start);
- `lpcost`: per family, configuration and blackbox model, the blackbox
  calls, the time per call, the simplex iterations and fixings per call,
  and the share of solve time spent in the blackbox.

The checks, which fail the analysis: every solution validates, the
objectives of each run improve, a proved optimum equals the published one
where there is one, no two runs prove different optima, and no run fails
other than the known crashes in bench.KNOWN_CRASHES, which are listed.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bench
import lpstats
import validate

from common import collect, metrics

CONFIG_ORDER = list(bench.SETTINGS)
MODEL_ORDER = list(bench.MODELS)
FAMILY_ORDER = ["mknap", "cb", "gap", "gapad"]
PLAIN = ["plain", "rootcut"]
LP = ["lp", "lp-noroot"]
PAIRS = [("plain", "lp-noroot"), ("rootcut", "lp")]
ABLATIONS = [("lp", "lp-bound", "bound only"), ("lp", "lp-cold", "cold start")]
CONFIG_TEX = {
    "gecode": r"\Gecode",
    "chuffed": r"\Chuffed",
    "chuffed-free": r"\Chuffed{} (free)",
    "huub": r"\Huub",
    "huub-free": r"\Huub{} (free)",
    "cpsat": r"\CPSAT",
    "cpsat-free": r"\CPSAT{} (free)",
}
FAMILY_TEX = {
    "mknap": "OR-Library knapsack",
    "cb": "Chu and Beasley knapsack",
    "gap": "OR-Library GAP",
    "gapad": "GAP A to D",
}


def family(problem: str) -> str:
    if problem.startswith("cb"):
        return "cb"
    if problem.startswith("gap"):
        return "gapad" if problem[3] in "abcd" else "gap"
    return "mknap"


COLLECT = {
    "validator": validate.validate,
    "stderr_parser": lpstats.parse_stats,
    "keep_solutions": True,
}


def objectives(trace: list[tuple[float, dict]]) -> list[tuple[float, int]]:
    """(time, objective) of every solution of one run, from the collector's trace."""
    return [(time, sol.get("objective")) for time, sol in trace]


def collect_run(run_dir: Path) -> pd.DataFrame:
    """One run set (one configuration), one row per run, with the columns analysis needs."""
    return _annotate(collect.collect(run_dir, **COLLECT))


def _annotate(t: pd.DataFrame) -> pd.DataFrame:
    """Add the columns analysis needs to the collector's table (run_set and limit_s are in it)."""
    t["model_key"] = [
        bench.model_key(m, d) for m, d in zip(t["model"], t["data_file"], strict=True)
    ]
    t["objectives"] = [objectives(trace) for trace in t["trace"]]
    t = t.drop(columns=["trace"])
    insts = [validate.load_instance(validate.instance_file(d)) for d in t["data_file"]]
    t["maximise"] = [i.maximise for i in insts]
    t["known_optimum"] = [i.known_optimum for i in insts]
    t["best_known"] = [i.best_known for i in insts]
    t["improving"] = [
        all(
            (b > a) if mx else (b < a)
            for a, b in zip([o for _, o in objs], [o for _, o in objs][1:], strict=False)
        )
        for objs, mx in zip(t["objectives"], t["maximise"], strict=True)
    ]
    for col in ("lp_calls", "lp_call_s", "lp_s", "lp_iterations", "lp_fixings"):
        if col not in t:
            t[col] = math.nan
    return t


def load(names: list[str]) -> pd.DataFrame:
    parts = [
        collect.collect_tree(bench.RESULTS / name, "*/*/run.json", **COLLECT) for name in names
    ]
    parts = [part for part in parts if not part.empty]
    if not parts:
        return pd.DataFrame()
    t = _annotate(pd.concat(parts, ignore_index=True))
    t["family"] = t["problem"].map(family)
    return t


def checks(t: pd.DataFrame) -> tuple[list[str], list[str]]:
    """(failures, notes)."""
    fails, notes = [], []
    for r in t.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        known = (r.problem, r.model_key, r.configuration) in bench.KNOWN_CRASHES
        if r.outcome == "invalid":
            fails.append(f"{run}: {r.invalid_reason}")
        elif r.outcome in ("error", "missing"):
            if known:
                notes.append(f"{run}: known crash, return code {r.returncode}")
            else:
                fails.append(f"{run}: {r.outcome}, return code {r.returncode}")
        elif known:
            notes.append(f"{run}: known crash did not happen ({r.outcome})")
        if not r.improving:
            fails.append(f"{run}: the objectives do not improve")
        if r.status == "OPTIMAL_SOLUTION" and r.known_optimum and r.objective != r.known_optimum:
            fails.append(f"{run}: proved {r.objective}, published optimum {r.known_optimum}")
        if (
            r.objective is not None
            and not pd.isna(r.objective)
            and not r.known_optimum
            and (r.objective > r.best_known if r.maximise else r.objective < r.best_known)
        ):
            notes.append(f"{run}: {r.objective} improves the best known {r.best_known}")
    optimal = t[t["status"] == "OPTIMAL_SOLUTION"]
    for problem, g in optimal.groupby("problem"):
        if g["objective"].nunique() > 1:
            fails.append(
                f"{problem}: runs prove different optima {sorted(g['objective'].unique())}"
            )
    return fails, notes


def _floored_geomean(xs: pd.Series, floor: float) -> float:
    """The geometric mean of a column, each value floored as common.metrics floors ratios."""
    return metrics.geomean(np.maximum(xs.astype(float), floor))


def _solved(g: pd.DataFrame) -> set[str]:
    return set(g[g["outcome"] == "solved"]["problem"])


def _cell(t: pd.DataFrame, fam: str, config: str, key: str) -> pd.DataFrame:
    return t[(t["family"] == fam) & (t["configuration"] == config) & (t["model_key"] == key)]


def _pick(t: pd.DataFrame, fam: str, config: str, keys: list[str]) -> str | None:
    """The key that solves most instances, then has the lowest mean PAR2 (common.metrics)."""
    g = t[(t["family"] == fam) & (t["configuration"] == config) & t["model_key"].isin(keys)]
    solved = metrics.solved(g["outcome"])
    g = g.assign(solved=solved, par2=metrics.par2(g["time_s"], solved, g["limit_s"]))
    return metrics.best_variant(g, ["model_key"])


def compare(t: pd.DataFrame, fam: str, config: str, a: str, b: str) -> dict | None:
    """Model a against model b in one configuration and family (ratios a / b)."""
    ga, gb = _cell(t, fam, config, a), _cell(t, fam, config, b)
    if ga.empty or gb.empty:
        return None
    common = sorted(set(ga["problem"]) & set(gb["problem"]))
    sa, sb = _solved(ga) & set(common), _solved(gb) & set(common)
    both = sorted(sa & sb)
    ia, ib = ga.set_index("problem"), gb.set_index("problem")

    def ratio(col, mean):
        return mean([ia.loc[p, col] for p in both], [ib.loc[p, col] for p in both])

    return {
        "family": fam,
        "configuration": config,
        "a": a,
        "b": b,
        "instances": len(common),
        "solved_a": len(sa),
        "solved_b": len(sb),
        "both": len(both),
        "time_ratio": ratio("time_s", metrics.time_ratio) if both else math.nan,
        "solve_ratio": ratio("solve_time_s", metrics.time_ratio)
        if both and all(_known(ia, ib, p, "solve_time_s") for p in both)
        else math.nan,
        "effort_ratio": ratio("effort", metrics.effort_ratio)
        if both and all(_known(ia, ib, p, "effort") for p in both)
        else math.nan,
        "faster_a": sum(ia.loc[p, "time_s"] < ib.loc[p, "time_s"] for p in both),
    }


def _known(ia: pd.DataFrame, ib: pd.DataFrame, p: str, col: str) -> bool:
    return not (pd.isna(ia.loc[p, col]) or pd.isna(ib.loc[p, col]))


def _groups(t: pd.DataFrame):
    for fam in FAMILY_ORDER:
        for config in CONFIG_ORDER:
            if not t[(t["family"] == fam) & (t["configuration"] == config)].empty:
                yield fam, config


def best_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for fam, config in _groups(t):
        a, b = _pick(t, fam, config, PLAIN), _pick(t, fam, config, LP)
        if a and b:
            rows.append(compare(t, fam, config, a, b))
    return pd.DataFrame(rows)


def pairs_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = [compare(t, f, c, a, b) for f, c in _groups(t) for a, b in PAIRS]
    return pd.DataFrame([r for r in rows if r])


def effort_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for fam, config in _groups(t):
        cells = {k: _cell(t, fam, config, k) for k in bench.RUN_SETS["main"]}
        present = {k: g for k, g in cells.items() if not g.empty}
        if not present:
            continue
        # The common instances: those every model that solves anything solves.
        solving = [_solved(g) for g in present.values() if _solved(g)]
        everywhere = set.intersection(*solving) if solving else set()
        for k, g in present.items():
            s = g[g["problem"].isin(everywhere)]
            rows.append(
                {
                    "family": fam,
                    "configuration": config,
                    "model": k,
                    "runs": len(g),
                    "solved": len(_solved(g)),
                    "common": len(everywhere),
                    "time": _floored_geomean(s["time_s"], metrics.TIME_FLOOR_S),
                    "nodes": _floored_geomean(s["nodes"], metrics.EFFORT_FLOOR)
                    if s["nodes"].notna().all()
                    else None,
                    "failures": _floored_geomean(s["failures"], metrics.EFFORT_FLOOR)
                    if s["failures"].notna().all()
                    else None,
                }
            )
    return pd.DataFrame(rows)


def ablation_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for fam, config in _groups(t):
        for a, b, what in ABLATIONS:
            r = compare(t, fam, config, a, b)
            if r:
                gb = _cell(t, fam, config, b)
                ga = _cell(t, fam, config, a)
                r |= {
                    "ablation": what,
                    "iterations_per_call_a": _per_call(ga, "lp_iterations"),
                    "iterations_per_call_b": _per_call(gb, "lp_iterations"),
                    "fixings_per_call_a": _per_call(ga, "lp_fixings"),
                    "fixings_per_call_b": _per_call(gb, "lp_fixings"),
                }
                rows.append(r)
    return pd.DataFrame(rows)


def _per_call(g: pd.DataFrame, col: str) -> float:
    calls = g["lp_calls"].sum()
    return g[col].sum() / calls if calls else math.nan


def lpcost_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for fam, config in _groups(t):
        for k in MODEL_ORDER:
            if not bench.MODELS[k].lp:
                continue
            g = _cell(t, fam, config, k)
            g = g[g["lp_calls"].notna()]
            if g.empty:
                continue
            calls = g["lp_calls"].sum()
            solve = g["solve_time_s"].fillna(0).sum()
            rows.append(
                {
                    "family": fam,
                    "configuration": config,
                    "model": k,
                    "runs": len(g),
                    "calls": int(calls),
                    "us_per_call": 1e6 * g["lp_call_s"].sum() / calls if calls else math.nan,
                    "iterations_per_call": _per_call(g, "lp_iterations"),
                    "fixings_per_call": _per_call(g, "lp_fixings"),
                    "share_of_solve": g["lp_call_s"].sum() / solve if solve else math.nan,
                }
            )
    return pd.DataFrame(rows)


# --- LaTeX ---------------------------------------------------------------------------


def _num(x, fmt="{:.2f}") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return fmt.format(x)


def _big(x) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return f"{x:,.0f}".replace(",", r"\,")


def _tabular(spec: str, head: str, body: list[str]) -> str:
    return "\n".join(
        [rf"\begin{{tabular}}{{@{{}}{spec}@{{}}}}", r"\toprule", head + r" \\", r"\midrule"]
        + body
        + [r"\bottomrule", r"\end{tabular}", ""]
    )


def _rows(frame: pd.DataFrame, ncols: int, line) -> list[str]:
    body, last = [], None
    for r in frame.itertuples():
        if r.family != last:
            if last is not None:
                body.append(r"\midrule")
            body.append(rf"\multicolumn{{{ncols}}}{{@{{}}l}}{{\emph{{{FAMILY_TEX[r.family]}}}}} \\")
            last = r.family
        body.append(line(r) + r" \\")
    return body


def compare_tex(frame: pd.DataFrame) -> str:
    """best, pairs and ablation: A against B."""

    def line(r):
        return (
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.a}}} & \\texttt{{{r.b}}} & "
            f"{r.solved_a}/{r.solved_b} of {r.instances} & {r.both} & "
            f"{_num(r.time_ratio)} & {_num(r.solve_ratio)} & {_num(r.effort_ratio, '{:.3g}')} & "
            f"{r.faster_a}/{r.both}"
        )

    head = r"Solver & A & B & Solved A/B & Both & Time A/B & Solve A/B & Effort A/B & A faster"
    return _tabular("lllrrrrrr", head, _rows(frame, 9, line) if not frame.empty else [])


def effort_tex(frame: pd.DataFrame) -> str:
    def line(r):
        return (
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.model}}} & {r.solved}/{r.runs} & "
            f"{r.common} & {_num(r.time)} & {_big(r.nodes)} & {_big(r.failures)}"
        )

    head = r"Solver & Model & Solved & Common & Time (s) & Nodes & Failures"
    return _tabular("llrrrrr", head, _rows(frame, 7, line) if not frame.empty else [])


def lpcost_tex(frame: pd.DataFrame) -> str:
    def line(r):
        return (
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.model}}} & {_big(r.calls)} & "
            f"{_num(r.us_per_call, '{:.0f}')} & {_num(r.iterations_per_call, '{:.1f}')} & "
            f"{_num(r.fixings_per_call, '{:.1f}')} & {_num(r.share_of_solve)}"
        )

    head = (
        r"Solver & Model & Calls & \textmu s/call & Iterations/call & Fixings/call & "
        r"Share of solve"
    )
    return _tabular("llrrrrr", head, _rows(frame, 7, line) if not frame.empty else [])


def tables(t: pd.DataFrame) -> dict[str, tuple[pd.DataFrame, str]]:
    b, p, e, a, c = (
        best_table(t),
        pairs_table(t),
        effort_table(t),
        ablation_table(t),
        lpcost_table(t),
    )
    return {
        "best": (b, compare_tex(b)),
        "pairs": (p, compare_tex(p)),
        "effort": (e, effort_tex(e)),
        "ablation": (a, compare_tex(a)),
        "lpcost": (c, lpcost_tex(c)),
    }


SUMMARY_HEADINGS = {
    "best": "Best plain (A) against best blackbox (B) per solver",
    "pairs": "Like-for-like pairs",
    "effort": "Nodes and failures with times, on the common instances",
    "ablation": "Ablations: A is lp (reduced-cost fixing, warm start)",
    "lpcost": "Per-call cost of the blackbox",
}


def write_report(t: pd.DataFrame, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    parts = []
    for name, (frame, tex) in tables(t).items():
        (out / f"{name}.tex").write_text(tex)
        frame.to_csv(out / f"{name}.csv", index=False)
        parts.append(f"\\paragraph{{{SUMMARY_HEADINGS[name]}.}}\n\n\\smallskip\n{tex}")
    (out / "summary.tex").write_text("\n\\medskip\n".join(parts))
    cols = [
        "problem",
        "family",
        "configuration",
        "model_key",
        "run_set",
        "outcome",
        "objective",
        "known_optimum",
        "time_s",
        "flat_time_s",
        "solve_time_s",
        "nodes",
        "failures",
        "lp_calls",
        "lp_call_s",
        "peak_rss_mb",
    ]
    t[cols].sort_values(["problem", "configuration", "model_key"]).to_csv(
        out / "runs.csv", index=False
    )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--name", action="append", required=True, help="a run under results/ (repeatable)"
    )
    p.add_argument("--report", type=Path, help="write the LaTeX tables and CSVs here")
    args = p.parse_args()

    t = load(args.name)
    if t.empty:
        raise SystemExit(f"no runs under {bench.RESULTS} for {args.name}")
    fails, notes = checks(t)
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    outcomes = t.groupby("outcome").size().to_dict()
    print(f"{len(t)} runs {outcomes}, {t['problem'].nunique()} instances")
    for name, (frame, _) in tables(t).items():
        print(f"\n== {name}")
        print(frame.to_string(index=False, float_format=lambda x: f"{x:.3g}"))
    for line in notes:
        print(f"note: {line}")
    if args.report:
        write_report(t, args.report)
        print(f"\nwrote {args.report}")
    for line in fails:
        print(f"FAIL {line}", file=sys.stderr)
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()
