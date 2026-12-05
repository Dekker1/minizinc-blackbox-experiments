#!/usr/bin/env python3
"""Import the showcase study's p-dispersion runs, so they are not run again.

    uv run python dispersion/study.py                    # from the default study checkout
    uv run python dispersion/study.py --from <results directory>

The study (blackbox-showcases/study) ran this experiment's grid on the
published instances as its campaign disp-pub, at 180 s, with
MiniZinc 2.11.0, Chuffed 0.14.0 and the Huub and CP-SAT proofs of concept
that software/huub and software/or-tools pin. Its Gecode configurations
`gs-*` ran Gecode 6.6.1 with the FlatZinc parser change of Gecode PR 304
(shared array parameters), which Gecode 6.6.2 contains; this experiment takes
them as its Gecode runs. Its `g-tuple` and `g-bbpair` ran unpatched 6.6.1;
they are imported as the configuration `gecode-6.6.1`, which bench.py cannot
run, for the parser's share of the memory. bench.py's `gaps` runs the rest,
and analysis.py joins the two.

The import checks, before writing anything, that the runs are this
experiment's runs:

- every model, instance and library file a record names still has the
  digest the record holds, so the study files are the ones that ran;
- each model equals this experiment's copy apart from comments, layout, the
  include of blackbox_libs.mzn and the library argument (the study named a
  path relative to the model, this repository an absolute one);
- each instance's .dzn, .dist and .json equal this experiment's byte for
  byte (run instances/published.py prepare first), and its .bb.dzn names the
  instance's own distance file;
- the blackbox library was built after its source last changed, and that
  source is, apart from comments and layout, the one this experiment's
  blackbox started from (SOURCE_DIGESTS);
- the record's configuration is one this module maps, and its free-search
  flag is that configuration's.

It writes results/study/records.jsonl (not in git). The records carry each
solution's time and objective but not its values, so the study's validator,
which ran with every run, is the only check of those solutions.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

import pandas as pd

from common import study
from dispersion import bench

CAMPAIGN = "disp-pub"
RECORDS = bench.RESULTS / "study" / "records.jsonl"
# The study's dispersion directory, relative to its results directory.
STUDY_DIR = Path("../dispersion")
# common.study.code_digest of the blackbox source this experiment started from,
# recorded so that rewriting the blackbox without changing what it computes
# does not break the import.
SOURCE_DIGESTS = {
    "pdisp_bb.cpp": "6fb49444db233b52889404c8673c1b0238b3b276854f1eb98a17f1da76f6c095"
}

# The study's configuration: this experiment's configuration and model key.
CONFIGS = {
    "gs-tuple": ("gecode", "tuple"),
    "gs-mindist": ("gecode", "native"),
    "gs-bb": ("gecode", "bb"),
    "gs-bbpair": ("gecode", "bbpair"),
    "g-tuple": ("gecode-6.6.1", "tuple"),
    "g-bbpair": ("gecode-6.6.1", "bbpair"),
    "c-tuple": ("chuffed-free", "tuple"),
    "c-bbpair": ("chuffed-free", "bbpair"),
    "h-tuple": ("huub-free", "tuple"),
    "h-bbpair": ("huub-free", "bbpair"),
    "s-tuple-fixed": ("cpsat", "tuple"),
    "s-bbpair-fixed": ("cpsat", "bbpair"),
}
# The configurations that are not bench.py's, and whether they use free search.
STUDY_ONLY = {"gecode-6.6.1": False}
STUDY_FILE_TO_KEY = {file: key for key, (file, _, _) in bench.MODELS.items()}


def ours(study_file: str) -> Path:
    """This experiment's counterpart of a file the study's records name."""
    p = Path(study_file)
    if p.parts[0] in ("models", "instances"):
        return bench.HERE / p
    raise ValueError(f"no counterpart for {study_file}")


def _distance_file(bb_dzn: Path) -> str:
    m = re.search(r'distance_file\s*=\s*"([^"]*)"', bb_dzn.read_text())
    if not m:
        raise ValueError(f"{bb_dzn}: no distance_file")
    return m.group(1)


def _check_bb(theirs: Path, mine: Path) -> list[str]:
    """Both .bb.dzn files name the distance file of their own instance."""
    problems = []
    stem = theirs.name[: -len(".bb.dzn")]
    for path in (theirs, mine):
        if not mine.exists():
            return [f"{theirs}: no counterpart {mine}"]
        named = Path(_distance_file(path))
        if named.name != f"{stem}.dist":
            problems.append(f"{path}: names {named}, not {stem}.dist")
    if not Path(_distance_file(mine)).is_absolute():
        problems.append(f"{mine}: the distance file is not an absolute path")
    return problems


def _check_library(lib: Path) -> list[str]:
    """The study's library, against the source it is built from."""
    return study.check_library(lib, SOURCE_DIGESTS)


def _file_check(name: str, theirs: Path, mine: Path) -> list[str] | None:
    """A .bb.dzn names its own instance's distance file; other files: the default."""
    return _check_bb(theirs, mine) if name.endswith(".bb.dzn") else None


def configuration(r: dict) -> str:
    return CONFIGS[r["config"]][0]


def model_key(r: dict) -> str:
    return CONFIGS[r["config"]][1]


def _free(name: str) -> bool:
    return STUDY_ONLY[name] if name in STUDY_ONLY else bench.SETTINGS[name].free


def check(records: list[dict], study_dir: Path) -> list[str]:
    """The record-level checks here, then every file through common.study."""
    problems = []
    mapped = []
    for r in records:
        if r["config"] not in CONFIGS:
            problems.append(f"{r['id']}: configuration {r['config']} is not mapped")
            continue
        mapped.append(r)
        name, key = CONFIGS[r["config"]]
        command = r["identity"]["command"]
        free = "-f" in command or "--free-search" in command
        if free != _free(name):
            problems.append(f"{r['id']}: free search {free}, {name} has {_free(name)}")
        model = f"models/{bench.MODELS[key][0]}"
        if model not in r["identity"]["digests"]:
            problems.append(f"{r['id']}: does not run {model}")
    return problems + study.check_files(mapped, study_dir, ours, _check_library, _file_check)


def solver_peak(m: dict) -> tuple[float | None, bool]:
    """The study's peak solver memory, corrected for its runner's fork artefact.

    The study's runner polled the process tree every 0.5 s. While MiniZinc
    starts the solver, one poll can count the forked minizinc, carrying the
    compiler's resident set, as a solver process. Such a peak exceeds the
    2 s trace by the compiler's resident set; it is replaced by the trace
    maximum, a lower bound (the study's analyze.py does the same). Returns
    (peak, corrected).
    """
    peak = m.get("peak_solver_rss_mb")
    trace = m.get("rss_trace") or []
    if peak is None or not trace:
        return peak, False
    tmax = max(s for _, _, s in trace)
    cmax = max(c for _, c, _ in trace)
    if cmax > 0 and peak > tmax and abs((peak - tmax) - cmax) <= 0.05 * cmax + 5:
        return tmax, True
    return peak, False


def load(path: Path = RECORDS) -> pd.DataFrame:
    """The imported runs, in the collector's columns (common/collect.py), plus memory.

    peak_rss_mb is the solver's peak, as the wrapper records it for new runs
    (here polled; see solver_peak). compiler_rss_mb is MiniZinc's peak while
    compiling, which only the study measured. A run whose solver never
    started (MiniZinc was still compiling at the limit, or ran out of memory
    doing so) has no solver peak. `solutions` counts the solutions, as the
    collector does, and `objective_trace` lists each solution's (time,
    objective), for the primal integral.
    """
    rows = []
    for r in study.load_records(path):
        m = r["measurements"][0]
        outcome = {"solved": "solved", "timeout": "limit"}.get(r["outcome"], r["outcome"])
        if r["valid"] is False:
            outcome = "invalid"
        peak, corrected = solver_peak(m)
        started = m.get("solver_seen_s") is not None
        rows.append(
            {
                "problem": r["instance"],
                "model_key": model_key(r),
                "configuration": configuration(r),
                "limit_s": int(r["identity"]["time_limit_s"]),
                "status": r["status"],
                "objective": r["objective"],
                "time_s": r["wall_s_median"],
                "flat_time_s": r["flat_time_s"],
                "solve_time_s": r["solve_time_s_median"],
                "nodes": r["nodes"],
                "failures": r["failures"],
                "outcome": outcome,
                "memout": r["outcome"] == "memout",
                "solved_within_limit": r["solved_within_limit"],
                "valid": r["valid"],
                "invalid_reason": None if r["valid"] is not False else r["validation"],
                "peak_rss_mb": peak if peak is not None and started else math.nan,
                "peak_corrected": corrected,
                "compiler_rss_mb": m.get("peak_compiler_rss_mb"),
                "solver_started": started,
                "solutions": len(r["solutions"]),
                "objective_trace": [
                    (s["time"], s["objective"]) for s in r["solutions"] if s["time"] is not None
                ],
                "load_before": m.get("load_before"),
                "source": CAMPAIGN,
            }
        )
    return pd.DataFrame(rows)


def done(path: Path = RECORDS) -> set[tuple[str, str, str, int]]:
    """(instance, model key, configuration, time limit) of every imported run."""
    t = load(path)
    if t.empty:
        return set()
    cols = ["problem", "model_key", "configuration", "limit_s"]
    return set(t[cols].itertuples(index=False, name=None))


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--from", dest="source", type=Path, default=study.DEFAULT_SOURCE)
    args = p.parse_args()

    lines = (args.source / CAMPAIGN / "records.jsonl").read_text().splitlines()
    expected = set(json.loads((args.source / CAMPAIGN / "config.json").read_text())["expected"])
    records = [r for r in map(json.loads, filter(str.strip, lines)) if r["key"] in expected]
    problems = check(records, (args.source / STUDY_DIR).resolve())
    if len({r["key"] for r in records}) != len(expected):
        problems.append(f"{len(expected)} runs expected, {len(records)} recorded")
    study.report(problems)
    study.write_records(records, RECORDS)
    files = {n for r in records for n in r["identity"]["digests"] if not n.endswith(".py")}
    print(f"imported {len(records)} runs to {RECORDS}; {len(files)} files match this experiment's")


if __name__ == "__main__":
    main()
