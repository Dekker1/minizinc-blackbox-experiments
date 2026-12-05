#!/usr/bin/env python3
"""Import the showcase study's square-packing runs, so they are not run again.

    uv run python packing/study.py                    # from the default study checkout
    uv run python packing/study.py --from <results directory>

The study (blackbox-showcases/study) ran 205 of this experiment's runs in
campaign 1, at 60 s, 14 more in its second pass and 33 partridge runs, both
at 300 s, on the same models and data and the solver builds that software/
pins: MiniZinc 2.11.0, Chuffed 0.14.0 and the Huub and CP-SAT proofs of
concept. It ran Gecode 6.6.1 instead of the pinned 6.6.2, which explores the
same search trees on this experiment's cross-check. bench.py's `gaps` runs
only the rest, and analysis.py joins the two.

The import keeps the packing records and checks, before writing them, that
the runs are this experiment's runs:

- every model, search and instance file a record names still has the digest
  the record holds, so the study files are the ones that ran;
- each model or search file equals this experiment's copy apart from
  comments, layout, the include of blackbox_libs.mzn and the library
  argument (the study named a path relative to the model, this repository
  an absolute one);
- each instance file equals this experiment's byte for byte;
- the blackbox library was built after its sources last changed, and those
  sources equal blackboxes/ apart from comments and layout;
- the record's solver and free-search flag are those of one of bench.py's
  configurations, its model is one of bench.py's models, and its search is
  the one bench.py uses for the instance's family.

It writes results/study/records.jsonl (not in git). The records carry each
solution's time and objective but not its values, so the study's validator,
which ran with every run, is the only check of those solutions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from packing import bench

DEFAULT_SOURCE = Path("/Users/zayenz/minizinc/projects/blackbox-showcases/study/results")
CAMPAIGNS = ["campaign-1", "pass2", "partridge-300"]
RECORDS = bench.RESULTS / "study" / "records.jsonl"
# The study's packing directory, relative to its results directory.
STUDY_DIR = Path("../packing")
LIBRARY_SOURCES = ["packing_bb.cpp", "packing_core.hpp"]

EFFORT = {"gecode": "nodes", "chuffed": "nodes", "huub": "failures", "cpsat": "failures"}
SOLVER_IDS = {"gecode": "GECODE", "chuffed": "CHUFFED", "huub": "HUUB", "cpsat": "CPSAT"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _model_text(path: Path) -> str:
    """A model without comments, layout or the blackbox library line.

    Include items are sorted (zincite sorts them; their order has no meaning).
    """
    includes, lines = [], []
    for line in path.read_text().splitlines():
        line = line.split("%", 1)[0].strip()
        if not line or line.startswith('include "blackbox_libs.mzn"'):
            continue
        (includes if line.startswith("include ") else lines).append(line)
    text = re.sub(r"\s+", " ", " ".join(sorted(includes) + lines))
    # The library argument: a relative path in the study, a name here.
    text = re.sub(r"blackbox_dll\(\s*[^,]*,", "blackbox_dll(LIB,", text)
    # Whitespace matters only between two word characters, and a trailing
    # comma before a closing bracket is layout.
    text = re.sub(r"\s*([^\w\s])\s*", r"\1", text)
    return re.sub(r",([\])])", r"\1", text)


def _code_text(path: Path) -> str:
    """C++ source without comments or layout (the source has no '//' in strings)."""
    text = re.sub(r"/\*.*?\*/", " ", path.read_text(), flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", " ", text)
    text = re.sub(r"\s*([^\w\s])\s*", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def ours(study_file: str) -> Path:
    """This experiment's counterpart of a file the study's command line names."""
    p = Path(study_file)
    if p.parts[0] in ("models", "instances"):
        return bench.HERE / p
    raise ValueError(f"no counterpart for {study_file}")


def _check_library(lib: Path) -> list[str]:
    """The study's library: built after its sources, which equal ours."""
    problems = []
    for name in LIBRARY_SOURCES:
        src = lib.parent.parent / name
        mine = bench.HERE / "blackboxes" / name
        if src.stat().st_mtime > lib.stat().st_mtime:
            problems.append(f"{lib}: older than {src}")
        elif _code_text(src) != _code_text(mine):
            problems.append(f"{src}: differs from {mine}")
    return problems


def configuration(r: dict) -> str:
    """bench.py's configuration for a record's solver and free-search flag."""
    command = r["identity"]["command"]
    free = "-f" in command or "--free-search" in command
    solver = getattr(bench.solvers, SOLVER_IDS[r["solver"]])
    for name, s in bench.SETTINGS.items():
        if (s.solver, s.free) == (solver, free):
            return name
    raise ValueError(f"{r['id']}: no configuration for {r['solver']} {command}")


def model_key(r: dict) -> str:
    return bench.model_key(r["config"] + ".mzn")


def instance(r: dict) -> str:
    return r["instance"]


def limit(r: dict) -> int:
    return int(r["identity"]["time_limit_s"])


def check(records: list[dict], study_dir: Path) -> list[str]:
    problems = []
    checked: set[str] = set()
    for r in records:
        try:
            configuration(r)
            model_key(r)
            search = bench.FAMILY_SEARCH[bench.family(instance(r))]
            if r["search"] != search:
                problems.append(f"{r['id']}: search {r['search']}, bench.py uses {search}")
            if f"models/search-{search}.mzn" not in r["identity"]["digests"]:
                problems.append(f"{r['id']}: does not use search-{search}.mzn")
        except (KeyError, ValueError) as e:
            problems.append(f"{r['id']}: {e}")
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
                problems.append(f"{name}: no counterpart {mine}")
            elif name.endswith(".mzn"):
                if _model_text(theirs) != _model_text(mine):
                    problems.append(f"{name}: differs from {mine}")
            elif theirs.read_bytes() != mine.read_bytes():
                problems.append(f"{name}: differs from {mine}")
    return problems


def load(path: Path = RECORDS) -> pd.DataFrame:
    """The imported runs, in the collector's columns (common/collect.py)."""
    if not path.exists():
        return pd.DataFrame()
    run_set = {spec.timeout_s: name for name, spec in bench.run_sets().items()}
    rows = []
    for line in path.read_text().splitlines():
        r = json.loads(line)
        outcome = {"solved": "solved", "timeout": "limit"}.get(r["outcome"], r["outcome"])
        if r["valid"] is False:
            outcome = "invalid"
        # A run without a solution has nothing to validate: the study records
        # valid as None, as the collector does when there is no validator.
        rows.append(
            {
                "problem": instance(r),
                "model_key": model_key(r),
                "configuration": configuration(r),
                "run_set": run_set[limit(r)],
                "limit_s": limit(r),
                "status": r["status"],
                "objective": r["objective"],
                "time_s": r["wall_s_median"],
                "flat_time_s": r["flat_time_s"],
                "solve_time_s": r["solve_time_s_median"],
                "nodes": r["nodes"],
                "failures": r["failures"],
                "effort": r[EFFORT[r["solver"]]],
                "outcome": outcome,
                "solved_within_limit": r["solved_within_limit"],
                "valid": r["valid"],
                "invalid_reason": None if r["valid"] is not False else r["validation"],
                "peak_rss_mb": np.nan,
                "source": r["campaign"],
            }
        )
    return pd.DataFrame(rows)


def done(path: Path = RECORDS) -> set[tuple[str, str, str, int]]:
    """(instance, model key, configuration, time limit) of every imported run."""
    t = load(path)
    if t.empty:
        return set()
    return set(zip(t["problem"], t["model_key"], t["configuration"], t["limit_s"], strict=True))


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
            if r.get("problem") == "packing":
                records.append(r | {"campaign": campaign})
    problems = check(records, (args.source / STUDY_DIR).resolve())
    for line in problems:
        print(f"FAIL {line}")
    if problems:
        raise SystemExit(1)
    RECORDS.parent.mkdir(parents=True, exist_ok=True)
    RECORDS.write_text("".join(json.dumps(r) + "\n" for r in records))
    files = {n for r in records for n in r["identity"]["digests"] if not n.endswith(".py")}
    counts = {c: sum(r["campaign"] == c for r in records) for c in CAMPAIGNS}
    print(f"imported {counts} runs to {RECORDS}; {len(files)} files match this experiment's")


if __name__ == "__main__":
    main()
