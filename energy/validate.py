"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is checked against the instance file alone. It reads no MiniZinc
code, so a wrong model or a wrong propagator cannot make a wrong solution
pass.

Packing (a .dzn with n_rects): every rectangle has width * height = area,
lies in [0, strip_width) x [0, strip_height), and no two rectangles overlap.
The models only require the top of every rectangle to be at most
strip_height, so an intermediate solution may leave slack above the packing.

Scheduling (a .dzn with n_tasks): every task with work has an allowed shape
d * h = W with h in its range, tasks without work keep their fixed duration
and height 0, precedences hold, the load never exceeds the capacity, and no
task finishes after the makespan (again, intermediate solutions may leave
slack).

In both, the objective, where the solution reports it, is the strip height or
the makespan.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path


def parse_dzn(text: str) -> dict:
    """The integers, integer lists and set lists of an instance file."""
    text = re.sub(r"%[^\n]*", "", text)
    data = {}
    for name, value in re.findall(r"(\w+)\s*=\s*([^;]+);", text):
        value = value.strip()
        if value.startswith("[") and "{" in value:
            data[name] = [
                {int(v) for v in m.split(",") if v.strip()}
                for m in re.findall(r"\{([^}]*)\}", value)
            ]
        elif value.startswith("["):
            data[name] = [int(v) for v in value.strip("[]").split(",") if v.strip()]
        else:
            data[name] = int(value)
    return data


@cache
def load_instance(path: Path) -> dict:
    return parse_dzn(path.read_text())


def _ints(sol: dict, keys: tuple[str, ...]) -> list[list[int]] | str:
    try:
        return [[int(v) for v in sol[k]] for k in keys]
    except (KeyError, TypeError, ValueError) as e:
        return f"missing or malformed field: {e}"


def check_packing(data: dict, sol: dict) -> str | None:
    n, area, strip_width = data["n_rects"], data["area"], data["strip_width"]
    arrays = _ints(sol, ("x", "y", "width", "height"))
    if isinstance(arrays, str):
        return arrays
    x, y, w, h = arrays
    try:
        strip_height = int(sol["strip_height"])
    except (KeyError, TypeError, ValueError) as e:
        return f"missing or malformed field: {e}"
    if not (len(x) == len(y) == len(w) == len(h) == n):
        return "array lengths do not match n_rects"
    for i in range(n):
        if w[i] < 1 or h[i] < 1 or w[i] * h[i] != area[i]:
            return f"rectangle {i + 1}: {w[i]} x {h[i]} is not area {area[i]}"
        if x[i] < 0 or y[i] < 0 or x[i] + w[i] > strip_width or y[i] + h[i] > strip_height:
            return f"rectangle {i + 1} outside the strip"
    for i in range(n):
        for j in range(i + 1, n):
            if (
                x[i] < x[j] + w[j]
                and x[j] < x[i] + w[i]
                and y[i] < y[j] + h[j]
                and y[j] < y[i] + h[i]
            ):
                return f"rectangles {i + 1} and {j + 1} overlap"
    return None


def check_scheduling(data: dict, sol: dict) -> str | None:
    n = data["n_tasks"]
    arrays = _ints(sol, ("start", "duration", "height"))
    if isinstance(arrays, str):
        return arrays
    s, d, h = arrays
    try:
        makespan = int(sol["makespan"])
    except (KeyError, TypeError, ValueError) as e:
        return f"missing or malformed field: {e}"
    if not (len(s) == len(d) == len(h) == n == len(data["successors"])):
        return "array lengths do not match n_tasks"
    for i in range(n):
        work = data["work"][i]
        if s[i] < 0:
            return f"task {i + 1} starts before 0"
        if work > 0:
            lo, hi = data["min_height"][i], data["max_height"][i]
            if d[i] < 1 or d[i] * h[i] != work or not lo <= h[i] <= hi:
                return f"task {i + 1}: shape {d[i]} x {h[i]} not allowed for work {work}"
        elif d[i] != data["fixed_duration"][i] or h[i] != 0:
            return f"task {i + 1}: duration {d[i]}, height {h[i]} differ from the fixed task"
        for j in data["successors"][i]:
            if s[i] + d[i] > s[j - 1]:
                return f"precedence {i + 1} -> {j} broken"
    if makespan < max(s[i] + d[i] for i in range(n)):
        return f"a task finishes after the makespan {makespan}"
    # The load only rises at a start, so checking every start covers every time.
    for t in sorted({s[i] for i in range(n) if d[i] > 0}):
        load = sum(h[i] for i in range(n) if s[i] <= t < s[i] + d[i])
        if load > data["capacity"]:
            return f"resource overloaded at time {t}: {load} > {data['capacity']}"
    return None


def check(data: dict, sol: dict) -> str | None:
    """None for a valid solution of the instance `data`, else the first reason it is not."""
    scheduling = "n_tasks" in data
    reason = (check_scheduling if scheduling else check_packing)(data, sol)
    if reason is not None:
        return reason
    goal = "makespan" if scheduling else "strip_height"
    objective = sol.get("objective", sol.get("_objective"))
    if objective is not None and int(objective) != int(sol[goal]):
        return f"objective {objective} differs from the {goal} {sol[goal]}"
    return None


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    dzn = [Path(f) for f in instance["data_file"].split(":") if f.endswith(".dzn")]
    if len(dzn) != 1:
        return f"expected one .dzn among {instance['data_file']}"
    return check(load_instance(dzn[0]), solution["solution"])
