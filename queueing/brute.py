"""Exact queueing control by enumeration, without a CP solver.

    uv run python queueing/brute.py queueing/instances/small/q-s012-2.dzn

Enumerates all C(S, N) policies and returns the smallest scaled waiting
time ceil(scale Wq) among those with B >= Bl, with the smallest such policy.

Two arithmetics are available. `model` (the default) is evaluate.stable,
the double-precision evaluation that the blackbox and the table repeat bit
for bit, so its optimum is the one every formulation must prove. `exact`
is validate.exact_value, rational arithmetic on the chain itself. The tests
check that both give the same optimum and the same feasible set on every
small instance. The cross-check instances have at most 924 policies.
"""

from __future__ import annotations

import itertools
import math
import sys
from pathlib import Path

from queueing import evaluate as qm
from queueing import validate


def instance(dzn: Path) -> qm.Instance:
    p = validate.load_instance(dzn)
    return qm.Instance(
        S=p["capacity"],
        N=p["workers"],
        lam=p["arrival_rate"],
        mu=p["service_rate"],
        Bl=p["back_room_min"],
        scale=p["scale"],
    )


def feasible_values(inst: qm.Instance, arithmetic: str = "model"):
    """(wq, policy) of every policy with B >= Bl."""
    for k in itertools.combinations(range(inst.S), inst.N):
        if arithmetic == "model":
            v = qm.stable(inst, k)
            if qm.b_int(inst, v) >= inst.scale * inst.Bl:
                yield qm.wq_int(inst, v), k
        else:
            params = {
                "capacity": inst.S,
                "workers": inst.N,
                "arrival_rate": inst.lam,
                "service_rate": inst.mu,
            }
            wq, b = validate.exact_value(params, list(k))
            if b >= inst.Bl:
                yield math.ceil(inst.scale * wq), k


def optimum(inst: qm.Instance, arithmetic: str = "model") -> tuple[int, tuple[int, ...]] | None:
    """The optimal scaled waiting time and the smallest optimal policy, or None."""
    return min(feasible_values(inst, arithmetic), default=None)


def main() -> None:
    for name in sys.argv[1:]:
        inst = instance(Path(name).resolve())
        print(name, optimum(inst), optimum(inst, "exact"))


if __name__ == "__main__":
    main()
