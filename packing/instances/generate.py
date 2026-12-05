#!/usr/bin/env python3
"""Write the packing experiment's instances, or check the committed ones.

    uv run python packing/instances/generate.py            # write every instance
    uv run python packing/instances/generate.py --check    # compare with the committed files

* sq-nN.dzn: consecutive squares 1..N into the smallest enclosing square
  (OEIS A005842). The board side is that of a next-fit-decreasing shelf
  packing, a feasible upper bound found without solving.
* partridge-nN.dzn: minimizing partridge packing of size N (k squares of
  size k for k = 1..N), board side 2 T_N as in the zayenz.se post's model.
* rect-nN-WxH.dzn: consecutive squares 1..N into the fixed W x H rectangle
  (decision problem); the list RECTANGLES below gives the pairs and the
  expected answer (from the literature, see ../SOURCES.md).
* known.json: the known optimum of each square instance (and whether it is
  proved) and the answer of each rectangle. validate.py reads it.

Sizes are listed largest first, the order the models branch in.
"""

import argparse
import json
import sys
from math import isqrt
from pathlib import Path

HERE = Path(__file__).resolve().parent

# (N, W, H, feasible) for the fixed-rectangle decision instances. W >= H.
RECTANGLES: list[tuple[int, int, int, bool]] = [
    # Small instances for the cross-check (answers by brute.py and the
    # SO08 candidate rule): the optimal boxes and the only candidates below
    # them.
    (5, 12, 5, True),
    (6, 11, 9, True),
    (7, 14, 11, True),
    (7, 13, 11, False),
    (8, 15, 14, True),
    (8, 16, 13, False),
    # Benchmark: for N = 15..22 the optimal box (HK13 Table 8) and three
    # infeasible candidates of at most the optimal area (SO08 candidate rule,
    # ../SOURCES.md): the most square ones and the ones tested last, which
    # SO08 and HK13 report as the hardest to refute.
    (15, 55, 23, True),
    (15, 36, 35, False),
    (15, 42, 30, False),
    (15, 45, 28, False),
    (16, 54, 28, True),
    (16, 42, 36, False),
    (16, 52, 29, False),
    (16, 58, 26, False),
    (17, 46, 39, True),
    (17, 47, 38, False),
    (17, 56, 32, False),
    (17, 64, 28, False),
    (18, 69, 31, True),
    (18, 61, 35, False),
    (18, 52, 41, False),
    (18, 71, 30, False),
    (19, 53, 47, True),
    (19, 54, 46, False),
    (19, 71, 35, False),
    (19, 69, 36, False),
    (20, 85, 34, True),
    (20, 76, 38, False),
    (20, 74, 39, False),
    (20, 78, 37, False),
    (21, 88, 38, True),
    (21, 76, 44, False),
    (21, 63, 53, False),
    (21, 71, 47, False),
    (22, 98, 39, True),
    (22, 78, 49, False),
    (22, 91, 42, False),
    (22, 67, 57, False),
]


def shelf_side(sizes: list[int]) -> int:
    """Smallest W for which a next-fit decreasing shelf packing fits in W x W."""
    area = sum(s * s for s in sizes)
    w = max(isqrt(area - 1) + 1, max(sizes))
    while True:
        height, shelf, used = 0, 0, w
        for s in sorted(sizes, reverse=True):
            if used + s > w:
                height += shelf
                shelf, used = s, 0
            used += s
            shelf = max(shelf, s)
        if height + shelf <= w:
            return w
        w += 1


def dzn(problem: str, sizes: list[int], width: int, height: int, comment: str) -> str:
    return (
        f"% {comment}\n"
        f"problem = {problem};\n"
        f"n_squares = {len(sizes)};\n"
        f"size = {sizes};\n"
        f"board_width = {width};\n"
        f"board_height = {height};\n"
    )


# OEIS A005842, n = 1..37 (all proved; see ../SOURCES.md).
A005842 = [
    1,
    3,
    5,
    7,
    9,
    11,
    13,
    15,
    18,
    21,
    24,
    27,
    30,
    33,
    36,
    39,
    43,
    47,
    50,
    54,
    58,
    62,
    66,
    71,
    75,
    80,
    84,
    89,
    93,
    98,
    103,
    108,
    113,
    118,
    123,
    128,
    133,
]

# Minimizing partridge optima (the zayenz.se post): T_n + 1 for n = 2..7,
# perfect packings T_n for n = 8, 9 (proved) and n = 10 (known tiling).
PARTRIDGE = {n: n * (n + 1) // 2 + 1 for n in range(2, 8)} | {8: 36, 9: 45, 10: 55}


def instances() -> dict[Path, str]:
    """Every instance file and known.json, by path."""
    files: dict[Path, str] = {}
    known: dict[str, dict] = {}

    def write(name: str, *args) -> None:
        files[HERE / f"{name}.dzn"] = dzn(*args)

    for n in range(2, 13):
        t = n * (n + 1) // 2
        sizes = [k for k in range(n, 0, -1) for _ in range(k)]
        write(
            f"partridge-n{n}",
            "SmallestSquare",
            sizes,
            2 * t,
            2 * t,
            f"Minimizing partridge packing, n = {n}",
        )
        if n in PARTRIDGE:
            known[f"partridge-n{n}"] = {"optimum": PARTRIDGE[n], "proved": n <= 9}
    for n in range(2, 36):
        sizes = list(range(n, 0, -1))
        s = shelf_side(sizes)
        write(
            f"sq-n{n}",
            "SmallestSquare",
            sizes,
            s,
            s,
            f"Consecutive squares 1..{n} in the smallest square",
        )
        if n <= len(A005842):
            known[f"sq-n{n}"] = {"optimum": A005842[n - 1], "proved": True}
    for n, w, h, feasible in RECTANGLES:
        sizes = list(range(n, 0, -1))
        answer = "feasible" if feasible else "infeasible"
        write(
            f"rect-n{n}-{w}x{h}",
            "FixedRectangle",
            sizes,
            w,
            h,
            f"Consecutive squares 1..{n} in a {w} x {h} rectangle ({answer})",
        )
        known[f"rect-n{n}-{w}x{h}"] = {"feasible": feasible}
    files[HERE / "known.json"] = json.dumps(known, indent=1, sort_keys=True) + "\n"
    return files


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--check", action="store_true", help="compare with the committed files")
    args = p.parse_args()
    files = instances()
    if not args.check:
        for path, text in files.items():
            path.write_text(text)
        print(f"wrote {len(files)} files")
        return
    committed = set(HERE.glob("*.dzn")) | {HERE / "known.json"}
    differ = sorted(p for p, text in files.items() if not p.exists() or p.read_text() != text)
    extra = sorted(committed - set(files))
    for path in differ:
        print(f"FAIL {path.relative_to(HERE)}: differs from the generator's output")
    for path in extra:
        print(f"FAIL {path.relative_to(HERE)}: not written by the generator")
    if differ or extra:
        sys.exit(1)
    print(f"{len(files)} files match the generator")


if __name__ == "__main__":
    main()
