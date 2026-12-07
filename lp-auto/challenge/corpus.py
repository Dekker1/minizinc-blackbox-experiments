#!/usr/bin/env python3
"""The MiniZinc Challenge corpus: fetch it at a pinned commit and list its instances.

    uv run python lp-auto/challenge/corpus.py fetch
    uv run python lp-auto/challenge/corpus.py list --years 2024 2025

The corpus is the MiniZinc Challenge archive (URL, at COMMIT), checked out
into lp-auto/challenge/corpus/, which git ignores. Each problem has its own
licence; `licence` reports the LICENSE file of a problem's directory, if any.

An instance is a (model, data) pair. A problem directory holds either one
model and its data files (.dzn or .json, possibly in a subdirectory), or
several models and no data, each model then an instance on its own. The
dummy `empty.mzn` of some 2013 problems is not an instance.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "corpus"
URL = "https://github.com/MiniZinc/mzn-challenge.git"
COMMIT = "7639931e89b6b8bba48ef129d52fba866bc36702"  # 2026-11-24, "Add data files for 2026"
DATA_SUFFIXES = (".dzn", ".json")
NOT_INSTANCES = {"empty.mzn"}


@dataclass(frozen=True)
class Instance:
    year: int
    problem: str
    model: str  # path relative to CORPUS
    data: str  # path relative to CORPUS, or "" for a model-only instance
    licence: str  # path of the problem's LICENSE file relative to CORPUS, or ""

    @property
    def key(self) -> str:
        """A unique, file-name-safe name: year/problem/instance."""
        stem = Path(self.data).stem if self.data else Path(self.model).stem
        return f"{self.year}/{self.problem}/{stem}"


def digest(inst: Instance) -> str:
    """A hash of the instance's model, the .mzn files beside it, and its data.

    The challenge reuses problems: the same model and data can appear in
    several years. Equal digests mean the same instance.
    """
    h = hashlib.sha256()
    model = CORPUS / inst.model
    for path in [model, *sorted(p for p in model.parent.glob("*.mzn") if p != model)]:
        h.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    if inst.data:
        h.update((CORPUS / inst.data).read_bytes())
    return h.hexdigest()


def fetch() -> None:
    """Check out COMMIT into CORPUS (a shallow fetch of that one commit)."""
    if not (CORPUS / ".git").exists():
        subprocess.run(["git", "init", "-q", str(CORPUS)], check=True)
        subprocess.run(["git", "-C", str(CORPUS), "remote", "add", "origin", URL], check=True)
    head = subprocess.run(
        ["git", "-C", str(CORPUS), "rev-parse", "HEAD"], check=False, capture_output=True, text=True
    ).stdout.strip()
    if head != COMMIT:
        subprocess.run(
            ["git", "-C", str(CORPUS), "fetch", "-q", "--depth", "1", "origin", COMMIT], check=True
        )
        subprocess.run(["git", "-C", str(CORPUS), "checkout", "-q", COMMIT], check=True)
    check()


def check() -> None:
    """Fail unless CORPUS is a clean checkout of COMMIT."""
    head = subprocess.run(
        ["git", "-C", str(CORPUS), "rev-parse", "HEAD"], check=False, capture_output=True, text=True
    ).stdout.strip()
    if head != COMMIT:
        raise SystemExit(f"{CORPUS} is at {head or 'nothing'}, not {COMMIT}: run corpus.py fetch")
    dirty = subprocess.run(
        ["git", "-C", str(CORPUS), "status", "--porcelain"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise SystemExit(f"{CORPUS} has local changes:\n{dirty}")


def problem_instances(year: int, problem_dir: Path) -> list[Instance]:
    """The instances of one problem directory (see the module docstring)."""
    rel = lambda p: str(p.relative_to(CORPUS))
    models = sorted(
        p for p in problem_dir.glob("*.mzn") if p.name not in NOT_INSTANCES and p.is_file()
    )
    data = sorted(p for p in problem_dir.rglob("*") if p.suffix in DATA_SUFFIXES and p.is_file())
    licence = next((rel(p) for p in sorted(problem_dir.glob("LICENSE*"))), "")
    if not models:
        return []
    if data:
        if len(models) != 1:
            raise ValueError(f"{problem_dir}: several models and data files; which pairs?")
        return [Instance(year, problem_dir.name, rel(models[0]), rel(d), licence) for d in data]
    return [Instance(year, problem_dir.name, rel(m), "", licence) for m in models]


def instances(years: list[int] | None = None) -> list[Instance]:
    """Every instance of the selected years (all years by default), in a fixed order."""
    out = []
    for year_dir in sorted(CORPUS.glob("20[0-9][0-9]")):
        year = int(year_dir.name)
        if years and year not in years:
            continue
        for problem_dir in sorted(p for p in year_dir.iterdir() if p.is_dir()):
            out += problem_instances(year, problem_dir)
    keys = [i.key for i in out]
    if len(set(keys)) != len(keys):
        raise ValueError("two instances share a key")
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch", help="check out the pinned corpus")
    ls = sub.add_parser("list", help="write the instances as CSV to stdout")
    ls.add_argument("--years", type=int, nargs="+")
    args = p.parse_args()
    if args.cmd == "fetch":
        fetch()
        print(f"{CORPUS} at {COMMIT}")
    else:
        check()
        rows = instances(args.years)
        w = csv.DictWriter(sys.stdout, fieldnames=["key", *asdict(rows[0]).keys()])
        w.writeheader()
        for i in rows:
            w.writerow({"key": i.key, **asdict(i)})


if __name__ == "__main__":
    main()
