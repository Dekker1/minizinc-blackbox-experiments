#!/usr/bin/env python3
"""Cross-check every model and solver on small instances, through the campaign's own path.

    uv run python packing/crosscheck.py

Two run sets go through bench.py's configurations, common/bench.py and the
collector, exactly as a campaign run set does:

- `small`: sq-n4..9, partridge-n3 and n4, and the six small rectangles
  (three feasible, three infeasible), with every model in every
  configuration. The square and partridge instances run with both
  searches, side first and branch and bound; on a rectangle the side is
  fixed and the two are the same. HiGHS ignores the search, so it runs the
  family's search only, with every model in `highs` and every blackbox
  model in `highs-noreason`.
- `boxes`: for N = 4..7, every W x H box with W >= H >= N and an area from
  the total square area to 1.3 times it, with Gecode and HiGHS and the plain
  model, the strip blackbox and the order blackbox with the 2D bound. The
  box set includes 12 x 5, where an early version of the empty-strip rule
  wrongly ruled out a packing.

The checks:

- no run fails, and every solution passes the validator;
- every square and partridge instance has one proved optimum across all
  runs, at least one run proves it, and it is the known optimum, which
  brute.py also finds;
- every rectangle and box is decided by at least one run, and every run
  that decides it agrees with brute.py.

Runs that reach the limit are listed, not failed: this is a check of
answers, not of speed. The results go to packing/results/crosscheck/,
replaced on each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import pandas as pd

from common import collect
from packing import bench, brute, validate

OUT = bench.RESULTS / "crosscheck"
TIMEOUT_S = 20

SMALL = [
    *(f"sq-n{n}" for n in range(4, 10)),
    "partridge-n3",
    "partridge-n4",
    "rect-n5-12x5",
    "rect-n6-11x9",
    "rect-n7-14x11",
    "rect-n7-13x11",
    "rect-n8-15x14",
    "rect-n8-16x13",
]
BOX_MODELS = ["so-split", "so-split-strip", "bb-colmajor-waste"]
OTHER_SEARCH = {"sq": "down", "rect": "down", "partridge": "up"}
# The models each HiGHS configuration runs, as in bench.HIGHS_CELLS.
HIGHS_MODELS = {"highs": bench.MODELS, "highs-noreason": list(bench.BLACKBOX)}


def boxes() -> dict[str, tuple[list[int], int, int]]:
    """Every small candidate box, by name: sizes, width, height."""
    out = {}
    for n in range(4, 8):
        sizes = list(range(n, 0, -1))
        area = sum(s * s for s in sizes)
        for h in range(n, 2 * n + 2):
            for w in range(h, 4 * n):
                if area <= w * h <= 1.3 * area:
                    out[f"rect-n{n}-{w}x{h}"] = (sizes, w, h)
    return out


def write_boxes(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, (sizes, w, h) in boxes().items():
        (directory / f"{name}.dzn").write_text(
            f"problem = FixedRectangle;\nn_squares = {len(sizes)};\nsize = {sizes};\n"
            f"board_width = {w};\nboard_height = {h};\n"
        )


def truth(name: str, data: dict) -> int | bool:
    """The brute-force optimum of a square instance, or whether a rectangle is feasible."""
    if data["problem"] == "SmallestSquare":
        return brute.optimum(data["size"])
    return brute.fits(data["size"], data["board_width"], data["board_height"])


def check(table: pd.DataFrame, answers: dict[str, int | bool]) -> list[str]:
    problems = []
    for r in table.itertuples():
        run = f"{r.problem}/{r.model_key}/{r.configuration}/{r.search}"
        if r.outcome not in ("solved", "limit"):
            problems.append(f"{run}: {r.outcome} {r.invalid_reason or ''}".rstrip())
    for problem, group in table.groupby("problem"):
        answer = answers[problem]
        if isinstance(answer, bool):
            decided = group[group["outcome"] == "solved"]
            if decided.empty:
                problems.append(f"{problem}: no run decides it")
            for r in decided.itertuples():
                if (r.status != "UNSATISFIABLE") != answer:
                    problems.append(
                        f"{problem}/{r.model_key}/{r.configuration}: {r.status}, "
                        f"brute force {'feasible' if answer else 'infeasible'}"
                    )
            continue
        proved = sorted(group[group["status"] == "OPTIMAL_SOLUTION"]["objective"].unique())
        if not proved:
            problems.append(f"{problem}: no run proves the optimum")
        elif proved != [answer]:
            problems.append(f"{problem}: proved {proved}, brute force {answer}")
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--jobs", type=int, default=6)
    args = p.parse_args()

    shutil.rmtree(OUT, ignore_errors=True)
    box_dir = OUT / "box-instances"
    write_boxes(box_dir)
    small = {s: bench.cross(SMALL, HIGHS_MODELS.get(s, bench.MODELS)) for s in bench.SETTINGS}
    small_other = {
        s: bench.cross([i for i in SMALL if bench.family(i) != "rect"], bench.MODELS)
        for s in bench.SETTINGS
        if s not in HIGHS_MODELS
    }
    runs = [
        ("small", small, bench.FAMILY_SEARCH, bench.data_file),
        ("small-other-search", small_other, OTHER_SEARCH, bench.data_file),
        (
            "boxes",
            {s: bench.cross(list(boxes()), BOX_MODELS) for s in ("gecode", "highs")},
            bench.FAMILY_SEARCH,
            lambda name: bench.data_file(name, box_dir),
        ),
    ]
    parts = []
    for name, cells, family_search, data in runs:
        run_dir = OUT / name
        bench.run(
            name,
            bench.RunSet(cells, TIMEOUT_S),
            run_dir,
            slurm=False,
            jobs=args.jobs,
            dry_run=False,
            data=data,
            family_search=family_search,
        )
        for fam_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
            for record in sorted(fam_dir.glob("*/run.json")):
                t = collect.collect(record.parent, validator=validate.validate)
                t["model_key"] = t["model"].map(bench.model_key)
                t["search"] = family_search[fam_dir.name]
                t["run_set"] = name
                parts.append(t)
    table = pd.concat(parts, ignore_index=True)
    table.to_csv(OUT / "collected.csv", index=False)

    answers = {}
    for problem, data_file in table.groupby("problem")["data_file"].first().items():
        answers[problem] = truth(problem, validate.load_instance(Path(data_file)))
    for name in SMALL:
        entry = validate.known()[name]
        expected = entry.get("optimum", entry.get("feasible"))
        if answers[name] != expected:
            print(f"FAIL {name}: brute force {answers[name]}, known.json {expected}")
            sys.exit(1)

    cols = ["problem", "model_key", "configuration", "search", "outcome", "objective", "time_s"]
    print(table[table["run_set"] != "boxes"][cols].to_string(index=False))
    for r in table[table["outcome"] == "limit"].itertuples():
        print(f"note: {r.problem}/{r.model_key}/{r.configuration}/{r.search} reached the limit")

    problems = check(table, answers)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    n_boxes = len(boxes())
    print(
        f"\ncross-check OK: {len(table)} runs agree on {len(SMALL)} small instances "
        f"and {n_boxes} boxes"
    )


if __name__ == "__main__":
    main()
