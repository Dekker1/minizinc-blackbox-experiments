#!/usr/bin/env python3
"""Analyse the planning and scheduling runs.

    uv run python planning-scheduling/analysis.py --name prelim
    uv run python planning-scheduling/analysis.py --name final --report planning-scheduling/report/data
    uv run python planning-scheduling/analysis.py --tex planning-scheduling/report/final

Reads only raw results: the run sets under results/<name>/<run set>/,
through the collector, with validate.py on every solution and the
blackbox's counters parsed from each run's stderr, and the reference
answers of reference.py in results/reference.csv. A configuration is
compared only with itself. Wall time is mzn-bench's, compilation included.
Flattening time and solve time are MiniZinc's statistics and are reported
separately, since the blackbox model takes longer to flatten. Nodes and
failures are reported as each solver gives them; effort is nodes for
Gecode and Chuffed and failures for Huub and CP-SAT.

Instances are grouped by size: the name without its number, so e35j7m1 to
e35j7m5 form `e35j7`.

The tables (each as .csv, all but `instances` also as .tex, and those in
summary.tex):

- `best`: per size and configuration, the best plain model (plain or
  rootcut) against the best blackbox model (lp or lp-rootcut), each chosen
  by common.metrics.best_variant: instances proved, then mean PAR2;
- `pairs`: the like-for-like pairs, plain against lp and rootcut against
  lp-rootcut;
- `ablation`: lp against lp-bound (reduced-cost fixing against the bound
  alone) and against lp-cold (warm against cold start).

These three compare a model A with a model B: instances proved by each and
by both; the geometric means over the instances both prove of the ratios
A/B of wall time, solve time, nodes and failures; the median flattening
time of each; and, over every instance, how often each ends better: a
lower final cost, or the same cost with a proof (the cost at timeout).

- `effort`: per size, configuration and model, the instances proved and
  the geometric means of wall time, solve time, flattening time, nodes and
  failures over the common instances: those that every main model proving
  at least one instance proves in that configuration;
- `instances`: per instance and configuration, every model's final cost
  (with * when proved), solve time, nodes, failures and flattening time;
- `lpcost`: per size, configuration and blackbox model, the blackbox calls,
  the time per call, the simplex iterations and fixings per call, and the
  share of solve time spent in the blackbox.

The checks, which fail the analysis: every solution validates and is no
cheaper than a reference optimum, the costs of each run decrease, a proved
optimum equals the reference MIP's where there is one, an unsatisfiable
answer comes only for an instance the reference finds infeasible, no two
runs prove different answers, and no run fails other than the known
crashes in bench.KNOWN_CRASHES, which are listed.

`--tex DIR` writes the .tex tables again from the .csv tables in DIR, without
reading the raw results.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bench
import lpstats
import reference
import validate

from common import collect, metrics

CONFIG_ORDER = list(bench.SETTINGS)
MODEL_ORDER = list(bench.MODELS)
PLAIN = ["plain", "rootcut"]
LP = ["lp", "lp-rootcut"]
PAIRS = [("plain", "lp"), ("rootcut", "lp-rootcut")]
ABLATIONS = [("lp", "lp-bound", "bound only"), ("lp", "lp-cold", "cold start")]
CLASS_ORDER = ["c", "de", "df", "e"]
SIZE = re.compile(r"^(c|de|df|e)(\d+)j(\d+)m\d+$")


def size(problem: str) -> str:
    """The instance's size class: e35j7m3 -> e35j7."""
    m = SIZE.match(problem)
    return f"{m.group(1)}{m.group(2)}j{m.group(3)}" if m else problem


def size_key(s: str):
    m = re.match(r"^(c|de|df|e)(\d+)j(\d+)$", s)
    return (CLASS_ORDER.index(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (9, 0, 0)


def _collect_options(optima: dict[str, int]) -> dict:
    return {
        "validator": validate.validator(optima),
        "stderr_parser": lpstats.parse_stats,
        "keep_solutions": True,
    }


def objectives(trace: list[tuple[float, dict]]) -> list[tuple[float, int]]:
    """(time, objective) of every solution of one run, from the collector's trace."""
    return [(time, sol.get("objective")) for time, sol in trace]


def collect_run(run_dir: Path, optima: dict[str, int]) -> pd.DataFrame:
    """One run set (one configuration), one row per run, with the columns analysis needs."""
    return _annotate(collect.collect(run_dir, **_collect_options(optima)))


def _annotate(t: pd.DataFrame) -> pd.DataFrame:
    """Add the columns analysis needs to the collector's table (run_set and limit_s are in it)."""
    t["model_key"] = [
        bench.model_key(m, d) for m, d in zip(t["model"], t["data_file"], strict=True)
    ]
    t["objectives"] = [objectives(trace) for trace in t["trace"]]
    t = t.drop(columns=["trace"])
    t["improving"] = [
        all(b < a for a, b in zip([o for _, o in objs], [o for _, o in objs][1:], strict=False))
        for objs in t["objectives"]
    ]
    for col in ("lp_calls", "lp_call_s", "lp_s", "lp_iterations", "lp_fixings"):
        if col not in t:
            t[col] = math.nan
    return t


def load(names: list[str], optima: dict[str, int]) -> pd.DataFrame:
    options = _collect_options(optima)
    parts = [
        collect.collect_tree(bench.RESULTS / name, "*/*/run.json", **options) for name in names
    ]
    parts = [part for part in parts if not part.empty]
    if not parts:
        return pd.DataFrame()
    t = _annotate(pd.concat(parts, ignore_index=True))
    t["size"] = t["problem"].map(size)
    return t


def _answer(r) -> str | None:
    """What a run proved: the optimum, 'unsat', or None."""
    if r.status == "UNSATISFIABLE":
        return "unsat"
    if r.status == "OPTIMAL_SOLUTION":
        return str(int(r.objective))
    return None


def checks(t: pd.DataFrame, ref: dict[str, dict]) -> tuple[list[str], list[str]]:
    """(failures, notes). ref is reference.load()."""
    fails, notes = [], []
    for r in t.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}"
        known = (r.problem, r.model_key, r.configuration) in bench.KNOWN_CRASHES
        expected = ref.get(r.problem, {})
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
            fails.append(f"{run}: the costs do not decrease")
        if r.status == "UNSATISFIABLE" and expected.get("status") != "infeasible":
            fails.append(
                f"{run}: unsatisfiable, but the reference MIP says "
                f"{expected.get('status', 'nothing (no reference)')}"
            )
        if r.status == "OPTIMAL_SOLUTION":
            if expected.get("status") == "infeasible":
                fails.append(f"{run}: proved {r.objective}, but the reference is infeasible")
            elif expected.get("status") == "optimal" and r.objective != expected["objective"]:
                fails.append(
                    f"{run}: proved {r.objective}, reference optimum {expected['objective']}"
                )
    for problem, g in t.groupby("problem"):
        answers = sorted({a for a in (_answer(r) for r in g.itertuples()) if a is not None})
        if len(answers) > 1:
            fails.append(f"{problem}: runs prove different answers {answers}")
        elif answers and problem not in ref:
            notes.append(f"{problem}: proved {answers[0]} with no reference answer")
    return fails, notes


def _floored_geomean(xs: pd.Series, floor: float) -> float:
    """The geometric mean of a column, each value floored as common.metrics floors ratios."""
    return metrics.geomean(np.maximum(xs.astype(float), floor))


def _solved(g: pd.DataFrame) -> set[str]:
    return set(g[g["outcome"] == "solved"]["problem"])


def _cell(t: pd.DataFrame, group: str, config: str, key: str) -> pd.DataFrame:
    return t[(t["size"] == group) & (t["configuration"] == config) & (t["model_key"] == key)]


def _pick(t: pd.DataFrame, group: str, config: str, keys: list[str]) -> str | None:
    """The key that proves most instances, then has the lowest mean PAR2 (common.metrics)."""
    g = t[(t["size"] == group) & (t["configuration"] == config) & t["model_key"].isin(keys)]
    solved = metrics.solved(g["outcome"])
    g = g.assign(solved=solved, par2=metrics.par2(g["time_s"], solved, g["limit_s"]))
    return metrics.best_variant(g, ["model_key"])


def _ends(r) -> tuple[int, float]:
    """How a run ended, smaller is better: the final cost, then 0 if proved and 1 if not.

    No solution counts as an infinite cost; a proof of unsatisfiability as minus infinity.
    """
    proved = r.outcome == "solved"
    cost = r.objective if r.objective is not None and not pd.isna(r.objective) else math.inf
    if r.status == "UNSATISFIABLE" and proved:
        cost = -math.inf
    return cost, 0 if proved else 1


def compare(t: pd.DataFrame, group: str, config: str, a: str, b: str) -> dict | None:
    """Model a against model b in one configuration and size (ratios a / b)."""
    ga, gb = _cell(t, group, config, a), _cell(t, group, config, b)
    if ga.empty or gb.empty:
        return None
    common = sorted(set(ga["problem"]) & set(gb["problem"]))
    sa, sb = _solved(ga) & set(common), _solved(gb) & set(common)
    both = sorted(sa & sb)
    ia, ib = ga.set_index("problem"), gb.set_index("problem")

    def ratio(col, mean):
        if not both or any(pd.isna(ia.loc[p, col]) or pd.isna(ib.loc[p, col]) for p in both):
            return math.nan
        return mean([ia.loc[p, col] for p in both], [ib.loc[p, col] for p in both])

    ends = [(_ends(next(ia.loc[[p]].itertuples())), _ends(next(ib.loc[[p]].itertuples())))
            for p in common]  # fmt: skip
    return {
        "size": group,
        "configuration": config,
        "a": a,
        "b": b,
        "instances": len(common),
        "solved_a": len(sa),
        "solved_b": len(sb),
        "both": len(both),
        "wall_ratio": ratio("time_s", metrics.time_ratio),
        "solve_ratio": ratio("solve_time_s", metrics.time_ratio),
        "nodes_ratio": ratio("nodes", metrics.effort_ratio),
        "failures_ratio": ratio("failures", metrics.effort_ratio),
        "flat_a": ga["flat_time_s"].median(),
        "flat_b": gb["flat_time_s"].median(),
        "better_a": sum(ea < eb for ea, eb in ends),
        "better_b": sum(eb < ea for ea, eb in ends),
    }


def _groups(t: pd.DataFrame):
    for group in sorted(t["size"].unique(), key=size_key):
        for config in CONFIG_ORDER:
            if not t[(t["size"] == group) & (t["configuration"] == config)].empty:
                yield group, config


def best_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, config in _groups(t):
        a, b = _pick(t, group, config, PLAIN), _pick(t, group, config, LP)
        if a and b:
            rows.append(compare(t, group, config, a, b))
    return pd.DataFrame(rows)


def pairs_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = [compare(t, g, c, a, b) for g, c in _groups(t) for a, b in PAIRS]
    return pd.DataFrame([r for r in rows if r])


def ablation_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, config in _groups(t):
        for a, b, what in ABLATIONS:
            r = compare(t, group, config, a, b)
            if r:
                ga, gb = _cell(t, group, config, a), _cell(t, group, config, b)
                r |= {
                    "ablation": what,
                    "iterations_per_call_a": _per_call(ga, "lp_iterations"),
                    "iterations_per_call_b": _per_call(gb, "lp_iterations"),
                    "fixings_per_call_a": _per_call(ga, "lp_fixings"),
                    "fixings_per_call_b": _per_call(gb, "lp_fixings"),
                }
                rows.append(r)
    return pd.DataFrame(rows)


def effort_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, config in _groups(t):
        cells = {k: _cell(t, group, config, k) for k in bench.RUN_SETS["main"]}
        present = {k: g for k, g in cells.items() if not g.empty}
        if not present:
            continue
        # The common instances: those every model that proves anything proves.
        solving = [_solved(g) for g in present.values() if _solved(g)]
        everywhere = set.intersection(*solving) if solving else set()
        for k, g in present.items():
            s = g[g["problem"].isin(everywhere)]
            rows.append(
                {
                    "size": group,
                    "configuration": config,
                    "model": k,
                    "runs": len(g),
                    "solved": len(_solved(g)),
                    "common": len(everywhere),
                    "wall": _floored_geomean(s["time_s"], metrics.TIME_FLOOR_S),
                    "solve": _floored_geomean(s["solve_time_s"], metrics.TIME_FLOOR_S),
                    "flat": _floored_geomean(s["flat_time_s"], metrics.TIME_FLOOR_S),
                    "nodes": _floored_geomean(s["nodes"], metrics.EFFORT_FLOOR)
                    if s["nodes"].notna().all()
                    else None,
                    "failures": _floored_geomean(s["failures"], metrics.EFFORT_FLOOR)
                    if s["failures"].notna().all()
                    else None,
                }
            )
    return pd.DataFrame(rows)


def instances_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (problem, config), g in t.groupby(["problem", "configuration"]):
        row = {"size": size(problem), "problem": problem, "configuration": config}
        for r in g.itertuples():
            k = r.model_key
            cost = "none" if r.objective is None or pd.isna(r.objective) else f"{int(r.objective)}"
            if r.status == "UNSATISFIABLE":
                cost = "unsat"
            row[f"{k}_cost"] = cost + ("*" if r.outcome == "solved" else "")
            row[f"{k}_solve_s"] = r.solve_time_s
            row[f"{k}_nodes"] = r.nodes
            row[f"{k}_failures"] = r.failures
            row[f"{k}_flat_s"] = r.flat_time_s
        rows.append(row)
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows)
    out["_s"] = out["size"].map(size_key)
    out["_c"] = out["configuration"].map(CONFIG_ORDER.index)
    return out.sort_values(["_s", "problem", "_c"]).drop(columns=["_s", "_c"])


def _per_call(g: pd.DataFrame, col: str) -> float:
    calls = g["lp_calls"].sum()
    return g[col].sum() / calls if calls else math.nan


def lpcost_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, config in _groups(t):
        for k in MODEL_ORDER:
            if not bench.MODELS[k].lp:
                continue
            g = _cell(t, group, config, k)
            g = g[g["lp_calls"].notna()]
            if g.empty:
                continue
            calls = g["lp_calls"].sum()
            solve = g["solve_time_s"].fillna(0).sum()
            rows.append(
                {
                    "size": group,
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


def tables(t: pd.DataFrame) -> dict[str, pd.DataFrame]:
    return {
        "best": best_table(t),
        "pairs": pairs_table(t),
        "ablation": ablation_table(t),
        "effort": effort_table(t),
        "instances": instances_table(t),
        "lpcost": lpcost_table(t),
    }


# --- LaTeX ---------------------------------------------------------------------------

CONFIG_TEX = {
    "gecode": r"\Gecode",
    "chuffed": r"\Chuffed",
    "chuffed-free": r"\Chuffed{} (free)",
    "huub": r"\Huub",
    "huub-free": r"\Huub{} (free)",
    "cpsat": r"\CPSAT",
    "cpsat-free": r"\CPSAT{} (free)",
}


def _missing(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def _num(x, fmt="{:.2f}") -> str:
    return "--" if _missing(x) else fmt.format(x)


def _big(x) -> str:
    return "--" if _missing(x) else f"{x:,.0f}".replace(",", r"\,")


def _tabular(spec: str, head: str, body: list[str]) -> str:
    return "\n".join(
        [rf"\begin{{tabular}}{{@{{}}{spec}@{{}}}}", r"\toprule", head + r" \\", r"\midrule"]
        + body
        + [r"\bottomrule", r"\end{tabular}", ""]
    )


def _rows(frame: pd.DataFrame, ncols: int, line) -> list[str]:
    """One block of rows per instance size, under the size's name."""
    body, last = [], None
    for r in frame.itertuples():
        if r.size != last:
            if last is not None:
                body.append(r"\midrule")
            body.append(rf"\multicolumn{{{ncols}}}{{@{{}}l}}{{\texttt{{{r.size}}}}} \\")
            last = r.size
        body.append(line(r) + r" \\")
    return body


def _effort_ratio(r) -> float:
    """Nodes for Gecode and Chuffed, failures for Huub and CP-SAT."""
    return r.nodes_ratio if r.configuration.startswith(("gecode", "chuffed")) else r.failures_ratio


def compare_tex(frame: pd.DataFrame) -> str:
    """best and pairs: A against B."""

    def line(r):
        return (
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.a}}} & \\texttt{{{r.b}}} & "
            f"{r.solved_a}/{r.solved_b} of {r.instances} & {r.both} & "
            f"{_num(r.wall_ratio)} & {_num(r.solve_ratio)} & {_num(_effort_ratio(r), '{:.3g}')} & "
            f"{r.better_a}/{r.better_b}"
        )

    head = (
        r"Solver & A & B & Proved A/B & Both & Time A/B & Solve A/B & Effort A/B & "
        r"Better A/B"
    )
    return _tabular("lllrrrrrr", head, _rows(frame, 9, line) if not frame.empty else [])


def ablation_tex(frame: pd.DataFrame) -> str:
    def line(r):
        return (
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.b}}} & "
            f"{r.solved_a}/{r.solved_b} of {r.instances} & {r.both} & "
            f"{_num(r.wall_ratio)} & {_num(_effort_ratio(r), '{:.3g}')} & "
            f"{_num(r.iterations_per_call_a, '{:.1f}')}/{_num(r.iterations_per_call_b, '{:.1f}')} & "
            f"{_num(r.fixings_per_call_a, '{:.1f}')}/{_num(r.fixings_per_call_b, '{:.1f}')}"
        )

    head = (
        r"Solver & B & Proved A/B & Both & Time A/B & Effort A/B & Iterations/call & "
        r"Fixings/call"
    )
    return _tabular("llrrrrrr", head, _rows(frame, 8, line) if not frame.empty else [])


def effort_tex(frame: pd.DataFrame) -> str:
    def line(r):
        return (
            f"{CONFIG_TEX[r.configuration]} & \\texttt{{{r.model}}} & {r.solved}/{r.runs} & "
            f"{r.common} & {_num(r.wall)} & {_num(r.solve)} & {_num(r.flat)} & "
            f"{_big(r.nodes)} & {_big(r.failures)}"
        )

    head = (
        r"Solver & Model & Proved & Common & Time (s) & Solve (s) & Flatten (s) & Nodes & "
        r"Failures"
    )
    return _tabular("llrrrrrrr", head, _rows(frame, 9, line) if not frame.empty else [])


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


TEX = {"best": compare_tex, "pairs": compare_tex, "ablation": ablation_tex,
       "effort": effort_tex, "lpcost": lpcost_tex}  # fmt: skip
SUMMARY_HEADINGS = {
    "best": "Best plain (A) against best blackbox (B) per solver",
    "pairs": "Like-for-like pairs",
    "ablation": "The \\texttt{lp} blackbox (A) against its ablations (B)",
    "effort": "Times, nodes and failures on the common instances",
    "lpcost": "Per-call cost of the blackbox",
}


def write_tex(frames: dict[str, pd.DataFrame], out: Path) -> None:
    """Each table in TEX as <name>.tex, and the ones with rows in summary.tex."""
    parts = []
    for name, to_tex in TEX.items():
        frame = frames[name]
        tex = to_tex(frame)
        (out / f"{name}.tex").write_text(tex)
        if not frame.empty:
            parts.append(f"\\paragraph{{{SUMMARY_HEADINGS[name]}.}}\n\n\\smallskip\n{tex}")
    (out / "summary.tex").write_text("\n\\medskip\n".join(parts))


def read_tables(out: Path) -> dict[str, pd.DataFrame]:
    """The .csv tables that write_report wrote to out."""
    frames = {}
    for name in TEX:
        try:
            frames[name] = pd.read_csv(out / f"{name}.csv")
        except pd.errors.EmptyDataError:  # an empty table is written as an empty file
            frames[name] = pd.DataFrame()
    return frames


RUN_COLUMNS = [
    "problem", "size", "configuration", "model_key", "run_set", "status", "outcome",
    "objective", "time_s", "flat_time_s", "solve_time_s", "nodes", "failures", "lp_calls",
    "lp_call_s", "peak_rss_mb",
]  # fmt: skip


def write_report(t: pd.DataFrame, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    frames = tables(t)
    for name, frame in frames.items():
        frame.to_csv(out / f"{name}.csv", index=False)
    write_tex(frames, out)
    t[RUN_COLUMNS].sort_values(["problem", "configuration", "model_key"]).to_csv(
        out / "runs.csv", index=False
    )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--name", action="append", help="a run under results/ (repeatable)")
    p.add_argument("--reference", type=Path, default=reference.OUT, help="reference.py's answers")
    p.add_argument("--report", type=Path, help="write the CSV and LaTeX tables here")
    p.add_argument("--tex", type=Path, help="write the LaTeX tables from the CSV tables here")
    args = p.parse_args()
    if args.tex:
        write_tex(read_tables(args.tex), args.tex)
        print(f"wrote the LaTeX tables in {args.tex}")
        return
    if not args.name:
        p.error("--name is required, unless --tex is given")

    ref = reference.load(args.reference)
    t = load(args.name, reference.optima(args.reference))
    if t.empty:
        raise SystemExit(f"no runs under {bench.RESULTS} for {args.name}")
    fails, notes = checks(t, ref)
    pd.set_option("display.width", 240)
    pd.set_option("display.max_columns", 40)
    outcomes = t.groupby("outcome").size().to_dict()
    print(f"{len(t)} runs {outcomes}, {t['problem'].nunique()} instances")
    for name, frame in tables(t).items():
        if name == "instances":
            continue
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
