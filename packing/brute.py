#!/usr/bin/env python3
"""Independent brute force for small packing instances, without a CP solver.

    uv run python packing/brute.py packing/instances/sq-n7.dzn packing/instances/rect-n5-12x5.dzn

prints `<instance> optimum <side>` or `<instance> feasible|infeasible`.

It decides whether squares fit in a W x H rectangle by the complete
first-empty-cell method: the first empty cell in column-major order is either
covered by the lower-left corner of some unplaced square (one per distinct
size) or left empty for good. The tests check it against the known answers,
and crosscheck.py compares the solvers with it on every small candidate box.
"""

import sys
from pathlib import Path

from packing.validate import parse_dzn


def optimum(sizes: list[int]) -> int:
    """The smallest side of a square that holds all the squares."""
    side = max(sizes)
    while not fits(sizes, side, side):
        side += 1
    return side


def fits(sizes: list[int], width: int, height: int) -> bool:
    if sum(s * s for s in sizes) > width * height or max(sizes) > min(width, height):
        return False
    grid = [[False] * height for _ in range(width)]
    counts: dict[int, int] = {}
    for s in sizes:
        counts[s] = counts.get(s, 0) + 1
    remaining_area = [sum(s * s for s in sizes)]
    free_cells = [width * height]

    def first_empty(start: int) -> int:
        for k in range(start, width * height):
            if not grid[k // height][k % height]:
                return k
        return -1

    def can_place(x: int, y: int, s: int) -> bool:
        if x + s > width or y + s > height:
            return False
        return all(not grid[a][b] for a in range(x, x + s) for b in range(y, y + s))

    def mark(x: int, y: int, s: int, v: bool) -> None:
        for a in range(x, x + s):
            for b in range(y, y + s):
                grid[a][b] = v

    def search(start: int) -> bool:
        if remaining_area[0] == 0:
            return True
        if remaining_area[0] > free_cells[0]:
            return False
        k = first_empty(start)
        if k < 0:
            return False
        x, y = divmod(k, height)
        for s in sorted(counts, reverse=True):
            if counts[s] and can_place(x, y, s):
                counts[s] -= 1
                mark(x, y, s, True)
                remaining_area[0] -= s * s
                free_cells[0] -= s * s
                if search(k + 1):
                    return True
                counts[s] += 1
                mark(x, y, s, False)
                remaining_area[0] += s * s
                free_cells[0] += s * s
        grid[x][y] = True  # waste this cell
        free_cells[0] -= 1
        ok = search(k + 1)
        grid[x][y] = False
        free_cells[0] += 1
        return ok

    return search(0)


def main() -> None:
    for arg in sys.argv[1:]:
        d = parse_dzn(Path(arg).read_text())
        name = Path(arg).stem
        if d["problem"] == "SmallestSquare":
            print(f"{name} optimum {optimum(d['size'])}")
        else:
            ok = fits(d["size"], d["board_width"], d["board_height"])
            print(f"{name} {'feasible' if ok else 'infeasible'}")


if __name__ == "__main__":
    main()
