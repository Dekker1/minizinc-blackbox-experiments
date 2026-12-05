#!/usr/bin/env python3
"""Import the showcase study's transition runs, so they are not run again.

    uv run python transitions/study.py                 # from the default study checkout
    uv run python transitions/study.py --from <study/results>

Two of the study's campaigns, in blackbox-showcases/study/results/, ran this
experiment's runs on the same models and data and the solver builds that
software/ pins: MiniZinc 2.11.0, Chuffed 0.14.0 and the Huub and CP-SAT
proofs of concept. Campaign 1 ran 250 of them at 20 s and 60 s; its second
pass, pass2, ran the 42 cells of the long run set at 300 s. Both ran Gecode
6.6.1 instead of the pinned 6.6.2, which explores the same search trees on
this experiment's cross-check. bench.py's `gaps` runs only the rest, and
analysis.py joins the two.

The import keeps the transition records and checks, before writing them, that
the runs are this experiment's runs:

- every model, search and data file a record names still has the digest the
  record holds, so the study files are the ones that ran;
- each such model or search file equals this experiment's copy apart from
  comments, layout and the line that names the blackbox library (the study
  resolved a relative path, this repository writes absolute ones);
- each data file equals this experiment's generated file apart from its
  first line, the generator's comment;
- each blackbox library was built after its source last changed, and that
  source equals blackboxes/<name>.cpp byte for byte;
- the 300 s runs are exactly the cells of bench.py's long run set.

It writes results/study/records.jsonl (not in git). The records carry
each solution's time and objective but not its values, so the study's
validator, which ran with every run, is the only check of those solutions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from transitions import bench

DEFAULT_SOURCE = Path("/Users/zayenz/minizinc/projects/blackbox-showcases/study/results")
CAMPAIGNS = ["campaign-1", "pass2"]
RECORDS = bench.RESULTS / "study" / "records.jsonl"
# The study's transitions directory, relative to its results directory.
STUDY_DIR = Path("../transitions")

EFFORT = {"gecode": "nodes", "chuffed": "nodes", "huub": "failures", "cpsat": "failures"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _model_text(path: Path) -> str:
    """A model without comments, layout or the blackbox library line."""
    lines = []
    for line in path.read_text().splitlines():
        line = line.split("%", 1)[0].strip()
        if not line or line.startswith('include "blackbox_libs.mzn"'):
            continue
        lines.append(line)
    text = " ".join(lines)
    text = re.sub(r"\s+", " ", text)
    # The library argument: a resolved relative path in the study, a name here.
    return re.sub(
        r"blackbox_dll\((mzn_resolve_blackbox_source\([^)]*\)|[^,]*),", "blackbox_dll(LIB,", text
    )


def ours(study_file: str) -> Path:
    """This experiment's counterpart of a file the study's command line names."""
    p = Path(study_file)
    if p.parts[0] == "models":
        return bench.MODELS_DIR / p.name
    if p.parts[0] == "instances":
        return bench.GENERATED / p.parts[1] / p.name
    raise ValueError(f"no counterpart for {study_file}")


def _check_library(lib: Path) -> list[str]:
    """A study library binary: built after its source, which equals ours byte for byte."""
    stem = lib.name.removeprefix("lib").split(".")[0]
    src = lib.parent.parent / f"{stem}.cpp"
    mine = bench.HERE / "blackboxes" / f"{stem}.cpp"
    if src.stat().st_mtime > lib.stat().st_mtime:
        return [f"{lib}: older than {src}"]
    if src.read_bytes() != mine.read_bytes():
        return [f"{src}: differs from {mine}"]
    return []


def check(records: list[dict], study_dir: Path) -> list[str]:
    problems = []
    checked: set[str] = set()
    for r in records:
        for name, digest in r["identity"]["digests"].items():
            if name in checked or name.endswith(".py"):
                continue
            checked.add(name)
            theirs = study_dir / name
            if _sha256(theirs) != digest:
                problems.append(f"{name}: changed in the study since it ran")
                continue
            if name.startswith("blackbox/lib/"):
                problems += _check_library(theirs)
                continue
            mine = ours(name)
            if not mine.exists():
                problems.append(f"{name}: {mine} is not built (run make_instances.py)")
            elif name.endswith(".mzn"):
                if _model_text(theirs) != _model_text(mine):
                    problems.append(f"{name}: differs from {mine}")
            elif theirs.read_text().split("\n", 1)[1] != mine.read_text().split("\n", 1)[1]:
                problems.append(f"{name}: differs from {mine}")
    return problems


def configuration(r: dict) -> str:
    return "gecode-lns" if r["search"] == "lns" else f"{r['solver']}-{r['search']}"


def limit(r: dict) -> int:
    return int(r["identity"]["time_limit_s"])


def run_set(r: dict) -> str:
    if limit(r) == bench.run_sets()["long"].timeout_s:
        return "long"
    if r["config"] == "bb-pwl-coarse":
        return "coarse"
    if r["search"] == "lns":
        return "lns"
    return r["labels"]["family"]


def load(path: Path = RECORDS) -> pd.DataFrame:
    """The imported runs, in the collector's columns (common/collect.py)."""
    if not path.exists():
        return pd.DataFrame()
    rows = []
    for line in path.read_text().splitlines():
        r = json.loads(line)
        effort = r[EFFORT[r["solver"]]]
        outcome = {"solved": "solved", "timeout": "limit"}.get(r["outcome"], r["outcome"])
        if r["valid"] is False:
            outcome = "invalid"
        rows.append(
            {
                "problem": r["instance"],
                "model_key": r["config"],
                "configuration": configuration(r),
                "run_set": run_set(r),
                "limit_s": limit(r),
                "status": r["status"],
                "objective": r["objective"],
                "time_s": r["wall_s_median"],
                "flat_time_s": r["flat_time_s"],
                "solve_time_s": r["solve_time_s_median"],
                "nodes": r["nodes"],
                "failures": r["failures"],
                "effort": effort,
                "outcome": outcome,
                "solved_within_limit": r["solved_within_limit"],
                "valid": r["valid"] if r["valid"] is not None else None,
                "invalid_reason": None if r["valid"] is not False else r["validation"],
                "peak_rss_mb": np.nan,
                "source": r.get("campaign", "campaign-1"),
            }
        )
    return pd.DataFrame(rows)


def done(path: Path = RECORDS) -> set[tuple[str, str, str, int]]:
    """(problem, model key, configuration, limit in seconds) of every imported run."""
    t = load(path)
    if t.empty:
        return set()
    return set(
        zip(t["problem"], t["model_key"], t["configuration"], t["limit_s"].astype(int), strict=True)
    )


def check_long(records: list[dict]) -> list[str]:
    """The 300 s records against the long run set's cells."""
    spec = bench.run_sets()["long"]
    theirs = {
        (r["instance"], r["config"], configuration(r))
        for r in records
        if limit(r) == spec.timeout_s
    }
    mine = {(i, m, s) for s, rows in spec.cells.items() for i, m in rows}
    return [f"{c}: in the study's long runs, not in bench.LONG" for c in sorted(theirs - mine)] + [
        f"{c}: in bench.LONG, not in the study's long runs" for c in sorted(mine - theirs)
    ]


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--from", dest="source", type=Path, default=DEFAULT_SOURCE)
    args = p.parse_args()

    records = []
    for campaign in CAMPAIGNS:
        lines = (args.source / campaign / "records.jsonl").read_text().splitlines()
        for r in map(json.loads, filter(str.strip, lines)):
            if r.get("problem") == "transitions":
                records.append(r | {"campaign": campaign})
    problems = check(records, (args.source / STUDY_DIR).resolve()) + check_long(records)
    for line in problems:
        print(f"FAIL {line}")
    if problems:
        raise SystemExit(1)
    RECORDS.parent.mkdir(parents=True, exist_ok=True)
    RECORDS.write_text("".join(json.dumps(r) + "\n" for r in records))
    files = {n for r in records for n in r["identity"]["digests"] if not n.endswith(".py")}
    counts = ", ".join(f"{sum(r['campaign'] == c for r in records)} from {c}" for c in CAMPAIGNS)
    print(f"imported {len(records)} runs ({counts}) to {RECORDS}")
    print(f"{len(files)} files match this experiment's")


if __name__ == "__main__":
    main()
