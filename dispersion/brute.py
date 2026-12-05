"""Exact p-dispersion with distance constraints, without a CP solver.

    uv run python dispersion/brute.py dispersion/instances/small/euclid-n12-p4-s1.dzn

The positions are labelled (requirement[i, j] belongs to positions i and j),
so a solution is an assignment of distinct sites to positions. A depth-first
search assigns the positions in order and keeps a site for the next position
only if it meets the requirement to every assigned position and lies farther
than the incumbent's smallest distance from each of them. Each new solution
raises the incumbent, so the search ends with the optimum.

With homogeneous requirements the models order the sites; this search does
not, which only makes it slower. The cross-check instances (n <= 20, p <= 6)
take well under a second each.
"""

from __future__ import annotations

import sys
from pathlib import Path

from dispersion.validate import load_instance


def optimum(distance, requirement) -> tuple[int, list[int]] | None:
    """The largest smallest distance and one solution (1-based sites), or None if infeasible."""
    n, p = len(distance), len(requirement)
    best = [-1, None]
    chosen: list[int] = []

    def search(current: int) -> None:
        i = len(chosen)
        if i == p:
            if current > best[0]:
                best[0], best[1] = current, [a + 1 for a in chosen]
            return
        for a in range(n):
            if a in chosen:
                continue
            smallest = current
            for j, b in enumerate(chosen):
                d = distance[a][b]
                if d < requirement[i][j] or d <= best[0]:
                    break
                smallest = min(smallest, d)
            else:
                chosen.append(a)
                search(smallest)
                chosen.pop()

    search(2**62)
    if best[1] is None:
        return None
    return best[0], best[1]


def main() -> None:
    for name in sys.argv[1:]:
        distance, requirement = load_instance(Path(name).resolve())
        print(name, optimum(distance, requirement))


if __name__ == "__main__":
    main()
