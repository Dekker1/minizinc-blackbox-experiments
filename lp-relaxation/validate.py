"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is checked against the instance's .dzn, which this module parses
itself. It reads no MiniZinc model, so a wrong model or a wrong blackbox
cannot make a wrong solution pass.

- Knapsack: `take` is a 0/1 list with one entry per item, no capacity row
  is exceeded, and the reported objective is the profit of the items taken.
- Generalised assignment: `agent` gives each job an agent in 1..n_agents,
  no agent's capacity is exceeded, and the reported objective is the value
  of the assignment.
- Every solution: the objective is no better than the instance's proved
  optimum, when it has one (known_optimum is 0 when it has none).

analysis.py and crosscheck.py add the checks that need a whole run: the
objectives of a run improve, a proved optimum equals the published one,
and no two runs prove different optima.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_COMMENT = re.compile(r"%[^\n]*")
_ASSIGN = re.compile(r"(\w+)\s*=\s*(.*?);", re.DOTALL)
_ARRAY2D = re.compile(r"array2d\(\s*1\.\.(\w+)\s*,\s*1\.\.(\w+)\s*,\s*\[(.*)\]\s*\)", re.DOTALL)


def parse_dzn(text: str) -> dict:
    """The assignments of a .dzn of integers, strings and 1D or array2d integer arrays."""
    out: dict = {}
    for name, value in _ASSIGN.findall(_COMMENT.sub("", text)):
        value = value.strip()
        m = _ARRAY2D.fullmatch(value)
        if m:
            rows, cols = (int(out[d]) if d in out else int(d) for d in m.group(1, 2))
            flat = [int(x) for x in m.group(3).replace(",", " ").split()]
            if len(flat) != rows * cols:
                raise ValueError(f"{name}: {len(flat)} entries, expected {rows} x {cols}")
            out[name] = [flat[r * cols : (r + 1) * cols] for r in range(rows)]
        elif value.startswith("["):
            out[name] = [int(x) for x in value.strip("[]").replace(",", " ").split()]
        elif value.startswith('"'):
            out[name] = value.strip('"')
        else:
            out[name] = int(value)
    return out


@dataclass(frozen=True)
class Instance:
    problem: str  # "mkp" or "gap"
    data: dict
    maximise: bool
    known_optimum: int  # 0: none known
    best_known: int


@cache
def load_instance(dzn: Path) -> Instance:
    d = parse_dzn(dzn.read_text())
    if "n_items" in d:
        problem, maximise = "mkp", True
    elif "n_agents" in d:
        problem, maximise = "gap", d["objective_sense"] == "max"
    else:
        raise ValueError(f"{dzn}: neither a knapsack nor an assignment instance")
    return Instance(problem, d, maximise, d["known_optimum"], d["best_known"])


def instance_file(data_file: str) -> Path:
    """The instance's .dzn among a row's data files (the others are model variants)."""
    dzn = [Path(f) for f in data_file.split(":") if f and Path(f).parent.name != "variants"]
    if len(dzn) != 1:
        raise ValueError(f"expected one instance .dzn among {data_file}")
    return dzn[0]


def value_of(inst: Instance, sol: dict) -> tuple[int | None, str | None]:
    """(the objective of the solution's decisions, None) or (None, why they are not valid)."""
    d = inst.data
    if inst.problem == "mkp":
        take = sol.get("take")
        n = d["n_items"]
        if not isinstance(take, list) or len(take) != n or any(t not in (0, 1) for t in take):
            return None, f"take must be {n} values in 0..1, got {take!r}"
        for k, row in enumerate(d["weight"]):
            used = sum(w * t for w, t in zip(row, take, strict=True))
            if used > d["capacity"][k]:
                return None, f"dimension {k + 1}: weight {used} over capacity {d['capacity'][k]}"
        return sum(p * t for p, t in zip(d["profit"], take, strict=True)), None
    agent = sol.get("agent")
    m, n = d["n_agents"], d["n_jobs"]
    if not isinstance(agent, list) or len(agent) != n:
        return None, f"agent must have {n} entries, got {agent!r}"
    if any(not isinstance(a, int) or not 1 <= a <= m for a in agent):
        return None, f"agent out of 1..{m}: {agent!r}"
    used = [0] * m
    for j, a in enumerate(agent):
        used[a - 1] += d["resource"][a - 1][j]
    for i in range(m):
        if used[i] > d["capacity"][i]:
            return None, f"agent {i + 1}: resource {used[i]} over capacity {d['capacity'][i]}"
    return sum(d["value"][a - 1][j] for j, a in enumerate(agent)), None


def better(inst: Instance, a: int, b: int) -> bool:
    """Whether objective a is strictly better than b for the instance's sense."""
    return a > b if inst.maximise else a < b


def check(inst: Instance, sol: dict) -> str | None:
    """None for a valid solution, else the first reason it is not."""
    value, reason = value_of(inst, sol)
    if reason is not None:
        return reason
    objective = sol.get("objective", sol.get("_objective"))
    if objective is None:
        return "no objective"
    if int(objective) != value:
        return f"objective {objective}, but the decisions are worth {value}"
    if inst.known_optimum and better(inst, value, inst.known_optimum):
        return f"objective {value} is better than the proved optimum {inst.known_optimum}"
    return None


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    try:
        inst = load_instance(instance_file(instance["data_file"]))
    except (OSError, ValueError, KeyError) as e:
        return str(e)
    return check(inst, solution["solution"])
