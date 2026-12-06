"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution {"objective", "machine", "start_time"} is checked against the
instance's .dzn, which this module parses itself. It reads no MiniZinc
model, so a wrong model or a wrong blackbox cannot make a wrong solution
pass. It checks that

- every job has an existing facility and starts within its window there,
  finishing by its deadline;
- no facility exceeds its capacity at any time, by a sweep over the start
  and end events of its jobs (a job occupies [start, start + duration));
- the reported objective is the cost of the assignment;
- the cost is no lower than a known reference optimum, when there is one.

analysis.py and crosscheck.py add the checks that need a whole run or the
reference: the objectives of a run decrease, a proved optimum equals the
reference MIP's, an unsatisfiable answer comes only for an instance the
reference finds infeasible, and no two runs prove different answers.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

# Data files that are not the instance: model variants, search choices and root duals.
NOT_INSTANCE_DIRS = {"variants", "search", "rootcut"}


def parse_dzn(path: Path) -> dict:
    """Integers, flat integer arrays and array2d(...) of instances/hooker.py's files."""
    text = re.sub(r"%[^\n]*", "", Path(path).read_text())
    data: dict = {}
    raw2d = {}
    for name, value in re.findall(r"(\w+)\s*=\s*([^;]+);", text):
        value = value.strip()
        if value.startswith("array2d"):
            raw2d[name] = [int(v) for v in re.findall(r"-?\d+", value.split("[", 1)[1])]
        elif value.startswith("["):
            data[name] = [int(v) for v in re.findall(r"-?\d+", value)]
        else:
            data[name] = int(value)
    m, n = data["n_machines"], data["n_jobs"]
    for name, nums in raw2d.items():
        if len(nums) != m * n:
            raise ValueError(f"{path}: {name} has {len(nums)} entries, expected {m * n}")
        data[name] = [nums[i * n : (i + 1) * n] for i in range(m)]
    return data


@cache
def load_instance(dzn: Path) -> dict:
    return parse_dzn(dzn)


def instance_file(data_file: str) -> Path:
    """The instance's .dzn among a row's data files."""
    dzn = [
        Path(f) for f in data_file.split(":") if f and Path(f).parent.name not in NOT_INSTANCE_DIRS
    ]
    if len(dzn) != 1:
        raise ValueError(f"expected one instance .dzn among {data_file}")
    return dzn[0]


def check_solution(data: dict, sol: dict) -> str | None:
    """None for a valid schedule with the right cost, else the first reason it is not."""
    n, m = data["n_jobs"], data["n_machines"]
    machine, start = sol.get("machine"), sol.get("start_time")
    if not isinstance(machine, list) or not isinstance(start, list):
        return "no machine or start list"
    if len(machine) != n or len(start) != n:
        return "machine or start has the wrong length"
    if any(not isinstance(f, int) or not 1 <= f <= m for f in machine):
        return "a job is assigned to a facility that does not exist"
    events: dict[int, list[tuple[int, int]]] = {f: [] for f in range(m)}
    for j in range(n):
        f = machine[j] - 1
        p, c = data["duration"][f][j], data["demand"][f][j]
        if start[j] < data["release"][j]:
            return f"job {j + 1} starts at {start[j]} before its release {data['release'][j]}"
        if start[j] + p > data["deadline"][j]:
            return f"job {j + 1} ends at {start[j] + p} after its deadline {data['deadline'][j]}"
        events[f] += [(start[j], c), (start[j] + p, -c)]
    for f, ev in events.items():
        # Ends sort before starts at the same time: a task occupies [s, s + p).
        used = 0
        for t, delta in sorted(ev, key=lambda e: (e[0], e[1])):
            used += delta
            if used > data["capacity"][f]:
                return f"facility {f + 1} uses {used} > {data['capacity'][f]} at time {t}"
    cost = sum(data["cost"][machine[j] - 1][j] for j in range(n))
    objective = sol.get("objective", sol.get("_objective"))
    if objective is None:
        return "no objective"
    if int(objective) != cost:
        return f"reported objective {objective} but the assignment costs {cost}"
    return None


def check(data: dict, sol: dict, optimum: int | None = None) -> str | None:
    """check_solution, and no cost below a known optimum."""
    err = check_solution(data, sol)
    if err is None and optimum is not None and int(sol["objective"]) < optimum:
        err = f"cost {sol['objective']} is below the reference optimum {optimum}"
    return err


def validator(optima: dict[str, int]):
    """The collector's Validator, with the reference optima known so far."""

    def validate(instance: dict, solution: dict) -> str | None:
        try:
            dzn = instance_file(instance["data_file"])
            data = load_instance(dzn)
        except (OSError, ValueError, KeyError) as e:
            return str(e)
        return check(data, solution["solution"], optima.get(dzn.stem))

    return validate
