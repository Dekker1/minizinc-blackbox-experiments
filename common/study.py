"""What the experiments' study.py share: reading and checking the showcase study's runs.

The showcase study (blackbox-showcases/study) ran many of the configurations
these experiments run. An experiment's study.py imports those runs, so that
bench.py's `gaps` runs only the rest. Before it writes them, it checks that
each run is this experiment's run: every file a record names still has the
digest the record holds, each model equals this experiment's copy apart from
comments and layout, and the blackbox library was built from the sources this
experiment started from.

This module holds the parts that do not depend on the experiment: the digests,
the two normalisers, the library check, the loop over a record's files, and
reading and writing the records. Mapping a record to a configuration, a model
key and an instance stays in each study.py.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path

DEFAULT_SOURCE = Path("/Users/zayenz/minizinc/projects/blackbox-showcases/study/results")

# The effort statistic of each solver, by the study's short solver names
# (common.solvers.EFFORT_STATISTIC, keyed by name instead of id).
EFFORT = {"gecode": "nodes", "chuffed": "nodes", "huub": "failures", "cpsat": "failures"}

# A check of one study file against this experiment's counterpart: the
# problems found, or None to fall back on the default comparison.
FileCheck = Callable[[str, Path, Path], list[str] | None]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def model_text(path: Path) -> str:
    """A model without comments, layout or the blackbox library line.

    Include items are sorted (zincite sorts them; their order has no meaning).
    The library argument of blackbox_dll is replaced, since the study named a
    path relative to the model and this repository names an absolute one.
    """
    includes, lines = [], []
    for line in path.read_text().splitlines():
        line = line.split("%", 1)[0].strip()
        if not line or line.startswith('include "blackbox_libs.mzn"'):
            continue
        (includes if line.startswith("include ") else lines).append(line)
    text = re.sub(r"\s+", " ", " ".join(sorted(includes) + lines))
    text = re.sub(
        r"blackbox_dll\(\s*(mzn_resolve_blackbox_source\([^)]*\)|[^,]*),", "blackbox_dll(LIB,", text
    )
    # Whitespace matters only between two word characters, and a trailing
    # comma before a closing bracket is layout.
    text = re.sub(r"\s*([^\w\s])\s*", r"\1", text)
    return re.sub(r",([\])])", r"\1", text)


def code_text(path: Path) -> str:
    """C++ source without comments or layout (the sources have no '//' in strings)."""
    text = re.sub(r"/\*.*?\*/", " ", path.read_text(), flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", " ", text)
    text = re.sub(r"\s*([^\w\s])\s*", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def code_digest(path: Path) -> str:
    """The digest of a C++ source without comments or layout."""
    return hashlib.sha256(code_text(path).encode()).hexdigest()


def check_library(lib: Path, sources: dict[str, str]) -> list[str]:
    """A study library: built after its sources, which are the ones recorded.

    `sources` maps each source file, next to the library's lib/ directory, to
    the `code_digest` of the source this experiment's blackbox started from.
    The digests are recorded rather than computed from blackboxes/, so that
    rewriting a blackbox without changing what it computes does not break the
    import.
    """
    problems = []
    for name, digest in sources.items():
        src = lib.parent.parent / name
        if src.stat().st_mtime > lib.stat().st_mtime:
            problems.append(f"{lib}: older than {src}")
        elif code_digest(src) != digest:
            problems.append(f"{src}: not the source this experiment's blackbox started from")
    return problems


def check_files(
    records: list[dict],
    study_dir: Path,
    counterpart: Callable[[str], Path],
    library: Callable[[Path], list[str]],
    file_check: FileCheck | None = None,
) -> list[str]:
    """Every file the records name: unchanged in the study, and equal to ours.

    `counterpart` maps a study file to this experiment's; `library` checks a
    file under blackbox/lib/. Models are compared with `model_text`, other
    files byte for byte, unless `file_check` returns its own verdict.
    """
    problems = []
    checked: set[str] = set()
    for r in records:
        for name, digest in r["identity"]["digests"].items():
            if name in checked or name.endswith(".py"):
                continue
            checked.add(name)
            theirs = study_dir / name
            if sha256(theirs) != digest:
                problems.append(f"{name}: changed in the study since it ran")
                continue
            if name.startswith("blackbox/lib/"):
                problems += library(theirs)
                continue
            try:
                mine = counterpart(name)
            except ValueError as e:
                problems.append(f"{name}: {e}")
                continue
            verdict = file_check(name, theirs, mine) if file_check else None
            if verdict is not None:
                problems += verdict
            elif not mine.exists():
                problems.append(f"{name}: no counterpart {mine}")
            elif name.endswith(".mzn"):
                if model_text(theirs) != model_text(mine):
                    problems.append(f"{name}: differs from {mine}")
            elif theirs.read_bytes() != mine.read_bytes():
                problems.append(f"{name}: differs from {mine}")
    return problems


def read_records(source: Path, campaigns: list[str], problem: str) -> list[dict]:
    """The study's records of one problem, each tagged with its campaign."""
    records = []
    for campaign in campaigns:
        lines = (source / campaign / "records.jsonl").read_text().splitlines()
        for r in map(json.loads, filter(str.strip, lines)):
            if r.get("problem") == problem:
                records.append(r | {"campaign": campaign})
    return records


def write_records(records: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def load_records(path: Path) -> list[dict]:
    """The imported records; none when the import has not run."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def report(problems: list[str]) -> None:
    """Print each problem, and stop when there is any."""
    for line in problems:
        print(f"FAIL {line}")
    if problems:
        raise SystemExit(1)
