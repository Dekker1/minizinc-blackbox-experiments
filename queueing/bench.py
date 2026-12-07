#!/usr/bin/env python3
"""Run the queueing-control experiment, locally or on SLURM.

    uv run python queueing/bench.py final --name final --slurm
    uv run python queueing/bench.py final-highs --name final-highs --slurm
    nice -n 10 uv run python queueing/bench.py prelim --name prelim
    uv run python queueing/bench.py final --name try --dry-run

Run sets:

- `all`: the final grid, the first five paper-style instances per capacity
  S (50 instances, in instances/paper/; run instances/generate.py prepare
  first), 300 s each, compilation included. `final` runs it;
- `prelim`: the local preliminary subset, the first two instances per
  capacity S (20 instances, the prototype's), 60 s each;
- `highs`: a preliminary run set of HiGHS alone, every paper-style instance
  x the HiGHS cells in HIGHS_CELLS, 180 s each.

`final-highs` is the optional HiGHS part of the final grid, a job set of its
own under its own run name: the run set `highs`, so that analysis.py and
highs-blackbox/analysis.py read it, with the locked HiGHS variants of
HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at the final grid's
300 s.

A model key names a formulation of the policy value (MODELS); a
configuration is a solver with the model's search (the paper's: switching
points in order, smallest value first) or with free search (SETTINGS).
Gecode runs only with the model's search: Gecode 6.6.2 accepts -f but
ignores it, so a free-search configuration would repeat `gecode`.

The final grid runs, per configuration, the locked plain and blackbox
formulations (FINAL_MODELS) and the dense blueprint as an ablation
(ABLATIONS). The preliminary run set, which chose them, runs every
formulation its solver can run (FORMULATIONS): Gecode the two float models,
the table and the blackbox with the exact and the dense reason blueprint;
Chuffed, Huub and CP-SAT the table and both blackboxes. HiGHS ignores
search annotations, so it has one configuration, `highs`, which runs only
in a run set of its own (HIGHS_CELLS): the table and both blackboxes. It
cannot run the float models, which need quadratic float constraints that
the linear library does not provide. `highs` explains the blackbox's
bounds to its conflict analysis from the reason blueprint, exact or dense;
`highs-noreason` is the ablation without explanations
(MZN_MIP_BLACKBOX_REASONS, see highs-blackbox/README.md). Neither is in
the final grid. Two filters apply per instance:

- the table runs only up to TABLE_MAX_POLICIES policies. MiniZinc builds it
  at flattening time, which MiniZinc's -t does not stop; past about 10^6
  policies it no longer compiles within the limit, and the limit is not
  enforced during compilation;
- the PSums float model, a recorded variant (the flow model is the Gecode
  baseline), runs only up to capacity PSUMS_MAX_S. Beyond it, it found no
  solution within 30 s in the prototype and in this port.

Raw results go to queueing/results/<name>/<run set>/<configuration>/;
analysis.py reads them. Each run is single-threaded (-p 1 where the solver
takes it) and one run goes at a time unless --jobs says otherwise. With
--slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers
from common.bench import Cells, RunSet
from queueing.instances import generate

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
RESULTS = HERE / "results"

MEM_CAP_MB = 8_000
TIMEOUT_S = {"all": 300, "prelim": 60, "highs": 180}
# Instances per capacity S, the first ones in the generator's order.
PER_CAPACITY = {"all": 5, "prelim": 2, "highs": 30}
# The run sets that `final` runs.
FINAL = ["all"]

# The table compiled in 23 s at 1.7e5 policies and not within a minute at
# 2.0e6 in the prototype; tests/test_queueing.py and the analysis record
# the compile times of every table run.
TABLE_MAX_POLICIES = 1_000_000
PSUMS_MAX_S = 30

# Model key: (file, uses the blackbox, description).
MODELS = {
    "flow": ("queue-float-flow.mzn", False, "float model on unnormalised probabilities (Gecode)"),
    "psums": ("queue-float.mzn", False, "the paper's PSums float model (Gecode)"),
    "table": ("queue-table.mzn", False, "a table of all B-feasible policies and their wq"),
    "bb": ("queue-bb.mzn", True, "the blackbox, exact reason blueprint"),
    "bb-dense": ("queue-bb-dense.mzn", True, "the blackbox, dense default blueprint"),
}
PLAIN = [m for m, (_, bb, _) in MODELS.items() if not bb]
BLACKBOX = [m for m, (_, bb, _) in MODELS.items() if bb]


@dataclass(frozen=True)
class Setting:
    """A solver with the model's search or with free search."""

    solver: str
    free: bool = False
    env: dict = field(default_factory=dict)


SETTINGS = {
    "gecode": Setting(solvers.GECODE),
    "chuffed": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub": Setting(solvers.HUUB),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat": Setting(solvers.CPSAT),
    "cpsat-free": Setting(solvers.CPSAT, free=True),
    "highs": Setting(solvers.HIGHS),
    "highs-noreason": Setting(solvers.HIGHS, env={"MZN_MIP_BLACKBOX_REASONS": "none"}),
}
# The configurations of every run set but `highs`.
GRID_SETTINGS = [s for s, v in SETTINGS.items() if v.solver != solvers.HIGHS]

# Solvers whose config takes -p; the others are single-threaded anyway.
TAKES_THREADS = {solvers.GECODE, solvers.CPSAT, solvers.HIGHS}

FORMULATIONS = {
    s: (["flow", "psums", "table", "bb", "bb-dense"] if v.solver == solvers.GECODE else
        ["table", "bb", "bb-dense"])
    for s, v in SETTINGS.items()
    if v.solver != solvers.HIGHS
}  # fmt: skip

# The formulations HiGHS runs in `highs`: every one it can, the table and
# both blackboxes. Both blackboxes are bounds blackboxes, which HiGHS
# explains by default; the ablation runs them without explanations. There
# is no value blackbox, so no ablation that explains one.
HIGHS_CELLS = {
    "highs": ["table", "bb", "bb-dense"],
    "highs-noreason": ["bb", "bb-dense"],
}

# The locked variants of the final grid: (plain, blackbox) per configuration.
# Each is the analysis's best variant in the preliminary run (README,
# "Results"): the most instances proved, then the lowest mean PAR2.
# Chuffed, Huub and CP-SAT have one plain formulation, the table. In every
# configuration the two blueprints prove the same instances and the exact
# one has the lower total time (the limit for a run without a proof).
FINAL_MODELS = {
    # flow and table each prove 7 of 20, flow in 811 s against 843 s
    # (PSums proves 2); bb proves 16, in 258.5 s against bb-dense's 258.6 s.
    "gecode": ("flow", "bb"),
    # bb proves 16 of 20 (the table 7), in 260.5 s against 260.7 s.
    "chuffed": ("table", "bb"),
    # bb proves all 20 (the table 7), in 7.9 s against 8.1 s.
    "chuffed-free": ("table", "bb"),
    # bb proves 16 of 20 (the table 7), in 272.8 s against 285.6 s.
    "huub": ("table", "bb"),
    # bb proves all 20 (the table 7), in 9.0 s against 11.4 s.
    "huub-free": ("table", "bb"),
    # bb proves 18 of 20 (the table 6), in 138.0 s against 138.4 s.
    "cpsat": ("table", "bb"),
    # bb proves all 20 (the table 6), in 10.727 s against 10.730 s, within
    # noise: CP-SAT's free search is not deterministic.
    "cpsat-free": ("table", "bb"),
}
# The blueprint ablation: the dense default blueprint next to the exact one.
ABLATIONS = ["bb-dense"]
FINAL_FORMULATIONS = {s: [*FINAL_MODELS[s], *ABLATIONS] for s in GRID_SETTINGS}

# The HiGHS final grid's locked variants, as (setting, model key), without
# the ablation without explanations. There is no preliminary HiGHS run on
# the paper instances; the evidence is the cross-check on instances/small
# (S = 6 to 12, 20 s), where HiGHS proves every instance with the table and
# both blackboxes, each in about 1 s at one node. Plain: the table, the only
# plain formulation HiGHS can run (flow and PSums need quadratic float
# constraints). Blackbox: bb, the exact blueprint, which every configuration
# of the final grid locks; the cross-check does not separate the blueprints.
HIGHS_FINAL = [("highs", "table"), ("highs", "bb")]

# Final-grid instances at the smallest capacities only: for HiGHS the table
# spends most of the limit compiling. Every one is under TABLE_MAX_POLICIES,
# so the table runs on each. They span 10 policies (q-s010-5), the 120 and
# 210 of S = 10, and the 15504 to 167960 of every S = 20 instance, where the
# table is largest (it compiled in 23 s at 1.7e5 policies in the prototype).
HIGHS_FINAL_INSTANCES = ["q-s010-1", "q-s010-3", "q-s010-5", "q-s020-1", "q-s020-2",
                         "q-s020-3", "q-s020-4", "q-s020-5"]  # fmt: skip


def formulations(run_set: str) -> dict[str, list[str]]:
    """The model keys each configuration runs in `run_set`."""
    if run_set == "highs":
        return HIGHS_CELLS
    return FINAL_FORMULATIONS if run_set in FINAL else FORMULATIONS


def runs_on(stem: str, key: str, policies: int) -> bool:
    """Whether formulation `key` runs on instance `stem` with this many policies."""
    if key == "table":
        return policies <= TABLE_MAX_POLICIES
    if key == "psums":
        return int(stem.split("-s", 1)[1].split("-", 1)[0]) <= PSUMS_MAX_S
    return True


def stems(run_set: str) -> list[str]:
    """The first PER_CAPACITY[run_set] paper instances per capacity."""
    n = PER_CAPACITY[run_set]
    return [s for s in generate.paper_stems() if int(s.rsplit("-", 1)[1]) <= n]


def cells(run_set: str, policies: dict[str, int] | None = None) -> Cells:
    """(instance, model key) cells per configuration."""
    pol = policies if policies is not None else generate.paper_policies()
    return {
        s: [(i, m) for i in stems(run_set) for m in ms if runs_on(i, m, pol[i])]
        for s, ms in formulations(run_set).items()
    }


def final_highs_run_sets() -> dict[str, RunSet]:
    """The HiGHS final grid: its instances with the locked HiGHS variants, at 300 s."""
    cells: dict[str, list[tuple[str, str]]] = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((i, key) for i in HIGHS_FINAL_INSTANCES)
    return {"highs": RunSet(cells, TIMEOUT_S[FINAL[0]])}


def run_sets(policies: dict[str, int] | None = None) -> dict[str, RunSet]:
    """Every run set: its cells at its time limit."""
    pol = policies if policies is not None else generate.paper_policies()
    return {name: RunSet(cells(name, pol), timeout_s) for name, timeout_s in TIMEOUT_S.items()}


def model_file(key: str) -> Path:
    return MODELS_DIR / MODELS[key][0]


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    name = Path(model_field).name
    for key, (file, _, _) in MODELS.items():
        if file == name:
            return key
    raise KeyError(f"no model {name}")


def data_file(stem: str, directory: Path = generate.PAPER) -> str:
    return str(directory / f"{stem}.dzn")


def write_instance_list(rows: list[tuple[str, str]], path: Path, data=data_file) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for stem, key in rows:
            w.writerow([stem, str(model_file(key)), data(stem)])


def configuration(name: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=s.env),
        free_search=s.free,
        processes=1 if s.solver in TAKES_THREADS else None,
    )


def run(
    spec: RunSet,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    data=data_file,
    run_set: str = "all",
) -> None:
    """One mzn-bench run per configuration, in out_dir/<configuration>/."""
    timeout_s = spec.timeout_s
    for setting, rows in spec.cells.items():
        if not rows:
            continue
        run_dir = out_dir / setting
        instances = run_dir / "instances.csv"
        write_instance_list(rows, instances, data)
        print(f"==> {run_set}/{setting}: {len(rows)} runs, {timeout_s} s", flush=True)
        bench.run(
            instances=instances,
            base=HERE,
            configurations=[configuration(setting, run_dir)],
            out_dir=run_dir,
            timeout=timedelta(seconds=timeout_s),
            job_name=f"queueing-{run_set}-{setting}",
            mem_cap_mb=MEM_CAP_MB,
            slurm=slurm,
            jobs=jobs,
            dry_run=dry_run,
            extra={"run_set": run_set, "timeout_s": timeout_s},
        )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "run_set",
        choices=["final", "final-highs", *TIMEOUT_S],
        help="final runs FINAL; final-highs the HiGHS final grid (HIGHS_FINAL)",
    )
    bench.add_run_arguments(p)
    p.add_argument("--settings", nargs="*", choices=list(SETTINGS), help="only these")
    p.add_argument("--timeout", type=int, help="override the run set's limit (seconds)")
    args = p.parse_args()

    if args.run_set == "final-highs":
        sets = final_highs_run_sets()
        names = list(sets)
        wanted = HIGHS_FINAL_INSTANCES
    else:
        sets = run_sets()
        names = FINAL if args.run_set == "final" else [args.run_set]
        wanted = [s for name in names for s in stems(name)]
    missing = [s for s in wanted if not Path(data_file(s)).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} instances missing: run instances/generate.py prepare")
    for name in names:
        todo = sets[name].cells
        if args.settings:
            todo = {s: rows for s, rows in todo.items() if s in args.settings}
        run(
            RunSet(todo, args.timeout or sets[name].timeout_s),
            RESULTS / args.name / name,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
            run_set=name,
        )


if __name__ == "__main__":
    main()
