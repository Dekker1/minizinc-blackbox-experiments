"""Discrete wind farm layout: choose M turbine sites out of N candidates.

Objective: annual energy production from PyWake's `IEA37CaseStudy1` wake model
(MIT, DTU Wind Energy) -- the literature-exact setup for IEA Wind Task 37 Case
Study 1. It reproduces the published baseline AEPs to the last digit
(366941.57 / 737883.10 / 1294974.30 MWh for 16/36/64 turbines), which is the
differential test in tests/test_windfarm.py.

Feasibility: exactly M turbines, and no two closer than the 2-diameter minimum
spacing. On a candidate grid spaced 1.7 diameters apart, neighbouring candidates
conflict, so this is a cardinality-constrained independent set -- hard
combinatorial structure the oracle knows nothing about, which is what makes this
benchmark worth having alongside FJSSP-W (see FINDINGS.md #13).

Why not WFLO-GGA, which BENCHMARKS.md suggested: it is MATLAB, it has no LICENSE
file, and its Poisson-disk candidate sampler runs unseeded before any `rng()`
call, so its candidate set differs between sessions. PyWake is MIT, pip
installable, and vendors the IEA37 data (which is itself unlicensed upstream).

Two encodings of one feasible set. MiniZinc selects with a 0/1 vector over
candidates, because the spacing rule is then a two-literal clause per conflicting
pair and propagates well. The baselines search M candidate *indices*, because
that is the space a metaheuristic handles naturally and is how the WFLO
literature encodes it. Same candidates, same constraints, same oracle.

Runs two ways from one implementation:

    python bb/windfarm.py instance.json     # blackbox for MiniZinc (stdin/stdout)
    from bb.windfarm import load            # Problem for baselines/runner.py
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

# AEP is reported in GWh. The objective is MWh scaled by this, kept integral
# because Chuffed has no float blackbox channel.
SCALE = 100


@lru_cache(maxsize=8)
def _wind_farm_model(n_wt: int):
    """The literature-exact IEA37 Case Study 1 model.

    `IEA37SimpleBastankhahGaussian` warns that it is "not representative of the
    setup used in the literature"; this is what it points at, and it is what
    reproduces the published numbers.
    """
    from py_wake.literature.iea37_case_study1 import IEA37CaseStudy1

    return IEA37CaseStudy1(n_wt)


@dataclass
class WindFarm:
    """One instance: a candidate set, a turbine count, and a spacing rule."""

    name: str
    n_turbines: int
    candidates_x: list[float]
    candidates_y: list[float]
    min_spacing: float
    boundary_radius: float
    max_aep_scaled: int

    sense: str = "max"
    _xy: np.ndarray = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._xy = np.column_stack([self.candidates_x, self.candidates_y])

    # --- shape ---------------------------------------------------------------
    @property
    def n_candidates(self) -> int:
        return len(self.candidates_x)

    @property
    def n(self) -> int:
        """Baselines choose one candidate index per turbine."""
        return self.n_turbines

    @property
    def bounds(self) -> list[tuple[int, int]]:
        return [(0, self.n_candidates - 1)] * self.n_turbines

    def conflict_pairs(self) -> list[tuple[int, int]]:
        """Candidate pairs closer than the minimum spacing, so at most one may be used.

        Computed once and frozen into the .dzn: in the model each pair is a single
        two-literal clause, which is where the CP pruning comes from.
        """
        d = np.linalg.norm(self._xy[:, None, :] - self._xy[None, :, :], axis=-1)
        i, j = np.triu_indices(self.n_candidates, k=1)
        close = d[i, j] < self.min_spacing
        return [(int(a), int(b)) for a, b in zip(i[close], j[close])]

    # --- feasibility ---------------------------------------------------------
    def is_feasible(self, x: Sequence[int]) -> bool:
        if len(x) != self.n_turbines:
            return False
        if any(not (0 <= v < self.n_candidates) for v in x):
            return False
        if len(set(x)) != self.n_turbines:
            return False
        pts = self._xy[list(x)]
        d = np.linalg.norm(pts[:, None, :] - pts[None, :, :], axis=-1)
        np.fill_diagonal(d, np.inf)
        return bool(d.min() >= self.min_spacing)

    # --- objective -----------------------------------------------------------
    def evaluate(self, x: Sequence[int]) -> int:
        return _aep(tuple(sorted(x)), self.name, _registry(self))

    # --- helpers for the searchers ------------------------------------------
    def random_solution(self, rng) -> list[int]:
        """Greedily pick compatible candidates at random; restart if it gets stuck.

        Sampling M indices independently almost never satisfies the spacing rule,
        so every method needs this to reach the feasible region at all.
        """
        for _ in range(200):
            chosen: list[int] = []
            available = np.ones(self.n_candidates, dtype=bool)
            for _ in range(self.n_turbines):
                free = np.flatnonzero(available)
                if len(free) == 0:
                    break
                pick = int(rng.choice(free))
                chosen.append(pick)
                too_close = (
                    np.linalg.norm(self._xy - self._xy[pick], axis=1) < self.min_spacing
                )
                available &= ~too_close
            if len(chosen) == self.n_turbines:
                return chosen
        raise SystemExit(f"{self.name}: cannot place {self.n_turbines} turbines")

    def repair(self, x: Sequence[int], rng) -> list[int] | None:
        """Keep a compatible prefix of the proposal, refill the rest at random."""
        chosen: list[int] = []
        available = np.ones(self.n_candidates, dtype=bool)

        def take(pick: int) -> None:
            chosen.append(pick)
            available[:] &= np.linalg.norm(self._xy - self._xy[pick], axis=1) >= (
                self.min_spacing
            )

        for v in x:
            v = int(v) % self.n_candidates
            if len(chosen) < self.n_turbines and available[v]:
                take(v)
        while len(chosen) < self.n_turbines:
            free = np.flatnonzero(available)
            if len(free) == 0:
                return None
            take(int(rng.choice(free)))
        return chosen


_INSTANCES: dict[str, WindFarm] = {}


def _registry(inst: WindFarm) -> str:
    _INSTANCES[inst.name] = inst
    return inst.name


@lru_cache(maxsize=200_000)
def _aep(chosen: tuple[int, ...], name: str, _key: str) -> int:
    """AEP of a layout, in MWh scaled by SCALE.

    Keyed on the *sorted* selection, since a layout does not care in which order
    its turbines were chosen -- without that, the M! orderings of one layout
    would each be simulated separately.
    """
    inst = _INSTANCES[name]
    wfm = _wind_farm_model(inst.n_turbines)
    pts = inst._xy[list(chosen)]
    gwh = wfm.aep(pts[:, 0], pts[:, 1]).sum()
    return int(float(gwh) * 1000 * SCALE)


def simulation_count() -> int:
    """Distinct wake evaluations so far -- cache misses, the real cost of a search."""
    return _aep.cache_info().misses


def method_greedy_exact(problem: WindFarm, oracle, rng) -> None:
    """Exact greedy: place turbines one at a time, each at the best free candidate.

    Scores every remaining candidate by the *true* AEP of the resulting partial
    layout, so it costs about `n_turbines * n_candidates` oracle calls, and takes
    the best. Then random restarts for whatever budget is left.

    This is ours, not anyone's published method, and the distinction matters.
    It was originally named after TopFarm's `smart_start` and described as "the
    same idea", which overstated the connection in both directions:

      - TopFarm's scores a step with one vectorised AEP-*map* pass -- the
        standalone AEP of a probe turbine sitting in the existing wake field,
        which ignores the new turbine's wake back onto the turbines already
        placed. It costs 0 or `n_turbines` evaluations, not one per candidate.
        This one optimises the real objective and pays ~n_candidates times more
        for it, so it is a stronger greedy at far higher cost. Not a
        reimplementation, and its evaluation count says nothing about TopFarm's.
      - TopFarm presents `smart_start` as a warm start for a subsequent
        optimiser ("improve your initial layout before optimization"), never as
        a method in its own right.

    Nor is it from the IEA37 Case Study 1 comparison: that paper's entrants were
    continuous optimisers, the best being SNOPT with Wake Expansion Continuation.
    So treat this as a reasonable domain-specific greedy to beat, and not as
    evidence about any published algorithm. See FINDINGS.md #22.
    """
    chosen: list[int] = []
    available = np.ones(problem.n_candidates, dtype=bool)
    while len(chosen) < problem.n_turbines and not oracle.exhausted():
        free = np.flatnonzero(available)
        if len(free) == 0:
            break
        best, best_val = None, None
        for cand in free:
            trial = sorted([*chosen, int(cand)])
            # Score the partial layout; the oracle only records complete ones.
            val = _aep(tuple(trial), problem.name, _registry(problem))
            if best_val is None or val > best_val:
                best, best_val = int(cand), val
            if oracle.exhausted():
                break
        if best is None:
            break
        chosen.append(best)
        available &= np.linalg.norm(problem._xy - problem._xy[best], axis=1) >= (
            problem.min_spacing
        )
    if len(chosen) == problem.n_turbines:
        oracle(chosen)
    while not oracle.exhausted():
        oracle(problem.random_solution(rng))


# Empty on purpose: `greedy-exact` is ours, not TopFarm's and not an IEA37
# entrant (FINDINGS.md #22). The published comparison for this benchmark lives
# in analysis/literature.py, which sets our AEP against all ten case-study
# submissions directly.
SOURCE_METHODS: dict[str, str] = {}


def extra_methods() -> dict:
    return {"greedy-exact": method_greedy_exact}


def solution_to_x(solution: dict) -> list[int] | None:
    """Recover a layout from a recorded solution, MiniZinc's or a baseline's.

    The two sides encode the same choice differently (see the module docstring),
    so validation has to speak both.
    """
    if "x" in solution:                       # baseline: candidate indices
        return [int(v) for v in solution["x"]]
    if "sel" in solution:                     # MiniZinc: one 0/1 per candidate
        return [i for i, v in enumerate(solution["sel"]) if int(v) == 1]
    return None


def load(paths: Sequence[Path]) -> WindFarm:
    for p in paths:
        candidate = p if p.suffix == ".json" else p.with_suffix(".json")
        if candidate.exists():
            return WindFarm(**json.loads(candidate.read_text()))
    raise SystemExit(f"no instance json alongside {[str(p) for p in paths]}")


def main() -> None:
    from bb.protocol import serve

    inst = WindFarm(**json.loads(Path(sys.argv[1]).read_text()))
    _registry(inst)

    def oracle(ints: list[int], _floats: list[float]) -> list[int]:
        # The model sends one 0/1 per candidate.
        chosen = tuple(i for i, v in enumerate(ints) if v)
        if len(chosen) != inst.n_turbines:
            raise SystemExit(
                f"expected {inst.n_turbines} turbines, model selected {len(chosen)}"
            )
        return [_aep(chosen, inst.name, _registry(inst))]

    serve(oracle, extra=lambda: {"simulations": simulation_count()})


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    main()
