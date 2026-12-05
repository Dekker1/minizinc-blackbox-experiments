#!/usr/bin/env python3
"""Write the small p-dispersion instances of the cross-check, and the instance files.

    uv run python dispersion/instances/generate.py            # instances/small/
    uv run python dispersion/instances/generate.py --check    # compare with the committed files

Two classes, after the MDPLIB classes of the ModRef 2026 corpus
(projects/p-dispersion-blackbox/instances/paper):

* euclid:  n sites at distinct integer points of [0, 1000]^2, rounded
           Euclidean distances (like GKD).
* uniform: symmetric distances drawn uniformly from 0..1000 (like MDG-b).

Requirements follow the corpus: each pair of positions gets a strict
requirement r drawn uniformly from 0 .. max_distance div 8, stored inclusive
as r + 1. Each instance has its own random stream, seeded from its class,
size and seed, so adding instances never changes existing ones. The small set
is n = 12, 16 and 20 with p = 4, 5 and 6, both classes, seeds 1 and 2.

Each instance <stem> is written as four files (`write`, which
published.py uses too):

* <stem>.dzn      MiniZinc data for models/pdispersion.mzn
* <stem>.bb.dzn   distance_file for the blackbox models: the absolute path of
                  <stem>.dist, so it is not in git and is written on each machine
* <stem>.dist     the distance matrix, binary: b"PDD1", int32 n, n*n int32 LE
* <stem>.json     n, p, class, seed, and the requirement matrix (for validate.py)
"""

from __future__ import annotations

import argparse
import json
import math
import random
import struct
import sys
import tempfile
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMALL = HERE / "small"
COORD = 1000
MAX_UNIFORM = 1000
SMALL_SIZES = ((12, 4), (16, 5), (20, 6))
# The files of an instance that are in git; .bb.dzn holds a machine's path.
COMMITTED = (".dzn", ".dist", ".json")


def euclid(rng: random.Random, n: int) -> list[list[int]]:
    points: set[tuple[int, int]] = set()
    while len(points) < n:
        points.add((rng.randint(0, COORD), rng.randint(0, COORD)))
    pts = sorted(points)
    rng.shuffle(pts)
    return [
        [math.floor(math.hypot(ax - bx, ay - by) + 0.5) for (bx, by) in pts] for (ax, ay) in pts
    ]


def uniform(rng: random.Random, n: int) -> list[list[int]]:
    d = [[0] * n for _ in range(n)]
    for a in range(n):
        for b in range(a + 1, n):
            d[a][b] = d[b][a] = rng.randint(0, MAX_UNIFORM)
    return d


GENERATORS = {"euclid": euclid, "uniform": uniform}


def requirements(rng: random.Random, p: int, max_distance: int) -> list[list[int]]:
    top = max_distance // 8
    r = [[0] * p for _ in range(p)]
    for i in range(p):
        for j in range(i + 1, p):
            r[i][j] = r[j][i] = rng.randint(0, top) + 1
    return r


def checksum(d: list[list[int]]) -> int:
    """The checksum pdisp-bb.mzn and pdisp-bbpair.mzn compute, and the library checks."""
    n = len(d)
    return sum(
        d[a - 1][b - 1] * ((7919 * a + 104729 * b) % 1000003)
        for a in range(1, n + 1)
        for b in range(1, n + 1)
    )


def write_bb(out: Path, stem: str) -> None:
    """The blackbox models' data file: the absolute path of the distance file."""
    (out / f"{stem}.bb.dzn").write_text(f'distance_file = "{(out / f"{stem}.dist").resolve()}";\n')


def write(
    out: Path, stem: str, cls: str, seed: int, d: list[list[int]], r: list[list[int]]
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    n, p = len(d), len(r)
    rows = ",\n".join("|" + ",".join(map(str, row)) for row in d)
    reqs = ",\n".join("|" + ",".join(map(str, row)) for row in r)
    (out / f"{stem}.dzn").write_text(
        f"% {cls} instance, n = {n}, p = {p}, seed {seed} (instances/generate.py)\n"
        f"n_sites = {n};\nn_selected = {p};\n"
        f"distance = [{rows}|];\nrequirement = [{reqs}|];\n"
    )
    flat = array("i", (v for row in d for v in row))
    if sys.byteorder != "little":
        flat.byteswap()
    with open(out / f"{stem}.dist", "wb") as f:
        f.write(b"PDD1" + struct.pack("<i", n))
        flat.tofile(f)
    (out / f"{stem}.json").write_text(
        json.dumps(
            {
                "stem": stem,
                "class": cls,
                "seed": seed,
                "n_sites": n,
                "n_selected": p,
                "max_distance": max(map(max, d)),
                "checksum": checksum(d),
                "requirement": r,
            }
        )
    )
    write_bb(out, stem)


def make(out: Path, cls: str, n: int, p: int, seed: int) -> str:
    rng = random.Random(f"{cls}/{n}/{p}/{seed}")
    d = GENERATORS[cls](rng, n)
    r = requirements(rng, p, max(map(max, d)))
    stem = f"{cls}-n{n}-p{p}-s{seed}"
    write(out, stem, cls, seed, d, r)
    return stem


def small(out: Path = SMALL) -> list[str]:
    return [
        make(out, cls, n, p, seed) for cls in GENERATORS for n, p in SMALL_SIZES for seed in (1, 2)
    ]


def check() -> list[str]:
    """Regenerate the small set elsewhere; the files that differ from instances/small."""
    with tempfile.TemporaryDirectory() as tmp:
        stems = small(Path(tmp))
        problems = []
        for stem in stems:
            for ext in COMMITTED:
                mine, fresh = SMALL / f"{stem}{ext}", Path(tmp) / f"{stem}{ext}"
                if not mine.exists() or mine.read_bytes() != fresh.read_bytes():
                    problems.append(f"{mine.name} differs from a fresh copy")
        extra = {f.name for f in SMALL.iterdir() if f.suffix in (".dzn", ".dist", ".json")}
        extra -= {f"{s}{e}" for s in stems for e in (*COMMITTED, ".bb.dzn")}
        problems += [f"{name}: not generated" for name in sorted(extra)]
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    if args.check:
        problems = check()
        for line in problems:
            print(f"FAIL {line}")
        if problems:
            raise SystemExit(1)
        print("instances/small matches a fresh copy")
        return
    for stem in small():
        print(stem)


if __name__ == "__main__":
    main()
