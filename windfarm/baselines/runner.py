"""Baseline optimizers, run against the same oracle the MiniZinc models call.

The comparison the paper needs is *same oracle, different searcher*: every method
here evaluates exactly the function `bb/<benchmark>.py` serves to MiniZinc, so a
difference in results is a difference in search, not in problem definition.

Results land in mzn-bench's own file layout (see harness.ResultWriter), so the
MiniZinc runs and these share one analysis path.

    uv run python -m baselines.runner --benchmark windfarm \\
        --method de --instances instances.csv --row 1 --timeout 60 --out results/

Each benchmark module in `bb/` supplies the problem (see `Problem` below) and may
register extra domain-specific methods via `extra_methods()`; those are the
"methods existing in the literature" comparators.
"""

from __future__ import annotations

import argparse
import importlib
import math
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np

from harness import ResultWriter, read_instances


class OutOfBudget(Exception):
    """Raised inside the oracle to stop a searcher that ignores wall-clock."""


@runtime_checkable
class Problem(Protocol):
    n: int
    bounds: list[tuple[int, int]]
    sense: str  # "min" or "max"

    def evaluate(self, x: Sequence[int]) -> float: ...
    def is_feasible(self, x: Sequence[int]) -> bool: ...
    def random_solution(self, rng: np.random.Generator) -> list[int]: ...
    def repair(self, x: Sequence[int], rng: np.random.Generator) -> list[int] | None: ...

    # Optional: scipy constraint objects, so differential evolution is told the
    # feasible region rather than only discovering it through +inf. Keeps the
    # comparison about *propagation*, not about withholding the constraints.
    def scipy_constraints(self) -> tuple: ...


class Oracle:
    """Counts evaluations, enforces the budget, and records every improvement.

    Always presents a *minimisation* face to the searchers; the true objective
    (in the benchmark's own sense) is what gets recorded and reported.

    `repair` decides what happens to an infeasible proposal. Searchers that
    cannot express the constraints -- differential evolution over a box, TPE over
    independent integer ranges -- need it, and without it they are not a fair
    comparison: on ta-l-loose, both spend their entire budget without ever
    reaching a feasible point (scipy reports `MAXCV = 356`, Optuna proposed 630
    infeasible layouts and evaluated none). Repairing is what a practitioner
    would actually do, so that is what they are measured with.
    """

    def __init__(
        self,
        problem: Problem,
        writer: ResultWriter,
        timeout: float,
        max_evals: int,
        rng: np.random.Generator,
        repair: bool = False,
    ):
        self.problem = problem
        self.writer = writer
        self.timeout = timeout
        self.max_evals = max_evals
        self.rng = rng
        self.repair = repair
        self.evals = 0
        self.infeasible = 0
        self.repaired = 0
        self.best: float | None = None
        self.best_x: list[int] | None = None
        self._start = time.perf_counter()
        self._sign = 1.0 if problem.sense == "min" else -1.0

    @property
    def elapsed(self) -> float:
        return time.perf_counter() - self._start

    def exhausted(self) -> bool:
        return self.elapsed >= self.timeout or self.evals >= self.max_evals

    def __call__(self, x: Sequence[int]) -> float:
        """Minimisation view. Points that stay infeasible cost +inf, unrecorded."""
        if self.exhausted():
            raise OutOfBudget
        xi = [int(round(v)) for v in x]
        if not self.problem.is_feasible(xi):
            if not self.repair:
                self.infeasible += 1
                return math.inf
            fixed = self.problem.repair(xi, self.rng)
            if fixed is None:
                self.infeasible += 1
                return math.inf
            self.repaired += 1
            xi = fixed
        self.evals += 1
        obj = self.problem.evaluate(xi)
        if self.best is None or self._sign * obj < self._sign * self.best:
            self.best, self.best_x = obj, xi
            self.writer.record(obj, {"x": xi})
        return self._sign * obj


# --- generic searchers -------------------------------------------------------
# Each takes (problem, oracle, rng) and runs until the oracle cuts it off.


def method_random(problem: Problem, oracle: Oracle, rng: np.random.Generator) -> None:
    """Uniform random feasible sampling. The floor every other method must beat."""
    while not oracle.exhausted():
        oracle(problem.random_solution(rng))


def method_ils(problem: Problem, oracle: Oracle, rng: np.random.Generator) -> None:
    """Iterated local search: perturb the incumbent, keep improvements, restart on stall."""
    cur = problem.random_solution(rng)
    cur_val = oracle(cur)
    stall = 0
    while not oracle.exhausted():
        k = 1 + int(rng.integers(0, max(1, problem.n // 4)))
        cand = list(cur)
        for i in rng.choice(problem.n, size=min(k, problem.n), replace=False):
            lo, hi = problem.bounds[i]
            cand[i] = int(rng.integers(lo, hi + 1))
        fixed = problem.repair(cand, rng)
        if fixed is None:
            continue
        val = oracle(fixed)
        if val < cur_val:
            cur, cur_val, stall = fixed, val, 0
        else:
            stall += 1
            if stall > 50:  # ponytail: fixed restart threshold, tune if it plateaus
                cur = problem.random_solution(rng)
                cur_val = oracle(cur)
                stall = 0


# scipy's own convergence check, not our budget, must never be what stops a run:
# "equal wall-clock" is the whole basis of the comparison, and DE's default
# tol=0.01 lets it declare victory and return early whenever the population's
# fitness spread gets tight. That happens fast when proposals are repaired
# (method_de): repair is a deterministic prefix-then-fill construction, so many
# raw population members collapse onto the same or near-identical feasible
# layout, and the population "converges" in a handful of generations -- 1.9s and
# 1440 calls on wf-16-coarse, verified locally, where every other method used its
# full budget. `tol=0` makes `population std <= atol + tol * |mean|` require an
# exactly-zero spread, which only our own OutOfBudget will end the run early.
DE_NO_EARLY_STOP = {"tol": 0, "maxiter": 10**9}


def method_de(problem: Problem, oracle: Oracle, rng: np.random.Generator) -> None:
    """scipy differential evolution over the box, proposals repaired by the oracle."""
    from scipy.optimize import differential_evolution

    differential_evolution(
        lambda x: oracle(x),
        bounds=problem.bounds,
        integrality=np.ones(problem.n, dtype=bool),
        seed=int(rng.integers(0, 2**31 - 1)),
        polish=False,
        init="halton",
        **DE_NO_EARLY_STOP,
    )


def method_de_cons(problem: Problem, oracle: Oracle, rng: np.random.Generator) -> None:
    """Differential evolution told the linear constraints instead of repairing.

    The comparison to `de`: this is what a blackbox optimizer can do when the
    constraints are handed to it in the only form it accepts. It is kept because
    the failure is the point -- with 24 integer variables and 11 linear
    constraints scipy does not reach the feasible region at all.
    """
    from scipy.optimize import differential_evolution

    differential_evolution(
        lambda x: oracle(x),
        bounds=problem.bounds,
        integrality=np.ones(problem.n, dtype=bool),
        constraints=getattr(problem, "scipy_constraints", tuple)(),
        seed=int(rng.integers(0, 2**31 - 1)),
        polish=False,
        init="halton",
        **DE_NO_EARLY_STOP,
    )


def method_tpe(problem: Problem, oracle: Oracle, rng: np.random.Generator) -> None:
    """Optuna TPE -- the standard hyperparameter-optimisation comparator."""
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)

    def objective(trial: optuna.Trial) -> float:
        # Stop through the study rather than letting OutOfBudget escape: Optuna
        # logs a full traceback for every failed trial, which buries the real
        # output of a cluster run. Catching it here is also race-free, unlike
        # checking the budget before the call.
        x = [trial.suggest_int(f"x{i}", lo, hi) for i, (lo, hi) in enumerate(problem.bounds)]
        try:
            return oracle(x)
        except OutOfBudget:
            trial.study.stop()
            return math.inf

    study = optuna.create_study(
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=int(rng.integers(0, 2**31 - 1))),
    )
    study.optimize(objective, timeout=oracle.timeout, catch=())


GENERIC_METHODS: dict[str, Callable[[Problem, Oracle, np.random.Generator], None]] = {
    "random": method_random,
    "ils": method_ils,
    "de": method_de,
    "de-cons": method_de_cons,
    "tpe": method_tpe,
}

# Searchers that cannot express the constraints themselves, and so are given the
# benchmark's repair operator. `de-cons` is excluded on purpose: it is the
# control showing what happens without one.
NEEDS_REPAIR = {"de", "tpe"}


def load_benchmark(name: str):
    return importlib.import_module(f"bb.{name}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--benchmark", required=True, help="module name under bb/")
    p.add_argument("--method", required=True)
    p.add_argument("--instances", type=Path, required=True)
    p.add_argument("--row", type=int, required=True, help="1-based row of instances.csv")
    p.add_argument("--timeout", type=float, required=True, help="seconds")
    p.add_argument("--max-evals", type=int, default=10**9)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)

    module = load_benchmark(args.benchmark)
    instance = next(i for i in read_instances(args.instances) if i.row == args.row)
    data = [args.instances.parent / f if not f.is_absolute() else f for f in instance.data_files]
    problem = module.load(data)

    methods = GENERIC_METHODS | getattr(module, "extra_methods", dict)()
    if args.method not in methods:
        raise SystemExit(f"unknown method {args.method!r}; have {sorted(methods)}")

    rng = np.random.default_rng(args.seed)
    config = f"baseline-{args.method}"
    # file_id, not `config`, for the filename: BASELINE_SEEDS runs of this same
    # (row, config) execute as separate processes -- concurrently, under SLURM --
    # and without a seed-unique filename they clobber each other's result files
    # (see harness.ResultWriter.file_id).
    with ResultWriter(
        args.out, instance, config,
        extra_stats={"seed": args.seed}, file_id=f"{config}-seed{args.seed}",
    ) as writer:
        oracle = Oracle(
            problem,
            writer,
            args.timeout,
            args.max_evals,
            rng,
            repair=args.method in NEEDS_REPAIR,
        )
        try:
            methods[args.method](problem, oracle, rng)
        except OutOfBudget:
            pass
        writer.close(
            status="SATISFIED" if oracle.best is not None else "UNKNOWN",
            blackbox_evals=oracle.evals,
            # Distinct oracle runs, i.e. cache misses. This is the honest cost:
            # the evaluation count includes points the searcher revisits.
            simulations=getattr(module, "simulation_count", lambda: None)(),
            infeasible_proposals=oracle.infeasible,
            repaired_proposals=oracle.repaired,
            method=args.method,
            seed=args.seed,
        )


if __name__ == "__main__":
    main()
