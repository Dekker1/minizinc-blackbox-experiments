#!/usr/bin/env python3
"""Which parts of the challenge models make up their LP relaxations, and which parts contribute.

For each problem whose LP the inventory added (for Gecode), this takes one instance (the one
of median LP size, from the problem's first year), compiles it with the compiler's `attribute`
option and runs `../parts.py`'s analysis on the dumped LP: the root bound with every part,
without each part, and with each part alone. A challenge instance has no published optimum, so
a part's contribution is given as its share of the LP's gain, the bound with every part minus
the bound of the objective rows alone.

    parts_sweep.py run --name parts --inventory all [--jobs 4] [--problems ...] [--redo]
    parts_sweep.py run --name parts-relax --inventory all --options relax
    parts_sweep.py summary --name parts [--problems-table]
    parts_sweep.py compare --name parts --against parts-relax

`run` writes one JSON file per instance under results/parts/<name>/, compiling with
`--lp-relax-options attribute` plus --options. `summary` and `compare` read only those files;
`compare` gives, per instance in both runs, the LP's rows and root bound in each.
Set MINIZINC to use a compiler other than the installed one.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import statistics
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import corpus

from common import solvers

RESULTS = HERE / "results" / "parts"
INVENTORY = HERE / "results" / "inventory"
COMPAT = HERE / "compat.mzn"
STDLIB = ROOT / "software" / "install" / "share" / "minizinc"
MINIZINC = Path(os.environ.get("MINIZINC", ROOT / "software" / "install" / "bin" / "minizinc"))
COMPILE_TIMEOUT_S = 300
SOLVE_LIMIT_S = 60.0


def _load_parts():
    spec = importlib.util.spec_from_file_location("lp_auto_parts", HERE.parent / "parts.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


parts = _load_parts()
parts.TIME_LIMIT_S = SOLVE_LIMIT_S


def chosen(inventory: str, problems: list[str] | None) -> list[dict]:
    """One inventory row per problem: the added instance of median LP rows in its first year."""
    with (INVENTORY / inventory / "inventory.csv").open() as f:
        rows = [
            r
            for r in csv.DictReader(f)
            if r["solver"] == "gecode" and r["lp_status"] == "added" and r["lp_rows"]
        ]
    by_problem: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if problems is None or r["problem"] in problems:
            by_problem[r["problem"]].append(r)
    out = []
    for problem in sorted(by_problem):
        first = min(int(r["year"]) for r in by_problem[problem])
        cands = sorted(
            (r for r in by_problem[problem] if int(r["year"]) == first),
            key=lambda r: (float(r["lp_rows"]), r["key"]),
        )
        out.append(cands[(len(cands) - 1) // 2])
    return out


def instance_of(row: dict) -> corpus.Instance:
    for inst in corpus.instances([int(row["year"])]):
        if inst.key == row["key"]:
            return inst
    raise KeyError(row["key"])


def analyse_one(row: dict, out: Path, options: str = "") -> dict:
    inst = instance_of(row)
    rec = {"key": row["key"], "problem": row["problem"], "year": int(row["year"])}
    rec["options"] = options
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / "lp.json"
        cmd = [
            "nice", "-n", "10", str(MINIZINC), "--stdlib-dir", str(STDLIB),
            "--solver", str(solvers.pinned_config(solvers.GECODE)), "-c",
            "--fzn", str(dump.with_suffix(".fzn")), "--ozn", str(dump.with_suffix(".ozn")),
            "--lp-relax", "--lp-relax-options", ",".join(["attribute", *filter(None, [options])]),
            "--lp-relax-dump", str(dump),
        ]  # fmt: skip
        if row["compat"] == "True":
            cmd.append(str(COMPAT))
        cmd.append(str(corpus.CORPUS / inst.model))
        if inst.data:
            cmd.append(str(corpus.CORPUS / inst.data))
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=COMPILE_TIMEOUT_S,
                cwd=corpus.CORPUS / inst.model.rsplit("/", 1)[0],
                check=False,
            )
        except subprocess.TimeoutExpired:
            rec["error"] = "compile timeout"
        else:
            if proc.returncode != 0 or not dump.exists():
                rec["error"] = "compile failed: " + proc.stderr[-1000:]
            else:
                lp = json.loads(dump.read_text())
                try:
                    rec["result"] = parts.analyse(lp, None, False)
                except SystemExit as e:
                    rec["error"] = str(e)
    out.write_text(json.dumps(rec, indent=1))
    return rec


def run(args) -> None:
    out_dir = RESULTS / args.name
    out_dir.mkdir(parents=True, exist_ok=True)
    todo = []
    for row in chosen(args.inventory, args.problems):
        out = out_dir / (row["key"].replace("/", "__") + ".json")
        if not out.exists() or args.redo:
            todo.append((row, out))
    print(f"{len(todo)} instances to analyse with {MINIZINC}", flush=True)
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(analyse_one, row, out, args.options): row for row, out in todo}
        for fut in as_completed(futures):
            rec = fut.result()
            res = rec.get("result")
            what = (
                rec.get("error", "")[:80]
                if res is None
                else (f"{res['rows']} rows, {len(res['parts'])} parts, gain {res['lp_gain']:.4g}")
            )
            print(f"{rec['key']}: {what}", flush=True)


def records(name: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((RESULTS / name).glob("*.json"))]


def construct_of(part: str) -> tuple[str, str]:
    construct, _, route = part.partition(" / ")
    return construct.replace(" (redundant)", ""), route


def summary(args) -> None:
    recs = records(args.name)
    ok = [r for r in recs if "result" in r]
    print(f"{len(recs)} instances, {len(ok)} analysed")
    for r in recs:
        if "result" not in r:
            print(f"  {r['key']}: {r.get('error', '')[:100]}")
    gainful = [r for r in ok if r["result"]["lp_gain"] > 1e-6]
    print(f"{len(gainful)} with an LP bound above the objective rows alone\n")

    # Per construct and route: in how many problems it appears, its share of the rows, and
    # its share of the LP's gain (bound lost without it, bound reached with it alone).
    stats: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"problems": [], "row_share": [], "without": [], "alone": [], "big_m": 0, "rows": 0}
    )
    for r in gainful:
        res = r["result"]
        for p in res["parts"]:
            s = stats[construct_of(p["part"])]
            s["problems"].append(r["problem"])
            s["row_share"].append(p["rows"] / res["rows"])
            s["without"].append(p["of_gain_without"] or 0.0)
            s["alone"].append(p["of_gain_alone"] or 0.0)
            s["big_m"] += p["big_m_rows"] or 0
            s["rows"] += p["rows"]
    head = f"{'construct / route':<48}{'probs':>6}{'rows%':>7}{'big-M%':>7}"
    head += f"{'w/o>10%':>8}{'alone>50%':>10}{'dead':>6}"
    print(head)
    for (construct, route), s in sorted(stats.items(), key=lambda kv: -len(kv[1]["problems"])):
        n = len(s["problems"])
        matters = sum(w > 0.1 for w in s["without"])
        carries = sum(a > 0.5 for a in s["alone"])
        dead = sum(w < 0.01 and a < 0.01 for w, a in zip(s["without"], s["alone"], strict=True))
        print(
            f"{(construct + ' / ' + route)[:47]:<48}{n:>6}"
            f"{100 * statistics.median(s['row_share']):>7.1f}"
            f"{100 * s['big_m'] / max(s['rows'], 1):>7.1f}{matters:>8}{carries:>10}{dead:>6}"
        )
    print(
        "\nrows%: median share of the LP's rows; big-M%: share of its rows that are big-M rows;"
        "\nw/o>10%: problems that lose more than a tenth of the LP's gain without it;"
        "\nalone>50%: problems where it alone reaches half the gain; dead: neither, below 1%."
    )
    if args.problems_table:
        print()
        for r in gainful:
            res = r["result"]
            print(f"{r['key']}: {res['rows']} rows, gain {res['lp_gain']:.4g}")
            for p in res["parts"]:
                print(
                    f"    {p['part'][:60]:<61}{p['rows']:>7}"
                    f"{100 * (p['of_gain_without'] or 0):>8.1f}"
                    f"{100 * (p['of_gain_alone'] or 0):>8.1f}"
                )


def compare(args) -> None:
    """Two sweeps of the same instances (the second with other options): LP size and bound."""
    a = {r["key"]: r for r in records(args.name) if "result" in r}
    b = {r["key"]: r for r in records(args.against) if "result" in r}
    keys = sorted(a.keys() & b.keys())
    print(f"{len(keys)} instances in both ({args.name}: {len(a)}, {args.against}: {len(b)})")
    counts = {"stronger": 0, "weaker": 0, "same": 0}
    ratios = []
    lines = []
    for k in keys:
        ra, rb = a[k]["result"], b[k]["result"]
        sign = -1 if ra["sense"] == "max" else 1
        da = sign * (rb["bound"] - ra["bound"])  # > 0: the second sweep's bound is stronger
        scale = max(1.0, abs(ra["bound"]))
        verdict = "same" if not (abs(da) > 1e-6 * scale) else ("stronger" if da > 0 else "weaker")
        if ra["bound"] != ra["bound"] or rb["bound"] != rb["bound"]:  # NaN: not solved
            verdict = (
                "same"
                if (ra["bound"] != ra["bound"]) == (rb["bound"] != rb["bound"])
                else ("stronger" if ra["bound"] != ra["bound"] else "weaker")
            )
        counts[verdict] += 1
        ratios.append(rb["rows"] / max(ra["rows"], 1))
        if verdict != "same" or rb["rows"] != ra["rows"]:
            lines.append(
                f"{k[:58]:<59}{ra['rows']:>7}{rb['rows']:>7}{ra['bound']:>12.6g}"
                f"{rb['bound']:>12.6g}  {verdict}"
            )
    print(counts)
    if ratios:
        print(f"rows {args.against}/{args.name}: median {statistics.median(ratios):.3f}")
    print(f"\n{'instance':<59}{'rows':>7}{'rows':>7}{'bound':>12}{'bound':>12}")
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--name", required=True)
    r.add_argument("--inventory", required=True)
    r.add_argument("--problems", nargs="+")
    r.add_argument("--jobs", type=int, default=4)
    r.add_argument("--redo", action="store_true")
    r.add_argument("--options", default="", help="further --lp-relax-options (relax, ...)")
    s = sub.add_parser("summary")
    s.add_argument("--name", required=True)
    s.add_argument("--problems-table", action="store_true", help="also list every instance's parts")
    c = sub.add_parser("compare")
    c.add_argument("--name", required=True)
    c.add_argument("--against", required=True)
    args = ap.parse_args()
    {"run": run, "summary": summary, "compare": compare}[args.cmd](args)


if __name__ == "__main__":
    main()
