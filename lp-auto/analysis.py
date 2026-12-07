#!/usr/bin/env python3
"""Analyse the model-family runs of the automatic LP relaxation (bench.py).

    uv run python lp-auto/analysis.py --name prelim
    uv run python lp-auto/analysis.py --name prelim --report lp-auto/report/data
    uv run python lp-auto/analysis.py --name final-auto --import final --report lp-auto/report/data

Reads only raw results, under results/<name>/<family>/<configuration>/, through
the collector. Every solution goes through its family's own validator
(../lp-relaxation/validate.py, ../planning-scheduling/validate.py), and each
run's LP counters come from its stderr (either library's line: lp_bb for the
hand-written LP, lp_relax for the automatic one) and its compile statistics
(lpRelax*) from the run's statistics. A solver setting is compared only with
itself. Times are mzn-bench's wall time, compilation included, so the side
compilation counts against the automatic LP.

With --import, the source experiments' own runs of the same instances and
settings join the tables (their final grids have rootcut and the hand-written
LP; lp-relaxation's with the root cut, the key handcut), so the final grid
runs only the automatic side.

Groups: lp-relaxation's families (`mknap`, `cb`, `gap`, `gapad`) and `ps`
(planning and scheduling).

The tables (as .csv with --report; solved, best and pairs also as .tex):

- `solved`: per group and setting, the instances and how many each model key
  solves. summary.tex, which the common report includes, is this table as a
  bare tabular over plain, rootcut, hand, auto and matched, where auto is the
  automatic key the final grid runs (autoadapt, relaxadapt on planning and
  scheduling) where present;
- `best`: per group and setting, the best plain model (plain or rootcut)
  against the best automatic one (auto, autoadapt, relax or relaxadapt), each
  chosen by
  common.metrics.best_variant: instances solved, then mean PAR2;
- `pairs`: auto against plain (only the LP differs), auto against rootcut
  (the strongest plain model), auto against hand (the automatic LP against
  the hand-written one), autoadapt against auto (the back-off), relax against
  auto (the relaxation library), relaxadapt against relax, matched against
  hand (the same rows, so what the automatic path costs), and the final grid's
  automatic keys against rootcut and the hand-written LP (handcut for
  lp-relaxation, hand for planning and scheduling);
- `compile`: per group, setting and key, the instances, those whose LP was
  added (the rest exceeded a limit of the pass), and over those the LP's size,
  the share of runs whose propagator does reduced-cost fixing, the side
  compilation's time, and the time before search (wall time less solve
  time), as medians. With more than max-rcf-links links (1000) the automatic
  propagator only bounds the objective, since its reason blueprint grows with
  the square of the links; on the largest GAP instances `auto` against `hand`
  is then a bound against reduced-cost fixing;
- `lpcost`: per group, setting and LP key, the propagator's calls, the time
  per call, the simplex iterations and fixings per call, and the share of
  solve time spent in the LP.

The ratios of a pair are a / b: time with compilation, solve time, and
effort (nodes for Gecode and Chuffed, failures for Huub and CP-SAT), as
geometric means over the instances both solve.

The checks, which fail the analysis: every solution validates, the
objectives of each run improve, a proved optimum equals the published one
where there is one, no two runs of an instance prove different optima, no
run fails, every automatic run reports its lpRelaxStatus, and every run
comes from the current compiler build.
"""

from __future__ import annotations

import argparse
import importlib.util
import itertools
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from ruamel.yaml import YAML

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from common import collect, metrics


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# By path: the challenge harness has a bench.py too.
bench = _load(HERE / "bench.py", "lp_auto_bench")
lp_validate = _load(ROOT / "lp-relaxation" / "validate.py", "lp_relaxation_validate")
ps_validate = _load(ROOT / "planning-scheduling" / "validate.py", "planning_scheduling_validate")
PS_REFERENCE = ROOT / "planning-scheduling" / "results" / "reference.csv"

SETTING_ORDER = bench.SETTINGS
# handcut: lp-relaxation's hand-written LP with the root cut, its final grid's
# blackbox model, which only --import brings in.
KEY_ORDER = [*bench.KEYS, "handcut"]
SOURCES = {
    "lp-relaxation": ROOT / "lp-relaxation",
    "planning-scheduling": ROOT / "planning-scheduling",
}
GROUP_ORDER = ["mknap", "cb", "gap", "gapad", "ps"]
PLAIN = ["plain", "rootcut"]
AUTO = ["auto", "autoadapt", "relax", "relaxadapt"]
LP_KEYS = ["hand", "handcut", "auto", "autoadapt", "relax", "relaxadapt", "matched"]
# A pair is left out wherever either key has no runs.
PAIRS = [
    ("auto", "plain"),
    ("auto", "rootcut"),
    ("auto", "hand"),
    ("autoadapt", "auto"),
    ("relax", "auto"),
    ("relaxadapt", "relax"),
    ("matched", "hand"),
    # the final grid's automatic keys against its rootcut and hand-written LP
    ("autoadapt", "rootcut"),
    ("autoadapt", "handcut"),
    ("relaxadapt", "rootcut"),
    ("relaxadapt", "hand"),
]
LP_LINE = re.compile(r"^lp_(?:bb|relax) calls=.*$", re.MULTILINE)
LP_FIELD = re.compile(r"(\w+)=([0-9.]+)")
COMPILE_STATS = {
    "lpRelaxStatus": "lp_status_run",
    "lpRelaxRows": "lp_rows",
    "lpRelaxColumns": "lp_columns",
    "lpRelaxLinks": "lp_links",
    "lpRelaxTime": "lp_side_s",
    "lpRelaxRcf": "lp_rcf",
}
_yaml = YAML(typ="safe")


def parse_stats(stderr: str | None) -> dict:
    """The LP counters of a run's stderr, from either library, as lp_* columns."""
    lines = LP_LINE.findall(stderr or "")
    if not lines:
        return {}
    out = {}
    for k, v in LP_FIELD.findall(lines[-1].split(" ", 1)[1]):
        out[k if k.startswith("lp_") else f"lp_{k}"] = float(v) if "." in v else int(v)
    return out


def ps_optima(path: Path) -> dict[str, int]:
    """planning-scheduling's reference optima (reference.py), if computed on this machine."""
    if not path.exists():
        return {}
    t = pd.read_csv(path)
    proved = t[t["status"] == "optimal"]
    return {r.instance: int(r.objective) for r in proved.itertuples()}


def group_of(family: str, problem: str) -> str:
    if family == "planning-scheduling":
        return "ps"
    if problem.startswith("cb"):
        return "cb"
    if problem.startswith("gap"):
        return "gapad" if problem[3] in "abcd" else "gap"
    return "mknap"


def imported_key(family: str, configuration: str, model_field: str, data_field: str) -> str | None:
    """The key of a source experiment's run: its model key's KEYS key, handcut, or None."""
    source = bench.FAMILIES[family].model_key(model_field, data_field)
    for key in bench.PLAIN_KEYS:
        if bench.KEYS[key].source[family] == source:
            return key
    return "handcut" if (family, source) == ("lp-relaxation", "lp") else None


def collect_run(
    run_dir: Path, family: str, optima: dict[str, int], imported: bool = False
) -> pd.DataFrame:
    """One mzn-bench run, one row per (instance, configuration), with the analysis columns.

    imported: a run of the source experiment itself (its final grid), whose setting is
    its configuration and whose keys come from imported_key.
    """
    validator = lp_validate.validate if family == "lp-relaxation" else ps_validate.validator(optima)
    t = collect.collect(
        run_dir, validator=validator, stderr_parser=parse_stats, keep_solutions=True
    )
    record = json.loads((run_dir / "run.json").read_text())
    t["family"] = family
    t["setting"] = t["configuration"] if imported else record["setting"]
    t["compiler"] = record.get("compiler")
    t["imported"] = imported
    key_of = imported_key if imported else bench.key_of
    t["key"] = [
        key_of(family, c, m, d)
        for c, m, d in zip(t["configuration"], t["model"], t["data_file"], strict=True)
    ]
    t = t[t["key"].notna()].reset_index(drop=True)
    if t.empty:
        return t
    t["group"] = [group_of(family, p) for p in t["problem"]]
    extra = {col: [] for col in COMPILE_STATS.values()}
    for r in t.itertuples():
        path = run_dir / f"{r.row}_{r.configuration}_stats.yml"
        stats = (_yaml.load(path.read_text()) or {}) if path.exists() else {}
        for stat, col in COMPILE_STATS.items():
            extra[col].append(stats.get(stat))
    for col, values in extra.items():
        t[col] = values
    objs = [[sol.get("objective") for _, sol in trace] for trace in t["trace"]]
    t["improving"] = [
        all((b > a) if m == "maximize" else (b < a) for a, b in itertools.pairwise(o))
        for o, m in zip(objs, t["method"], strict=True)
    ]
    t = t.drop(columns=["trace"])
    if family == "lp-relaxation":
        insts = [lp_validate.load_instance(lp_validate.instance_file(d)) for d in t["data_file"]]
        t["known_optimum"] = [i.known_optimum for i in insts]
    else:
        t["known_optimum"] = [optima.get(p) for p in t["problem"]]
    for col in ("lp_calls", "lp_call_s", "lp_s", "lp_iterations", "lp_fixings"):
        if col not in t:
            t[col] = math.nan
    return t


def load(
    names: list[str], reference: Path = PS_REFERENCE, imports: list[str] | None = None
) -> pd.DataFrame:
    """lp-auto's runs, then the source experiments' runs of the same instances and settings.

    imports: run names under each source experiment's results/ (its final grid, whose
    main run set has a directory per setting); only the (instance, setting) pairs that
    lp-auto's own runs have are kept, so each table compares the same instances.
    """
    optima = ps_optima(reference)
    parts = []
    for name in names:
        for family in bench.FAMILIES:
            for record in sorted((bench.RESULTS / name / family).glob("*/run.json")):
                parts.append(collect_run(record.parent, family, optima))
    parts = [part for part in parts if not part.empty]
    if not parts:
        return pd.DataFrame()
    own = pd.concat(parts, ignore_index=True)
    cells = set(zip(own["family"], own["problem"], own["setting"], strict=True))
    for name in imports or []:
        found = False
        for family, directory in SOURCES.items():
            for record in sorted((directory / "results" / name / "main").glob("*/run.json")):
                found = True
                t = collect_run(record.parent, family, optima, imported=True)
                if t.empty:
                    continue
                keep = [
                    (family, p, s) in cells for p, s in zip(t["problem"], t["setting"], strict=True)
                ]
                parts.append(t[keep])
        if not found:
            raise SystemExit(
                f"no runs named {name} under {' or '.join(map(str, SOURCES.values()))}"
            )
    return pd.concat([part for part in parts if not part.empty], ignore_index=True)


def checks(t: pd.DataFrame, compiler: str) -> list[str]:
    """The failures (empty when the runs are sound)."""
    fails = []
    for r in t.itertuples():
        run = f"{r.family}/{r.problem}/{r.key}/{r.configuration}"
        if r.outcome == "invalid":
            fails.append(f"{run}: {r.invalid_reason}")
        elif r.outcome in ("error", "missing"):
            fails.append(f"{run}: {r.outcome}, return code {r.returncode}")
            continue  # nothing else of the run to check
        if not r.improving:
            fails.append(f"{run}: the objectives do not improve")
        known = r.known_optimum
        if r.status == "OPTIMAL_SOLUTION" and known and not pd.isna(known) and r.objective != known:
            fails.append(f"{run}: proved {r.objective}, known optimum {known}")
        # A status the pass reports (too-large, ...) is the automatic path giving up, a
        # result the compile table shows; no status at all means the compilation broke.
        if r.key in bench.AUTO_KEYS and r.outcome != "memout" and not r.lp_status_run:
            fails.append(f"{run}: no lpRelaxStatus")
    for c in sorted(set(t["compiler"].dropna()) - {compiler}):
        n = int((t["compiler"] == c).sum())
        fails.append(f"{n} runs come from compiler build {c}, not the current {compiler}")
    optimal = t[t["status"] == "OPTIMAL_SOLUTION"]
    for (family, problem), g in optimal.groupby(["family", "problem"]):
        if g["objective"].nunique() > 1:
            fails.append(
                f"{family}/{problem}: runs prove different optima {sorted(g['objective'].unique())}"
            )
    return fails


def _solved(g: pd.DataFrame) -> set[str]:
    return set(g[g["outcome"] == "solved"]["problem"])


def _cell(t: pd.DataFrame, group: str, setting: str, key: str) -> pd.DataFrame:
    return t[(t["group"] == group) & (t["setting"] == setting) & (t["key"] == key)]


def _pick(t: pd.DataFrame, group: str, setting: str, keys: list[str]) -> str | None:
    """The key that solves most instances, then has the lowest mean PAR2 (common.metrics)."""
    g = t[(t["group"] == group) & (t["setting"] == setting) & t["key"].isin(keys)]
    if g.empty:
        return None
    solved = metrics.solved(g["outcome"])
    g = g.assign(solved=solved, par2=metrics.par2(g["time_s"], solved, g["limit_s"]))
    return metrics.best_variant(g, ["key"])


def _known(ia: pd.DataFrame, ib: pd.DataFrame, p: str, col: str) -> bool:
    return not (pd.isna(ia.loc[p, col]) or pd.isna(ib.loc[p, col]))


def compare(t: pd.DataFrame, group: str, setting: str, a: str, b: str) -> dict | None:
    """Key a against key b in one group and setting (ratios a / b)."""
    ga, gb = _cell(t, group, setting, a), _cell(t, group, setting, b)
    if ga.empty or gb.empty:
        return None
    common = sorted(set(ga["problem"]) & set(gb["problem"]))
    sa, sb = _solved(ga) & set(common), _solved(gb) & set(common)
    both = sorted(sa & sb)
    ia, ib = ga.set_index("problem"), gb.set_index("problem")

    def ratio(col, mean):
        if not both or not all(_known(ia, ib, p, col) for p in both):
            return math.nan
        return mean([ia.loc[p, col] for p in both], [ib.loc[p, col] for p in both])

    return {
        "group": group,
        "setting": setting,
        "a": a,
        "b": b,
        "instances": len(common),
        "solved_a": len(sa),
        "solved_b": len(sb),
        "both": len(both),
        "time_ratio": ratio("time_s", metrics.time_ratio),
        "solve_ratio": ratio("solve_time_s", metrics.time_ratio),
        "effort_ratio": ratio("effort", metrics.effort_ratio),
        "faster_a": sum(ia.loc[p, "time_s"] < ib.loc[p, "time_s"] for p in both),
    }


def _groups(t: pd.DataFrame):
    for group in GROUP_ORDER:
        for setting in SETTING_ORDER:
            if not t[(t["group"] == group) & (t["setting"] == setting)].empty:
                yield group, setting


def best_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, setting in _groups(t):
        a, b = _pick(t, group, setting, AUTO), _pick(t, group, setting, PLAIN)
        if a and b:
            rows.append(compare(t, group, setting, a, b))
    return pd.DataFrame(rows)


def pairs_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = [compare(t, g, s, a, b) for g, s in _groups(t) for a, b in PAIRS]
    return pd.DataFrame([r for r in rows if r])


def compile_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, setting in _groups(t):
        for key in KEY_ORDER:
            g = _cell(t, group, setting, key)
            if g.empty:
                continue
            before = (g["time_s"] - g["solve_time_s"]).astype(float)
            lp = g[g["lp_status_run"] == "added"]
            rows.append(
                {
                    "group": group,
                    "setting": setting,
                    "key": key,
                    "instances": len(g),
                    "lp_added": int((g["lp_status_run"] == "added").sum())
                    if g["lp_status_run"].notna().any()
                    else math.nan,
                    "lp_rows": pd.to_numeric(lp["lp_rows"]).median(),
                    "lp_columns": pd.to_numeric(lp["lp_columns"]).median(),
                    "lp_links": pd.to_numeric(lp["lp_links"]).median(),
                    "rcf_share": pd.to_numeric(lp["lp_rcf"]).mean(),
                    "side_s": pd.to_numeric(lp["lp_side_s"]).median(),
                    "before_search_s": before.median(),
                }
            )
    return pd.DataFrame(rows)


def _per_call(g: pd.DataFrame, col: str) -> float:
    calls = g["lp_calls"].astype(float).sum()
    return g[col].astype(float).sum() / calls if calls else math.nan


def lpcost_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, setting in _groups(t):
        for key in LP_KEYS:
            g = _cell(t, group, setting, key).dropna(subset=["lp_calls"])
            if g.empty:
                continue
            solve = g["solve_time_s"].astype(float).sum()
            rows.append(
                {
                    "group": group,
                    "setting": setting,
                    "key": key,
                    "runs": len(g),
                    "calls": metrics.geomean(np.maximum(g["lp_calls"].astype(float), 1)),
                    "ms_per_call": 1000 * _per_call(g, "lp_call_s"),
                    "iterations_per_call": _per_call(g, "lp_iterations"),
                    "fixings_per_call": _per_call(g, "lp_fixings"),
                    "lp_share": g["lp_call_s"].astype(float).sum() / solve if solve else math.nan,
                }
            )
    return pd.DataFrame(rows)


def solved_table(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for group, setting in _groups(t):
        g = t[(t["group"] == group) & (t["setting"] == setting)]
        row = {"group": group, "setting": setting, "instances": g["problem"].nunique()}
        for key in KEY_ORDER:
            k = g[g["key"] == key]
            row[key] = len(_solved(k)) if not k.empty else math.nan
        rows.append(row)
    return pd.DataFrame(rows)


SETTING_TEX = {
    "gecode": r"\Gecode",
    "chuffed": r"\Chuffed",
    "chuffed-free": r"\Chuffed{} (free)",
    "huub": r"\Huub",
    "huub-free": r"\Huub{} (free)",
    "cpsat": r"\CPSAT",
    "cpsat-free": r"\CPSAT{} (free)",
}
GROUP_TEX = {
    "mknap": "OR-Library knapsack",
    "cb": "Chu and Beasley knapsack",
    "gap": "OR-Library GAP",
    "gapad": "GAP, types A to D",
    "ps": "Planning and scheduling",
}


def _num(x, fmt="{:.2f}") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return fmt.format(x)


def _tabular(spec: str, head: str, body: list[str]) -> str:
    return "\n".join(
        [rf"\begin{{tabular}}{{@{{}}{spec}@{{}}}}", r"\toprule", head + r" \\", r"\midrule"]
        + body
        + [r"\bottomrule", r"\end{tabular}", ""]
    )


def _rows(frame: pd.DataFrame, ncols: int, line) -> list[str]:
    """One block per group, headed by the group's name."""
    body, last = [], None
    for r in frame.itertuples():
        if r.group != last:
            if last is not None:
                body.append(r"\midrule")
            body.append(rf"\multicolumn{{{ncols}}}{{@{{}}l}}{{\emph{{{GROUP_TEX[r.group]}}}}} \\")
            last = r.group
        body.append(line(r) + r" \\")
    return body


# summary.tex, which the common report includes: the solved table over these keys.
# Its auto column is the automatic LP of the whole model that the final grid runs
# (autoadapt, and relaxadapt on planning-scheduling), or auto
# where a run has neither.
SUMMARY_KEYS = ["plain", "rootcut", "hand", "auto", "matched"]
SUMMARY_AUTO = {"ps": ["relaxadapt", "auto"], None: ["autoadapt", "auto"]}


def summary_frame(solved: pd.DataFrame) -> pd.DataFrame:
    """The solved table with summary.tex's auto column (SUMMARY_AUTO)."""
    out = solved.copy()
    auto = []
    for r in solved.itertuples():
        keys = SUMMARY_AUTO.get(r.group, SUMMARY_AUTO[None])
        values = [getattr(r, k) for k in keys if k in solved.columns]
        auto.append(next((v for v in values if not pd.isna(v)), math.nan))
    out["auto"] = auto
    return out


KEY_TEX = {"rootcut": r"\texttt{plain} + root cut"}


def solved_tex(frame: pd.DataFrame, keys: list[str] | None = None) -> str:
    if keys is None:
        keys = [k for k in KEY_ORDER if k in frame.columns and frame[k].notna().any()]

    def line(r):
        cells = [_num(getattr(r, k), "{:.0f}") for k in keys]
        return " & ".join([SETTING_TEX[r.setting], str(r.instances), *cells])

    names = [KEY_TEX.get(k, rf"\texttt{{{k}}}") for k in keys]
    head = " & ".join(["Solver", "Instances", *names])
    spec = "lr" + "r" * len(keys)
    return _tabular(spec, head, _rows(frame, 2 + len(keys), line) if not frame.empty else [])


def compare_tex(frame: pd.DataFrame) -> str:
    """best and pairs: A against B (ratios A / B)."""

    def line(r):
        return (
            f"{SETTING_TEX[r.setting]} & \\texttt{{{r.a}}} & \\texttt{{{r.b}}} & "
            f"{r.solved_a}/{r.solved_b} of {r.instances} & {r.both} & "
            f"{_num(r.time_ratio)} & {_num(r.solve_ratio)} & {_num(r.effort_ratio, '{:.3g}')} & "
            f"{r.faster_a}/{r.both}"
        )

    head = r"Solver & A & B & Solved A/B & Both & Time A/B & Solve A/B & Effort A/B & A faster"
    return _tabular("lllrrrrrr", head, _rows(frame, 9, line) if not frame.empty else [])


TEX = {"solved": solved_tex, "best": compare_tex, "pairs": compare_tex}


def write_report(out_tables: dict[str, pd.DataFrame], out: Path) -> None:
    """Every table as CSV, solved, best and pairs also as .tex, and summary.tex."""
    out.mkdir(parents=True, exist_ok=True)
    for name, frame in out_tables.items():
        frame.to_csv(out / f"{name}.csv", index=False)
        if name in TEX:
            (out / f"{name}.tex").write_text(TEX[name](frame))
    (out / "summary.tex").write_text(solved_tex(summary_frame(out_tables["solved"]), SUMMARY_KEYS))


def tables(t: pd.DataFrame) -> dict[str, pd.DataFrame]:
    return {
        "solved": solved_table(t),
        "best": best_table(t),
        "pairs": pairs_table(t),
        "compile": compile_table(t),
        "lpcost": lpcost_table(t),
    }


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--name", action="append", required=True, help="a run under results/")
    p.add_argument(
        "--ps-reference",
        type=Path,
        default=PS_REFERENCE,
        help="planning-scheduling's reference optima (reference.py), checked when present",
    )
    p.add_argument(
        "--import",
        dest="imports",
        action="append",
        help="a run of lp-relaxation and planning-scheduling (their final grid's --name) "
        "whose runs of the same instances and settings join the tables",
    )
    p.add_argument("--report", type=Path, help="write the tables here (.csv, .tex, summary.tex)")
    args = p.parse_args()

    t = load(args.name, args.ps_reference, args.imports)
    if t.empty:
        raise SystemExit(f"no runs under {bench.RESULTS} for {args.name}")
    fails = checks(t, bench.compiler_id())
    pd.set_option("display.width", 240)
    pd.set_option("display.max_columns", 40)
    outcomes = t.groupby("outcome").size().to_dict()
    print(f"{len(t)} runs {outcomes}, {t['problem'].nunique()} instances")
    if not args.ps_reference.exists():
        print(f"note: no {args.ps_reference}, so planning-scheduling optima are only cross-checked")
    out = tables(t)
    for name, frame in out.items():
        print(f"\n== {name}")
        print(frame.to_string(index=False, float_format=lambda x: f"{x:.3g}"))
    if args.report:
        write_report(out, args.report)
        print(f"\nwrote {args.report}")
    for line in fails:
        print(f"FAIL {line}", file=sys.stderr)
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()
