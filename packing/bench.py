#!/usr/bin/env python3
"""Run the square-packing experiment, locally or on SLURM.

    uv run python packing/bench.py all --name prelim --jobs 4
    uv run python packing/bench.py main --name final --slurm
    uv run python packing/bench.py long --name try --dry-run
    uv run python packing/bench.py gaps --name prelim --jobs 4

Two run sets, each with one time limit:

    main   each configuration's (instance, model) cells in MAIN     60 s
    long   the decisive pairs and the partridge runs in LONG        300 s

There are three families: consecutive squares in the smallest square (`sq`),
consecutive squares in a fixed rectangle (`rect`, a decision problem) and
minimizing partridge packing (`partridge`). The family fixes the search
(FAMILY_SEARCH): side first, smallest first, on `sq`, so the first packing is
optimal and the rest of the run is the proof; branch and bound from the board
downwards on `partridge`; and on `rect` the side is fixed, so the two are the
same. A model key is a file in models/ (MODELS), and a configuration is a
solver with fixed or free search (SETTINGS).

Each solver runs the instances matched to its strength: the comparison is
only within a solver, and Chuffed, Huub and CP-SAT prove in a second what
takes Gecode a minute. mzn-bench crosses every instance row with every
configuration, and the search file depends on the family, so a run set is one
mzn-bench run per family and configuration, in
results/<name>/<run set>/<family>/<configuration>/, with one row per
(instance, model) cell.

`gaps` runs only what the showcase study did not (study.py imports its runs
first): the missing cells of each run set and configuration.

Raw results go to packing/results/<name>/. analysis.py reads them, with the
imported runs. With --slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
INSTANCES_DIR = HERE / "instances"
RESULTS = HERE / "results"

# A run's memory cap. The largest model (the order blackbox on partridge-n10,
# 55 squares) stays far below it.
MEM_CAP_MB = 4096

FAMILIES = ["sq", "rect", "partridge"]
FAMILY_SEARCH = {"sq": "up", "rect": "down", "partridge": "down"}

# Plain models, blackbox models, and the blackbox each one adds.
PLAIN = ["so-split", "lb-disj", "cheb-shell", "so-interval"]
BLACKBOX = {
    "so-split-strip": ("so-split", "strip"),
    "so-split-waste": ("so-split", "waste"),
    "so-split-both": ("so-split", "strip and waste"),
    "bb-colmajor": ("lb-disj", "column-major order"),
    "bb-chebyshev": ("cheb-shell", "Chebyshev order"),
    "bb-colmajor-waste": ("bb-colmajor", "waste"),
    "bb-chebyshev-waste": ("bb-chebyshev", "waste"),
}
MODELS = [*PLAIN, *BLACKBOX]


@dataclass(frozen=True)
class Setting:
    """A solver with fixed or free search: one mzn-bench configuration per family."""

    solver: str
    free: bool = False


SETTINGS = {
    "gecode": Setting(solvers.GECODE),
    "chuffed": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub": Setting(solvers.HUUB),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat": Setting(solvers.CPSAT),
    "cpsat-free": Setting(solvers.CPSAT, free=True),
}

# (instance, model) cells per configuration.
Cells = dict[str, list[tuple[str, str]]]

SQ = {n: f"sq-n{n}" for n in range(2, 36)}
PARTRIDGE = [f"partridge-n{n}" for n in (8, 9, 10)]
# For N = 18..21, the optimal box of Huang and Korf (2013) and three
# infeasible candidates (instances/generate.py).
RECT_N18_N21 = [
    "rect-n18-69x31",
    "rect-n18-61x35",
    "rect-n18-52x41",
    "rect-n18-71x30",
    "rect-n19-53x47",
    "rect-n19-54x46",
    "rect-n19-71x35",
    "rect-n19-69x36",
    "rect-n20-85x34",
    "rect-n20-76x38",
    "rect-n20-74x39",
    "rect-n20-78x37",
    "rect-n21-88x38",
    "rect-n21-76x44",
]
# The rectangles Chuffed does not prove in a second, up to N = 22.
RECT_HARD = [
    "rect-n19-54x46",
    "rect-n20-85x34",
    "rect-n20-76x38",
    "rect-n21-88x38",
    "rect-n21-76x44",
    "rect-n22-98x39",
    "rect-n22-78x49",
    "rect-n22-91x42",
]
LCG_INSTANCES = [
    SQ[20],
    SQ[22],
    SQ[23],
    SQ[24],
    "rect-n19-54x46",
    "rect-n20-85x34",
    "rect-n20-76x38",
    "rect-n21-76x44",
    "rect-n22-78x49",
    "rect-n22-98x39",
]

STRIP = ["so-split", "so-split-strip"]
ORDER = ["lb-disj", "bb-colmajor"]
PARTRIDGE_ORDER = ["cheb-shell", "bb-chebyshev"]


def cross(instances: list[str], models: list[str]) -> list[tuple[str, str]]:
    return [(i, m) for i in instances for m in models]


# Each block is one comparison (README, "Configurations"). Every blackbox
# model is paired in analysis.py with the plain model it extends, under the
# same configuration.
MAIN: Cells = {
    "gecode": [
        # The wasted-space blackboxes on the strongest plain model, and the 2D
        # bound on the order search, where it can fire.
        *cross(
            [SQ[n] for n in range(18, 24)],
            [*STRIP, "so-split-waste", *ORDER, "bb-colmajor-waste"],
        ),
        *cross(RECT_N18_N21, STRIP),
        # The order blackbox against the partridge post's disjunctive model,
        # with the same search, on sizes where both can finish.
        *cross([SQ[n] for n in range(13, 18)], ORDER),
        # The partridge post's setting: anytime quality.
        *cross(PARTRIDGE, [*ORDER, *PARTRIDGE_ORDER, "bb-chebyshev-waste", *STRIP]),
    ],
    **{
        s: [
            *cross(PARTRIDGE, [*PARTRIDGE_ORDER, *STRIP]),
            *cross([SQ[n] for n in range(20, 25)] + RECT_HARD, STRIP),
        ]
        for s in ("chuffed", "chuffed-free")
    },
    **{s: cross(LCG_INSTANCES, STRIP) for s in ("huub", "huub-free", "cpsat", "cpsat-free")},
}

# The study's second pass: for each solver's best plain model and the
# blackbox, the side of each pair that did not finish within 60 s. And the
# partridge family at the longer limit, where the anytime quality of the
# order searches shows.
LONG: Cells = {
    "gecode": [
        ("rect-n19-71x35", "so-split"),
        ("rect-n20-74x39", "so-split"),
        ("rect-n20-76x38", "so-split"),
        ("rect-n20-78x37", "so-split"),
        ("rect-n20-78x37", "so-split-strip"),
        ("rect-n21-76x44", "so-split"),
        *cross(PARTRIDGE, [*ORDER, *PARTRIDGE_ORDER, "bb-chebyshev-waste", *STRIP]),
    ],
    "chuffed": [
        ("rect-n20-76x38", "so-split"),
        ("rect-n21-88x38", "so-split"),
        ("rect-n21-88x38", "so-split-strip"),
        *cross(PARTRIDGE, [*PARTRIDGE_ORDER, *STRIP]),
    ],
    "chuffed-free": cross(PARTRIDGE, [*PARTRIDGE_ORDER, *STRIP]),
    "huub": [
        ("rect-n20-76x38", "so-split"),
        ("rect-n22-98x39", "so-split"),
        ("rect-n22-98x39", "so-split-strip"),
    ],
    "cpsat": [("rect-n20-76x38", "so-split"), ("rect-n20-76x38", "so-split-strip")],
}


@dataclass(frozen=True)
class RunSet:
    cells: Cells
    timeout_s: int


def family(instance: str) -> str:
    return instance.split("-n")[0]


def run_sets() -> dict[str, RunSet]:
    return {"main": RunSet(MAIN, 60), "long": RunSet(LONG, 300)}


def data_file(name: str, root: Path = INSTANCES_DIR) -> Path:
    """The .dzn file of an instance name."""
    return root / f"{name}.dzn"


def model_file(key: str) -> Path:
    return MODELS_DIR / f"{key}.mzn"


def write_instance_list(rows: list[tuple[str, str]], path: Path, data=data_file) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for name, key in rows:
            w.writerow([name, str(model_file(key)), str(data(name))])


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    key = Path(model_field).stem
    if key not in MODELS:
        raise KeyError(f"no model {key}")
    return key


def gaps(sets: dict[str, RunSet], done: set[tuple[str, str, str, int]]) -> dict[str, RunSet]:
    """The cells of `sets` not in `done`, as run sets of the same names.

    `done` holds (instance, model key, configuration, time limit) of the
    imported runs.
    """
    out = {}
    for name, spec in sets.items():
        cells = {
            s: [(i, m) for i, m in rows if (i, m, s, spec.timeout_s) not in done]
            for s, rows in spec.cells.items()
        }
        cells = {s: rows for s, rows in cells.items() if rows}
        if cells:
            out[name] = RunSet(cells, spec.timeout_s)
    return out


def configuration(name: str, search: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB),
        free_search=s.free,
        extra_model_files=[MODELS_DIR / f"search-{search}.mzn"],
    )


def run(
    run_set: str,
    spec: RunSet,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    data=data_file,
    family_search: dict[str, str] = FAMILY_SEARCH,
) -> None:
    """One mzn-bench run per family and configuration, in out_dir/<family>/<configuration>/."""
    for setting, cells in spec.cells.items():
        for fam in FAMILIES:
            rows = [(i, m) for i, m in cells if family(i) == fam]
            if not rows:
                continue
            run_dir = out_dir / fam / setting
            instances = run_dir / "instances.csv"
            write_instance_list(rows, instances, data)
            search = family_search[fam]
            print(f"==> {run_set}/{fam}/{setting}: {len(rows)} runs, {spec.timeout_s} s")
            bench.run(
                instances=instances,
                base=HERE,
                configurations=[configuration(setting, search, run_dir)],
                out_dir=run_dir,
                timeout=timedelta(seconds=spec.timeout_s),
                job_name=f"packing-{run_set}-{fam}-{setting}",
                mem_cap_mb=MEM_CAP_MB,
                slurm=slurm,
                jobs=jobs,
                dry_run=dry_run,
                extra={
                    "run_set": run_set,
                    "family": fam,
                    "search": search,
                    "timeout_s": spec.timeout_s,
                },
            )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sets = run_sets()
    p.add_argument("run_set", choices=[*sets, "all", "gaps"])
    p.add_argument("--name", required=True, help="results go to results/<name>/<run set>/")
    p.add_argument("--slurm", action="store_true")
    p.add_argument("--jobs", type=int, default=1, help="local runs at a time")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    if args.run_set == "gaps":
        from packing import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo = gaps(sets, done)
    else:
        todo = {name: sets[name] for name in (sets if args.run_set == "all" else [args.run_set])}

    for name, spec in todo.items():
        run(
            name,
            spec,
            RESULTS / args.name / name,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
