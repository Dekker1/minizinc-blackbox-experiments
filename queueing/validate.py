"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is a policy (the switching points) and its reported scaled
waiting time. This module recomputes the policy's expected waiting time Wq
and expected back-room staffing B in exact rational arithmetic, straight
from the birth-death chain the policy defines. It reads the instance's .dzn
and nothing else: no MiniZinc, no blackbox and not the model-side reference
in evaluate.py, so neither a wrong model nor a wrong propagator can make a
wrong solution pass.

The chain (Terekhov and Beck 2008, Section 2): with j customers present and
k_{i-1} < j <= k_i there are i workers in the front room (none at j = k_0,
and states below k_0 are transient). Arrivals come at rate lambda while
j < S, service at rate i mu. Detailed balance gives the stationary
distribution, pi_{j+1} = pi_j lambda / (w_{j+1} mu), all rational. Then

    Lq = sum_j (j - w_j) pi_j        (customers waiting)
    Wq = Lq / (lambda (1 - pi_S))    (Little's law with the effective arrival rate)
    B  = N - sum_j w_j pi_j          (workers not in the front room)

The checks:

- the switching points are N integers with 0 <= k_0 < ... < k_{N-1} < S;
- B >= Bl, exactly;
- the reported objective is ceil(scale Wq). The models compute Wq in double
  precision, so where scale Wq lies within TOLERANCE of an integer n, both n
  and n + 1 are accepted.
"""

from __future__ import annotations

import itertools
import math
import re
from fractions import Fraction
from functools import cache
from pathlib import Path

# Double-precision evaluation is within a relative 1e-14 of the exact value
# (tests/test_queueing.py); scaled values stay below 2^31, so an absolute
# window of 1e-4 covers any rounding of the models' arithmetic.
TOLERANCE = Fraction(1, 10_000)

FIELDS = ("capacity", "workers", "arrival_rate", "service_rate", "back_room_min", "scale")


@cache
def load_instance(dzn: Path) -> dict[str, int]:
    """The six integer parameters of an instance file."""
    text = dzn.read_text()
    values = {m.group(1): int(m.group(2)) for m in re.finditer(r"(\w+)\s*=\s*(-?\d+)\s*;", text)}
    missing = [f for f in FIELDS if f not in values]
    if missing:
        raise ValueError(f"{dzn.name}: missing {', '.join(missing)}")
    return {f: values[f] for f in FIELDS}


def exact_value(inst: dict[str, int], k: list[int]) -> tuple[Fraction, Fraction]:
    """(Wq, B) of policy k in exact arithmetic."""
    S, N = inst["capacity"], inst["workers"]
    lam, mu = inst["arrival_rate"], inst["service_rate"]
    bounds = list(k) + [S]
    w = {k[0]: 0}
    for i in range(1, N + 1):
        for j in range(bounds[i - 1] + 1, bounds[i] + 1):
            w[j] = i
    u = {k[0]: Fraction(1)}
    for j in range(k[0] + 1, S + 1):
        u[j] = u[j - 1] * Fraction(lam, w[j] * mu)
    total = sum(u.values())
    lq = sum((j - w[j]) * u[j] for j in u) / total
    front = sum(w[j] * u[j] for j in u) / total
    blocked = u[S] / total
    return lq / (lam * (1 - blocked)), N - front


def check(inst: dict[str, int], switching, objective) -> str | None:
    """None for a valid solution, else the first reason it is not."""
    S, N = inst["capacity"], inst["workers"]
    if not isinstance(switching, list) or len(switching) != N:
        return f"expected {N} switching points, got {switching!r}"
    if not all(isinstance(v, int) for v in switching):
        return "switching points are not integers"
    if switching[0] < 0 or switching[-1] >= S:
        return f"switching points out of 0..{S - 1}: {switching}"
    if any(a >= b for a, b in itertools.pairwise(switching)):
        return f"switching points do not increase: {switching}"
    wq, b = exact_value(inst, switching)
    if b < inst["back_room_min"]:
        return f"B = {float(b):.9f} is below the required {inst['back_room_min']}"
    if objective is None:
        return "no objective"
    x = inst["scale"] * wq
    accepted = {math.ceil(x)}
    nearest = round(x)
    if abs(x - nearest) <= TOLERANCE:
        accepted |= {nearest, nearest + 1}
    if int(objective) not in accepted:
        return f"objective {objective}, but ceil(scale Wq) = {math.ceil(x)} (scale Wq = {float(x)})"
    return None


def objective_of(solution: dict):
    return solution.get("objective", solution.get("_objective", solution.get("waiting")))


def instance_file(data_file: str) -> Path:
    files = [Path(f) for f in data_file.split(":") if f.endswith(".dzn")]
    if len(files) != 1:
        raise ValueError(f"expected one .dzn in {data_file}")
    return files[0]


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    try:
        inst = load_instance(instance_file(instance["data_file"]))
    except (OSError, ValueError) as e:
        return str(e)
    sol = solution["solution"]
    return check(inst, sol.get("switching"), objective_of(sol))
