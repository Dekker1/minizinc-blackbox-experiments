#!/usr/bin/env python3
"""Import the showcase study's fixed-energy runs, so they are not run again.

    uv run python energy/study.py                    # from the default study checkout
    uv run python energy/study.py --from <results directory>

The study (blackbox-showcases/study) ran 212 of this experiment's runs in
campaign 1, at 60 s, and 24 more in its second pass, at 300 s, on the same
models and data and the solver builds that software/ pins: MiniZinc 2.11.0,
Chuffed 0.14.0 and the Huub and CP-SAT proofs of concept. It ran Gecode 6.6.1
instead of the pinned 6.6.2, which explores the same search trees on this
experiment's cross-check. bench.py's `gaps` runs only the rest, and
analysis.py joins the two.

The import keeps the energy records and checks, before writing them, that
the runs are this experiment's runs:

- every model, search and instance file a record names still has the digest
  the record holds, so the study files are the ones that ran;
- each model or search file equals this experiment's copy apart from
  comments, layout and the line that names the blackbox library (the study
  named a path relative to the model, this repository an absolute one);
- each instance file equals this experiment's byte for byte;
- the blackbox library was built after its source last changed, and that
  source equals blackboxes/energy_bb.cpp apart from comments and layout;
- the record's solver, search and flags are those of one of bench.py's
  configurations, and its model is one of bench.py's models.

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

from energy import bench

DEFAULT_SOURCE = Path("/Users/zayenz/minizinc/projects/blackbox-showcases/study/results")
CAMPAIGNS = ["campaign-1", "pass2"]
RECORDS = bench.RESULTS / "study" / "records.jsonl"
# The study's energy directory, relative to its results directory.
STUDY_DIR = Path("../energy")
LIBRARY_SOURCES = ["energy_bb.cpp"]

EFFORT = {"gecode": "nodes", "chuffed": "nodes", "huub": "failures", "cpsat": "failures"}
SOLVER_IDS = {"gecode": "GECODE", "chuffed": "CHUFFED", "huub": "HUUB", "cpsat": "CPSAT"}
# The study's search names, by family, to bench.py's.
SEARCH = {
    "positions": "pos",
    "sched-starts": "pos",
    "wdeg": "wdeg",
    "sched-wdeg": "wdeg",
    "shapes": "shapes",
    "sched-shapes": "shapes",
}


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
    text = re.sub(r"\s+", " ", " ".join(lines))
    # The library argument: a relative path in the study, a name here.
    return re.sub(r"blackbox_dll\(\s*[^,]*,", "blackbox_dll(LIB,", text)


def _code_text(path: Path) -> str:
    """C++ source without comments or layout (the source has no '//' in strings)."""
    text = re.sub(r"/\*.*?\*/", " ", path.read_text(), flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", " ", text)
    # Whitespace matters only between two word characters.
    text = re.sub(r"\s*([^\w\s])\s*", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def ours(study_file: str) -> Path:
    """This experiment's counterpart of a file the study's command line names."""
    p = Path(study_file)
    if p.parts[0] in ("models", "instances"):
        return bench.HERE / p
    raise ValueError(f"no counterpart for {study_file}")


def _check_library(lib: Path) -> list[str]:
    """The study's library: built after its source, which equals ours."""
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
    """bench.py's configuration for a record's solver, search and flags."""
    command = r["identity"]["command"]
    free = "-f" in command or "--free-search" in command
    restart = "--restart" in command
    search = SEARCH[r["search"]]
    for name, s in bench.SETTINGS.items():
        solver = getattr(bench.solvers, SOLVER_IDS[r["solver"]])
        if (s.solver, s.search, s.free, "restart" in s.flags) == (solver, search, free, restart):
            return name
    raise ValueError(f"{r['id']}: no configuration for {r['solver']} {r['search']} {command}")


def model_key(r: dict) -> str:
    return bench.model_key(r["labels"]["model"] + ".mzn")


def instance(r: dict) -> str:
    return r["instance"]


def limit(r: dict) -> int:
    return int(r["identity"]["time_limit_s"])


def check(records: list[dict], study_dir: Path) -> list[str]:
    problems = []
    checked: set[str] = set()
    for r in records:
        try:
            config, key = configuration(r), model_key(r)
            if bench.MODELS[bench.family(instance(r))][key] != r["labels"]["model"] + ".mzn":
                problems.append(f"{r['id']}: model {r['labels']['model']} of the other family")
            if config.startswith("gecode") or "-pos" in config:
                search = bench.SEARCHES[bench.SETTINGS[config].search][bench.family(instance(r))]
                if f"models/{search}" not in r["identity"]["digests"]:
                    problems.append(f"{r['id']}: does not use {search}")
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
            if r.get("problem") == "energy":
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
