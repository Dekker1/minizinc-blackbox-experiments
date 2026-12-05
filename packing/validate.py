"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is checked against the instance file and instances/known.json
alone. It reads no MiniZinc code, so a wrong model or a wrong propagator
cannot make a wrong solution pass.

- Every square lies on the board and, for SmallestSquare, inside the
  reported side; the packing's extent does not exceed that side.
- No two squares overlap (checked cell by cell, so the check is exact).
- The side is not below the known optimum of the instance, and no instance
  known to be infeasible has a solution.
- The objective, where the solution reports it, is the side.

analysis.py adds the checks that need a whole run: a claimed optimum
equals the proved optimum in known.json, and a fixed rectangle known to be
feasible is not reported infeasible.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
KNOWN = HERE / "instances" / "known.json"
FIELDS = ("problem", "n_squares", "size", "board_width", "board_height")


def parse_dzn(text: str) -> dict:
    """The fields of an instance file."""
    text = re.sub(r"%[^\n]*", "", text)
    data = {}
    for name, value in re.findall(r"(\w+)\s*=\s*([^;]+);", text):
        value = value.strip()
        if value.startswith("["):
            data[name] = [int(v) for v in value.strip("[]").split(",") if v.strip()]
        elif re.fullmatch(r"-?\d+", value):
            data[name] = int(value)
        else:
            data[name] = value
    missing = [k for k in FIELDS if k not in data]
    if missing:
        raise ValueError(f"instance lacks {', '.join(missing)}")
    if len(data["size"]) != data["n_squares"]:
        raise ValueError("size length differs from n_squares")
    return data


@cache
def load_instance(path: Path) -> dict:
    return parse_dzn(path.read_text())


@cache
def known() -> dict[str, dict]:
    return json.loads(KNOWN.read_text())


def check(data: dict, sol: dict, entry: dict | None = None) -> str | None:
    """None for a valid packing of the instance `data`, else the first reason it is not.

    `entry` is the instance's known.json entry, if it has one.
    """
    entry = entry or {}
    sizes = data["size"]
    n = len(sizes)
    try:
        xs = [int(v) for v in sol["x"]]
        ys = [int(v) for v in sol["y"]]
        side = int(sol["side"])
    except (KeyError, TypeError, ValueError) as e:
        return f"missing or malformed field: {e}"
    if len(xs) != n or len(ys) != n:
        return "x or y of the wrong length"
    if entry.get("feasible") is False:
        return "a solution for an instance known to be infeasible"
    w, h = data["board_width"], data["board_height"]
    if data["problem"] == "SmallestSquare":
        w, h = min(w, side), min(h, side)
        if "optimum" in entry and side < entry["optimum"]:
            return f"side {side} below the known optimum {entry['optimum']}"
    for i, s in enumerate(sizes):
        if xs[i] < 0 or ys[i] < 0 or xs[i] + s > w or ys[i] + s > h:
            return f"square {i + 1} (size {s}) at ({xs[i]}, {ys[i]}) leaves the {w} x {h} board"
    grid = bytearray(w * h)
    for i, s in enumerate(sizes):
        for a in range(xs[i], xs[i] + s):
            row = a * h
            for b in range(ys[i], ys[i] + s):
                if grid[row + b]:
                    return f"square {i + 1} overlaps another at cell ({a}, {b})"
                grid[row + b] = 1
    if data["problem"] == "SmallestSquare":
        extent = max(max(x + s for x, s in zip(xs, sizes)), max(y + s for y, s in zip(ys, sizes)))
        if extent > side:
            return f"packing extent {extent} exceeds side {side}"
    objective = sol.get("objective", sol.get("_objective"))
    if objective is not None and int(objective) != side:
        return f"objective {objective} differs from the side {side}"
    return None


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    dzn = [Path(f) for f in instance["data_file"].split(":") if f.endswith(".dzn")]
    if len(dzn) != 1:
        return f"expected one .dzn among {instance['data_file']}"
    entry = known().get(instance["problem"])
    return check(load_instance(dzn[0]), solution["solution"], entry)
