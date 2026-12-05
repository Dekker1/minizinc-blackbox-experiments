"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is checked against the instance's binary distance file and its
JSON requirement file, which instances/generate.py writes next to the .dzn.
It reads no MiniZinc code, so a wrong model or a wrong propagator cannot make
a wrong solution pass.

- The solution selects n_selected distinct sites in 1..n_sites.
- Every pair of positions is at least its required distance apart.
- The reported objective is at most the actual smallest distance between the
  selected sites. The blackbox formulations bound min_distance only from
  above, and the search fixes it last at its largest value, so it is equal in
  practice, but an intermediate solution may under-report it.

analysis.py adds the checks that need a whole run: the objectives of a run
do not decrease, and a proved optimum equals the actual smallest distance of
its solution and agrees with every other proved optimum for the instance.
"""

from __future__ import annotations

import json
import struct
import sys
from array import array
from functools import cache
from pathlib import Path


@cache
def load_instance(dzn: Path) -> tuple[tuple[array, ...], tuple[tuple[int, ...], ...]]:
    """The distance rows and the inclusive requirement matrix of an instance."""
    stem = dzn.name[: -len(".dzn")]
    meta = json.loads((dzn.parent / f"{stem}.json").read_text())
    raw = (dzn.parent / f"{stem}.dist").read_bytes()
    if raw[:4] != b"PDD1":
        raise ValueError(f"{stem}.dist: bad header")
    (n,) = struct.unpack("<i", raw[4:8])
    flat = array("i")
    flat.frombytes(raw[8:])
    if sys.byteorder != "little":
        flat.byteswap()
    if n != meta["n_sites"] or len(flat) != n * n:
        raise ValueError(f"{stem}: the distance file does not match n_sites")
    rows = tuple(flat[a * n : (a + 1) * n] for a in range(n))
    return rows, tuple(tuple(r) for r in meta["requirement"])


def smallest_distance(distance, sites: list[int]) -> int:
    """The smallest distance between two of the (1-based) sites."""
    s = [x - 1 for x in sites]
    return min(distance[s[i]][s[j]] for i in range(len(s)) for j in range(i + 1, len(s)))


def check(distance, requirement, sites, objective) -> str | None:
    """None for a valid solution, else the first reason it is not."""
    n, p = len(distance), len(requirement)
    if not isinstance(sites, list) or len(sites) != p:
        return f"expected {p} sites, got {sites!r}"
    if not all(isinstance(s, int) and 1 <= s <= n for s in sites):
        return "site out of range"
    if len(set(sites)) != p:
        return "sites not distinct"
    s = [x - 1 for x in sites]
    for i in range(p):
        for j in range(i + 1, p):
            if distance[s[i]][s[j]] < requirement[i][j]:
                return (
                    f"positions {i + 1} and {j + 1} are {distance[s[i]][s[j]]} apart, "
                    f"below the required {requirement[i][j]}"
                )
    if objective is None:
        return "no objective"
    actual = smallest_distance(distance, sites)
    if int(objective) > actual:
        return f"objective {objective} exceeds the smallest distance {actual}"
    return None


def objective_of(solution: dict):
    return solution.get("objective", solution.get("_objective", solution.get("min_distance")))


def instance_file(data_file: str) -> Path:
    """The instance's .dzn among a row's data files (the other is the .bb.dzn)."""
    dzn = [
        Path(f) for f in data_file.split(":") if f.endswith(".dzn") and not f.endswith(".bb.dzn")
    ]
    if len(dzn) != 1:
        raise ValueError(f"expected one instance .dzn among {data_file}")
    return dzn[0]


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    try:
        distance, requirement = load_instance(instance_file(instance["data_file"]))
    except (OSError, ValueError) as e:
        return str(e)
    sol = solution["solution"]
    return check(distance, requirement, sol.get("site"), objective_of(sol))
