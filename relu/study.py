#!/usr/bin/env python3
"""Import the showcase study's ReLU runs, so they are not run again.

    uv run python relu/study.py                    # from the default study checkout
    uv run python relu/study.py --from <results directory>

The study (blackbox-showcases/study) ran many of this experiment's runs in
campaign 1, at 50 s, and the long run set in its second pass, at 300 s, on the same
models and data and the solver builds that software/ pins: MiniZinc 2.11.0,
Chuffed 0.14.0 and the Huub and CP-SAT proofs of concept. It ran Gecode 6.6.1
instead of the pinned 6.6.2, which explores the same search trees on this
experiment's cross-check. bench.py's `gaps` runs only the rest, and
analysis.py joins the two.

The import keeps the ReLU records and checks, before writing them, that the
runs are this experiment's runs:

- every model, search, network and instance file a record names still has the
  digest the record holds, so the study files are the ones that ran;
- each model or search file equals this experiment's copy apart from comments,
  layout and the line that names the blackbox library (the study resolved a
  relative path, this repository writes an absolute one);
- each network and instance file equals this experiment's byte for byte;
- the blackbox library was built after its sources last changed, and those
  sources are, apart from comments and layout, the ones this experiment's
  blackbox started from (SOURCE_DIGESTS).

It writes results/study/records.jsonl (not in git). The records carry each
solution's time and objective but not its values, so the study's validator,
which ran with every run, is the only check of those solutions.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from common import study
from relu import bench

CAMPAIGNS = ["campaign-1", "pass2"]
RECORDS = bench.RESULTS / "study" / "records.jsonl"
# The study's relu directory, relative to its results directory.
STUDY_DIR = Path("../relu")

# common.study.code_digest of each blackbox source this experiment started from,
# recorded so that rewriting a blackbox without changing what it computes does
# not break the import.
SOURCE_DIGESTS = {
    "nn_bb.cpp": "7e0ec509be8543e8fcf77ee059dbbe16584f83b44257e77fb7f0b80408eea888",
    "nn_core.hpp": "aee378265792a7c3793f811ceeb9fbf88f59a4843fafc3138e71fe3c257c3ae6",
}


def ours(study_file: str) -> Path:
    """This experiment's counterpart of a file the study's command line names."""
    p = Path(study_file)
    if p.parts[0] in ("models", "nets", "instances"):
        return bench.HERE / p
    raise ValueError(f"no counterpart for {study_file}")


def _check_library(lib: Path) -> list[str]:
    """The study's library, against the sources it is built from."""
    return study.check_library(lib, SOURCE_DIGESTS)


def check(records: list[dict], study_dir: Path) -> list[str]:
    return study.check_files(records, study_dir, ours, _check_library)


def model_key(r: dict) -> str:
    return r["config"].removesuffix("-nolazy")


def configuration(r: dict) -> str:
    nolazy = "-nolazy" if r["config"].endswith("-nolazy") else ""
    return f"{r['solver']}{nolazy}-{r['search']}"


def instance(r: dict) -> str:
    return r["instance"].replace("/", "-")


def limit(r: dict) -> int:
    return int(r["identity"]["time_limit_s"])


def load(path: Path = RECORDS) -> pd.DataFrame:
    """The imported runs, in the collector's columns (common/collect.py)."""
    # The study ran no HiGHS, and `highs` shares main's limit, so it is left out.
    run_set = {spec.timeout_s: name for name, spec in bench.run_sets().items() if name != "highs"}
    rows = []
    for r in study.load_records(path):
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
                "effort": r[study.EFFORT[r["solver"]]],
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
    p.add_argument("--from", dest="source", type=Path, default=study.DEFAULT_SOURCE)
    args = p.parse_args()

    records = study.read_records(args.source, CAMPAIGNS, "relu")
    study.report(check(records, (args.source / STUDY_DIR).resolve()))
    study.write_records(records, RECORDS)
    files = {n for r in records for n in r["identity"]["digests"] if not n.endswith(".py")}
    counts = {c: sum(r["campaign"] == c for r in records) for c in CAMPAIGNS}
    print(f"imported {counts} runs to {RECORDS}; {len(files)} files match this experiment's")


if __name__ == "__main__":
    main()
