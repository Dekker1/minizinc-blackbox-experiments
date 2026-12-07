#!/usr/bin/env python3
"""Class every challenge problem as an issue, n/a, gain, neutral, mixed or harm.

    uv run python lp-auto/challenge/validate.py prefetch --name screen --jobs 8
    uv run python lp-auto/challenge/analysis.py --name screen --inventory all

Reads only raw results: the inventory (inventory.py summary) and the runs of
bench.py, with every solution checked by validate.py (prefetch first, so the
checks run in parallel; a solution missing from the cache is checked here).
Writes to results/analysis/<name>/:

- pairs.csv: one row per (setting, variant, instance), the plain run beside
  the run of that LP variant (bench.VARIANTS).
- problems.csv: one row per (setting, variant, year/problem), with its class.
- summary.md: the classes per setting and variant, and the problems in each.

A pair is the same instance and solver setting, plain and with one LP
variant; `setting` in the tables is `<solver setting>/<variant>`.
Its verdict, in this order:

- issue: an LP solution fails validation, the two runs prove different
  optima, one run proves an optimum (or unsatisfiability) that a valid
  solution of the other run contradicts, the LP run ends in an error or a
  crash where the plain run does not, or the run's lpRelaxStatus is not
  `added` although the inventory said it was. Pairs where the plain run is
  the wrong one are issues too, and say so.
- win / loss / tie, by what each run achieved within the limit (compilation
  included): a proof beats no proof; between two proofs, the faster by a
  factor of at least TIME_FACTOR wins, with times below TIME_FLOOR_S taken as
  TIME_FLOOR_S (all ties below it); between two unproved runs, the better
  objective wins, and a solution beats none.

A problem (one year's problem directory) gets, per setting:

- issue: any of its pairs is an issue, or its LP compilation changed the CP
  model (inventory structure_changed), or broke where the plain one did not.
- n/a: the LP relaxation is not added to any of its instances (the inventory
  status says why: too-large, empty, no-links, unsupported, ...), or the
  plain model does not compile, or every LP compilation overruns the limit.
- gain: more wins than losses, and wins in at least half the pairs.
- harm: more losses than wins, and losses in at least half the pairs.
- mixed: wins and losses, but neither of the above.
- neutral: the rest (mostly ties).
- repeat: its instances are those of an earlier year's problem, which ran in
  their place (bench.py runs a repeated instance once, under its first key).
- not run: none of its instances is in this run (another --years, say).

Problems that gain or are harmed are screening results, to be re-run at full
length on SLURM; the thresholds suit two to five instances per problem.

The LP library's counters (LP_RELAX_STATS) show why: `prune_rate` is the
share of calls that failed the node or moved the objective bound, `fixings`
counts reduced-cost fixings, and `lp_share` is the share of the LP run's
solve time spent inside the propagator. A harmed problem whose LP prunes is
a candidate for a cheaper LP (fewer calls, a smaller selected LP); one whose
LP never prunes only pays for it.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import corpus
import inventory
import validate
from ruamel.yaml import YAML

from common import collect

RUNS = HERE / "results" / "runs"
OUT = HERE / "results" / "analysis"
TIME_FACTOR = 1.5
TIME_FLOOR_S = 1.0
LP_STATS = re.compile(r"^lp_relax calls=.*$", re.MULTILINE)
_yaml = YAML(typ="safe")


def parse_lp_stderr(tail: str) -> dict:
    """The LP library's counters from a run's stderr (summed over threads)."""
    out: dict = {}
    for line in LP_STATS.findall(tail or ""):
        for k, v in (kv.split("=", 1) for kv in line.split()[1:]):
            out[f"lp_{k}"] = out.get(f"lp_{k}", 0) + float(v)
    return out


def validator(instance: dict, sol: dict) -> str | None:
    """validate.validate, with an unverified solution counted as valid here.

    Unverified solutions are counted separately (validation_counts).
    """
    reason = validate.validate(instance, sol)
    return None if reason is None or reason.startswith(validate.UNVERIFIED) else reason


def validation_counts(instance: dict, sol_path: Path) -> tuple[int, int]:
    """(checked, unverified) solutions of one run, from the validation cache."""
    if not sol_path.exists():
        return 0, 0
    try:
        sols = _yaml.load(sol_path.read_text()) or []
    except Exception:  # noqa: BLE001 -- unreadable: the collector reports the run as an error
        return 0, 0
    checked = unverified = 0
    for sol in sols:
        if isinstance(sol, dict) and sol.get("solution") is not None:
            checked += 1
            reason = validate.validate(instance, sol)
            unverified += bool(reason and reason.startswith(validate.UNVERIFIED))
    return checked, unverified


def collect_setting(run_dir: Path) -> pd.DataFrame:
    """The collector's table of one setting, with the LP and validation columns added."""
    t = collect.collect(run_dir, validator=validator, stderr_parser=parse_lp_stderr)
    record = json.loads((run_dir / "run.json").read_text())
    with Path(record["instances"]).open(newline="") as fh:
        instances = list(csv.DictReader(fh))
    lp_status, checked, unverified = [], [], []
    for _, r in t.iterrows():
        stem = run_dir / f"{r['row']}_{r['configuration']}"
        stats_path = Path(f"{stem}_stats.yml")
        stats = (_yaml.load(stats_path.read_text()) or {}) if stats_path.exists() else {}
        lp_status.append(stats.get("lpRelaxStatus"))
        c, u = validation_counts(instances[r["row"] - 1], Path(f"{stem}_sol.yml"))
        checked.append(c)
        unverified.append(u)
    t["lp_status_run"] = lp_status
    t["checked"] = checked
    t["unverified"] = unverified
    t["setting"] = record["setting"]
    t["run_dir"] = str(run_dir)
    t["mode"] = t["configuration"].str.rsplit("-", n=1).str[-1]
    return t


def better(method: str, a, b) -> bool:
    """Objective a is strictly better than b."""
    return a < b if method == "minimize" else a > b


def pair_issue(p: dict, q: dict, method: str) -> str | None:
    """Why run p is wrong, judged against run q of the same instance; None if not."""
    if p["outcome"] == "invalid":
        return f"invalid solution: {p['invalid_reason']}"
    if p["status"] == "UNSATISFIABLE" and q["solutions"] > 0 and q["outcome"] != "invalid":
        return "proved unsatisfiable, but the other run found a valid solution"
    if (
        method != "satisfy"
        and p["status"] == "OPTIMAL_SOLUTION"
        and q["outcome"] != "invalid"
        and q["objective"] is not None
        and not pd.isna(q["objective"])
        and better(method, q["objective"], p["objective"])
    ):
        return f"proved optimum {p['objective']}, but the other run found {q['objective']}"
    if p["outcome"] == "error" and q["outcome"] != "error":
        return f"error: {str(p['error'] or p['stderr_tail'] or '')[-300:]}"
    return None


def verdict(plain: dict, lp: dict, method: str) -> tuple[str, str]:
    """(verdict, why) of one pair: issue, win, loss or tie, from the LP's side."""
    if (
        plain["status"] == lp["status"] == "OPTIMAL_SOLUTION"
        and method != "satisfy"
        and plain["objective"] != lp["objective"]
    ):
        return "issue", f"optima differ: plain {plain['objective']}, lp {lp['objective']}"
    why = pair_issue(lp, plain, method)
    if why:
        return "issue", f"lp {why}"
    if lp["lp_status_run"] != "added":
        return "issue", f"lp run's lpRelaxStatus is {lp['lp_status_run']}, not added"
    why = pair_issue(plain, lp, method)
    if why:
        return "issue", f"plain {why}"
    pp, lpp = plain["solved_within_limit"], lp["solved_within_limit"]
    if pp and lpp:
        r = max(lp["time_s"], TIME_FLOOR_S) / max(plain["time_s"], TIME_FLOOR_S)
        if r <= 1 / TIME_FACTOR:
            return "win", f"both proved, time x{r:.2f}"
        if r >= TIME_FACTOR:
            return "loss", f"both proved, time x{r:.2f}"
        return "tie", f"both proved, time x{r:.2f}"
    if lpp != pp:
        return ("win", "only lp proved") if lpp else ("loss", "only plain proved")
    if lp["outcome"] == "memout" and plain["outcome"] != "memout":
        return "loss", "lp ran out of memory"
    if plain["outcome"] == "memout" and lp["outcome"] != "memout":
        return "win", "plain ran out of memory"
    if method == "satisfy":
        return "tie", "neither proved"
    po, lo = plain["objective"], lp["objective"]
    has_p, has_l = po is not None and not pd.isna(po), lo is not None and not pd.isna(lo)
    if has_l and not has_p:
        return "win", "only lp found a solution"
    if has_p and not has_l:
        return "loss", "only plain found a solution"
    if not has_p:
        return "tie", "neither found a solution"
    if better(method, lo, po):
        return "win", f"better objective {lo} vs {po}"
    if better(method, po, lo):
        return "loss", f"worse objective {lo} vs {po}"
    return "tie", f"same objective {lo}"


def pairs_table(runs: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (run_dir, setting, row, variant), g in runs[runs["mode"] != "plain"].groupby(
        ["run_dir", "setting", "row", "mode"]
    ):
        plain_rows = runs[
            (runs["run_dir"] == run_dir) & (runs["row"] == row) & (runs["mode"] == "plain")
        ]
        if len(plain_rows) != 1 or len(g) != 1:
            continue
        plain, lp = plain_rows.iloc[0].to_dict(), g.iloc[0].to_dict()
        method = plain["method"] or lp["method"] or "unknown"
        v, why = verdict(plain, lp, method)
        year, problem, instance = plain["problem"].split("/", 2)
        both = plain["solved_within_limit"] and lp["solved_within_limit"]

        def ratio(key, both=both, plain=plain, lp=lp):
            a, b = lp.get(key), plain.get(key)
            if not both or a is None or b is None or pd.isna(a) or pd.isna(b) or b <= 0:
                return None
            return max(a, 1) / max(b, 1)

        calls = lp.get("lp_calls") or 0
        pruned = (lp.get("lp_failures") or 0) + (lp.get("lp_tightened") or 0)
        rows.append(
            {
                "setting": f"{setting}/{variant}",
                "solver_setting": setting,
                "variant": variant,
                "key": plain["problem"],
                "year": int(year),
                "problem": problem,
                "instance": instance,
                "method": method,
                "verdict": v,
                "why": why,
                "plain_outcome": plain["outcome"],
                "lp_outcome": lp["outcome"],
                "plain_time_s": plain["time_s"],
                "lp_time_s": lp["time_s"],
                "plain_objective": plain["objective"],
                "lp_objective": lp["objective"],
                "time_ratio": max(lp["time_s"], TIME_FLOOR_S) / max(plain["time_s"], TIME_FLOOR_S)
                if both
                else None,
                "effort_ratio": ratio("effort"),
                "plain_effort": plain["effort"],
                "lp_effort": lp["effort"],
                "lp_calls": calls,
                "lp_prune_rate": pruned / calls if calls else None,
                "lp_fixings": lp.get("lp_fixings"),
                "lp_skips": lp.get("lp_skips"),
                "lp_share": (lp.get("lp_call_s") or 0) / lp["solve_time_s"]
                if lp.get("solve_time_s")
                else None,
                "lp_flat_overhead_s": (lp["flat_time_s"] or 0) - (plain["flat_time_s"] or 0),
                "plain_peak_rss_mb": plain["peak_rss_mb"],
                "lp_peak_rss_mb": lp["peak_rss_mb"],
                "checked": plain["checked"] + lp["checked"],
                "unverified": plain["unverified"] + lp["unverified"],
            }
        )
    return pd.DataFrame(rows)


def geomean(xs) -> float | None:
    xs = [x for x in xs if x is not None and not pd.isna(x) and x > 0]
    return math.exp(sum(math.log(x) for x in xs) / len(xs)) if xs else None


def problem_class(w: int, losses: int, n: int) -> str:
    if w > losses and 2 * w >= n:
        return "gain"
    if losses > w and 2 * losses >= n:
        return "harm"
    if w and losses:
        return "mixed"
    return "neutral"


def repeats(inv: pd.DataFrame, run_keys: set[str]) -> dict[str, str]:
    """The inventory keys whose instance ran under another key (corpus.digest), mapped to it."""
    years = sorted({int(y) for y in inv["year"]})
    digests = {i.key: corpus.digest(i) for i in corpus.instances(years)}
    ran = {digests[k]: k for k in sorted(run_keys) if k in digests}
    return {k: ran[d] for k, d in digests.items() if d in ran and ran[d] != k and k not in run_keys}


def problems_table(
    pairs: pd.DataFrame,
    inv: pd.DataFrame,
    settings: dict,
    limit_s: dict,
    repeated: dict[str, str] | None = None,
):
    """One row per (setting, year/problem): its class and the evidence for it.

    `repeated` (repeats()) maps the instances that ran under another key to that key.
    """
    repeated = repeated or {}
    rows = []
    inv = inv.assign(year=inv["year"].astype(int))
    for setting, inv_solver in settings.items():
        sub_inv = inv[inv["solver"] == inv_solver]
        sub_pairs = pairs[pairs["setting"] == setting] if not pairs.empty else pairs
        for (year, problem), g in sub_inv.groupby(["year", "problem"]):
            p = (
                sub_pairs[(sub_pairs["year"] == year) & (sub_pairs["problem"] == problem)]
                if not sub_pairs.empty
                else sub_pairs
            )
            added = g[g["class"] == "added"]
            row = {
                "setting": setting,
                "year": year,
                "problem": problem,
                "family": problem.lower().replace("_", "-"),
                "method": g["method"].dropna().iloc[0] if g["method"].notna().any() else None,
                "instances": len(g),
                "lp_added": len(added),
                "lp_status": "/".join(sorted(g["lp_status"].dropna().astype(str).unique())),
                "lp_columns": added["lp_columns"].median() if len(added) else None,
                "lp_links": added["lp_links"].median() if len(added) else None,
                "lp_side_s": added["lp_side_s"].median() if len(added) else None,
                "pairs": len(p),
            }
            changed = g[g["structure_changed"] == True]
            broken = g[g["class"] == "lp-breaks"]
            counts = p["verdict"].value_counts() if len(p) else pd.Series(dtype=int)
            w, losses, ties, issues = (
                int(counts.get(k, 0)) for k in ("win", "loss", "tie", "issue")
            )
            row |= {"wins": w, "losses": losses, "ties": ties, "issues": issues}
            if issues or len(changed) or len(broken):
                cls = "issue"
                why = "; ".join(
                    [
                        f"{r['instance']}: {r['why']}"
                        for _, r in p[p["verdict"] == "issue"].iterrows()
                    ]
                    + [
                        f"{k}: CP model changed {d}"
                        for k, d in zip(changed["key"], changed["structure_diff"])
                    ]
                    + [f"{k}: LP compilation broke" for k in broken["key"]]
                )[:600]
            elif (g["class"] == "plain-fails").all():
                cls, why = "n/a", "the plain model does not compile"
            elif not len(added):
                cls, why = "n/a", f"LP not added ({row['lp_status'] or 'no status'})"
            elif not len(p):
                overrun = (added["lp_wall_s"] >= limit_s.get(setting, math.inf)).all()
                if overrun:
                    cls, why = "n/a", "LP compilation overruns the limit"
                elif all(k in repeated for k in added["key"]):
                    first = sorted({repeated[k].rsplit("/", 1)[0] for k in added["key"]})
                    cls, why = "repeat", f"the instances of {', '.join(first)}"
                else:
                    cls, why = "not run", "not selected for this run"
            else:
                cls = problem_class(w, losses, len(p))
                why = f"{w} wins, {losses} losses, {ties} ties"
            row |= {
                "class": cls,
                "why": why,
                "time_ratio": geomean(p["time_ratio"]) if len(p) else None,
                "effort_ratio": geomean(p["effort_ratio"]) if len(p) else None,
                "lp_prune_rate": p["lp_prune_rate"].mean() if len(p) else None,
                "lp_fixings": p["lp_fixings"].sum() if len(p) else None,
                "lp_share": p["lp_share"].mean() if len(p) else None,
                "unverified": int(p["unverified"].sum()) if len(p) else 0,
            }
            rows.append(row)
    return pd.DataFrame(rows)


CLASS_ORDER = ["issue", "gain", "mixed", "neutral", "harm", "n/a", "repeat", "not run"]
# The classes with a section of their own in summary.md
LISTED = ["issue", "gain", "mixed", "neutral", "harm"]


def fmt(x, spec=".2f") -> str:
    return "" if x is None or pd.isna(x) else format(x, spec)


def summary_md(problems: pd.DataFrame, name: str) -> str:
    lines = [f"# Challenge sweep `{name}`", ""]
    counts = (
        problems.groupby(["setting", "class"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=CLASS_ORDER, fill_value=0)
    )
    lines += [
        "Problems per class (one year's problem directory each):",
        "",
        counts.to_markdown(),
        "",
    ]
    # Without an objective the LP only detects infeasibility, so satisfaction problems
    # are expected to gain less: the classes by kind
    kind = problems["method"].map(
        lambda m: {"sat": "satisfy", "satisfy": "satisfy"}.get(
            m, "optimise" if m in ("min", "max", "minimize", "maximize") else "unknown"
        )
    )
    by_kind = (
        problems.assign(kind=kind)
        .groupby(["setting", "kind", "class"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=CLASS_ORDER, fill_value=0)
    )
    lines += ["Problems per class, by kind:", "", by_kind.to_markdown(), ""]
    for cls in LISTED:
        sel = problems[problems["class"] == cls].sort_values(["year", "problem", "setting"])
        if sel.empty:
            continue
        lines += [f"## {cls}", ""]
        cols = [
            "setting",
            "year",
            "problem",
            "method",
            "pairs",
            "why",
            "time_ratio",
            "effort_ratio",
            "lp_prune_rate",
            "lp_share",
            "lp_links",
            "lp_columns",
        ]
        t = sel[cols].copy()
        for c in ("time_ratio", "effort_ratio", "lp_prune_rate", "lp_share"):
            t[c] = t[c].map(lambda x: fmt(x, ".3g"))
        lines += [t.to_markdown(index=False), ""]
    na = problems[problems["class"] == "n/a"]
    if not na.empty:
        lines += [
            "## n/a, by reason",
            "",
            na.groupby(["setting", "why"]).size().rename("problems").to_frame().to_markdown(),
            "",
        ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--name", required=True, nargs="+", help="the bench.py runs, analysed together")
    p.add_argument("--out", help="the analysis's name (default: the run names joined by +)")
    p.add_argument("--inventory", required=True, help="the inventory.py run")
    p.add_argument(
        "--mixed-builds",
        action="store_true",
        help="analyse even when the inventory and the runs come from different compiler builds",
    )
    args = p.parse_args()

    import bench

    inv = pd.read_csv(inventory.RESULTS / args.inventory / "inventory.csv")
    run_dirs = sorted(r.parent for n in args.name for r in (RUNS / n).glob("*/run.json"))
    if not run_dirs:
        raise SystemExit(f"no runs under {RUNS} for {args.name}")
    name = args.out or "+".join(args.name)
    tables, settings, limits = [], {}, {}
    for d in run_dirs:
        record = json.loads((d / "run.json").read_text())
        variants = [c.rsplit("-", 1)[1] for c in record["configurations"]]
        for variant in (v for v in variants if v != "plain"):
            label = f"{record['setting']}/{variant}"
            settings[label] = bench.SETTINGS[record["setting"]].inventory_solver
            limits[label] = record["timeout_s"]
        tables.append(collect_setting(d))
    runs = pd.concat(tables, ignore_index=True)
    # The inventory classes the instances that did not run, so it and the runs must come from
    # one known compiler build (inventory.compiler_id)
    builds = {"inventory": set(inv["compiler"].fillna("none")) if "compiler" in inv else {"none"}}
    for d in run_dirs:
        builds[str(d.relative_to(RUNS))] = {
            json.loads((d / "run.json").read_text()).get("compiler", "none")
        }
    seen = set().union(*builds.values())
    if (len(seen) > 1 or "none" in seen) and not args.mixed_builds:  # none: made before stamps
        detail = "; ".join(f"{k}: {', '.join(sorted(v))}" for k, v in builds.items())
        raise SystemExit(f"mixed compiler builds ({detail}); rerun them, or pass --mixed-builds")
    pairs = pairs_table(runs)
    run_keys = set(runs["problem"]) if not runs.empty else set()
    problems = problems_table(pairs, inv, settings, limits, repeats(inv, run_keys))

    out = OUT / name
    out.mkdir(parents=True, exist_ok=True)
    pairs.to_csv(out / "pairs.csv", index=False)
    problems.to_csv(out / "problems.csv", index=False)
    (out / "summary.md").write_text(summary_md(problems, name))
    print(f"-> {out}")
    print(
        problems.groupby(["setting", "class"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=CLASS_ORDER, fill_value=0)
        .to_string()
    )
    bad = pairs[pairs["verdict"] == "issue"] if not pairs.empty else pairs
    for _, r in bad.iterrows():
        print(f"ISSUE {r['setting']} {r['key']}: {r['why']}")


if __name__ == "__main__":
    main()
