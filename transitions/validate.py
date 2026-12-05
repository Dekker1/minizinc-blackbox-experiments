"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is checked against the instance's own transition data, read from
<name>.json beside the shared <name>.dzn: the sine coefficients, or the exact
rational IGP model. It never reads the tables or segments the models use, so a
wrong table or segment cannot make a wrong solution pass. tdlib.validate checks
that the successors form one tour through the depot and every customer, that
every start lies in its window and after the arrival from its predecessor,
and that the objective is a feasible return time.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from transitions import tdlib


@cache
def load(path: Path) -> tdlib.Instance:
    return tdlib.Instance.load(path)


def instance_json(data_file: str) -> Path:
    """<name>.json for the shared <name>.dzn among an instance row's data files."""
    for f in data_file.split(":"):
        p = Path(f)
        if p.suffix == ".dzn" and not p.stem.endswith(("-table", "-pwl", "-sine")):
            return p.with_suffix(".json")
    raise ValueError(f"no shared .dzn among {data_file}")


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    inst = load(instance_json(instance["data_file"]))
    values = solution["solution"]
    missing = [k for k in ("succ", "start", "depart", "objective") if k not in values]
    if missing:
        return f"the solution has no {', '.join(missing)}"
    return tdlib.validate(inst, values)
