#!/usr/bin/env python3
"""Run the fixed-energy experiment, locally or on SLURM.

    uv run python energy/bench.py all --name prelim --jobs 4
    uv run python energy/bench.py main --name final --slurm
    uv run python energy/bench.py long --name try --dry-run
    uv run python energy/bench.py gaps --name prelim --jobs 4
    uv run python energy/bench.py all --name prelim --only huub-pos huub-free --family pack

Two run sets, each with one time limit:

    main   17 instances x every (model, configuration) cell in CELLS   60 s
    long   the study's decisive pairs (LONG) at a longer limit        300 s

There are two problem families: free rectangle packing (`pack`, instances/)
and scheduling with fixed work content (`sched`, instances/sched/). A model
key names the same formulation in both (MODELS). A configuration is a solver
with one search (SEARCHES): `pos` places rectangles bottom-up or starts tasks
earliest first with the shapes last, `wdeg` is dom_w_deg with Luby restarts
(Gecode), and `shapes` fixes every shape first (Gecode). `-free` is
Chuffed's, Huub's or CP-SAT's free search with the `pos` annotation.

mzn-bench crosses every instance row with every configuration, and the
search file depends on the family, so a run set is one mzn-bench run per
family and configuration, in results/<name>/<run set>/<family>/<configuration>/,
with one row per (instance, model) cell. An instance row's `model` column is
the model file and its `data_file` the instance.

`gaps` runs only what the showcase study did not (study.py imports its runs
first): the missing cells of each run set and configuration. `--only` and
`--family` restrict any run set to some configurations or one family, to
rerun every cell a solver change can move.

Raw results go to energy/results/<name>/. analysis.py reads them, with the
imported runs. With --slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import os
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
RESULTS = HERE / "results"

# A run's memory cap. The largest model (the optional shapes of free-16)
# stays far below it.
MEM_CAP_MB = 4096

FAMILIES = ["pack", "sched"]

# The model of each key and family, a file in models/.
PLAIN = ["table", "altopt", "altvars"]
BLACKBOX = ["table-bb", "altopt-bb", "altvars-bb"]
ABLATION = ["table-bbweak"]
MODELS = {
    "pack": {
        "table": "pack-table.mzn",
        "altopt": "pack-altopt-shape.mzn",
        "altvars": "pack-altvars-shape.mzn",
        "table-bb": "pack-table-bb.mzn",
        "altopt-bb": "pack-altopt-shape-bb.mzn",
        "altvars-bb": "pack-altvars-shape-bb.mzn",
        "table-bbweak": "pack-table-bbweak.mzn",
    },
    "sched": {
        "table": "sched-table.mzn",
        "altopt": "sched-altopt.mzn",
        "altvars": "sched-altvars.mzn",
        "table-bb": "sched-table-bb.mzn",
        "altopt-bb": "sched-altopt-bb.mzn",
        "altvars-bb": "sched-altvars-bb.mzn",
        "table-bbweak": "sched-table-bbweak.mzn",
    },
}

# The solve item of each search and family, a file in models/.
SEARCHES = {
    "pos": {"pack": "search-positions.mzn", "sched": "search-sched-starts.mzn"},
    "wdeg": {"pack": "search-wdeg.mzn", "sched": "search-sched-wdeg.mzn"},
    "shapes": {"pack": "search-shapes.mzn", "sched": "search-sched-shapes.mzn"},
}


@dataclass(frozen=True)
class Setting:
    """A solver with one search: one mzn-bench configuration per family."""

    solver: str
    search: str
    free: bool = False
    flags: dict = field(default_factory=dict)


SETTINGS = {
    "gecode-pos": Setting(solvers.GECODE, "pos"),
    "gecode-wdeg": Setting(solvers.GECODE, "wdeg", flags={"restart": "luby"}),
    "gecode-shapes": Setting(solvers.GECODE, "shapes"),
    "chuffed-pos": Setting(solvers.CHUFFED, "pos"),
    "chuffed-free": Setting(solvers.CHUFFED, "pos", free=True),
    "huub-pos": Setting(solvers.HUUB, "pos"),
    "huub-free": Setting(solvers.HUUB, "pos", free=True),
    "cpsat-pos": Setting(solvers.CPSAT, "pos"),
    "cpsat-free": Setting(solvers.CPSAT, "pos", free=True),
}

# The models each configuration runs in `main`, on both families. Each
# solver gets its strongest plain models under each search (README,
# "Choosing the baselines"), and each of them with the blackbox added.
# The weak blackbox is the ablation, for Gecode and Chuffed's free search.
TABLE = ["table", "table-bb"]
CELLS = {
    "gecode-pos": [*TABLE, "table-bbweak"],
    "gecode-wdeg": TABLE,
    "gecode-shapes": ["altopt", "altopt-bb"],
    "chuffed-pos": TABLE,
    "chuffed-free": ["table", "altvars", "table-bb", "altvars-bb", "table-bbweak"],
    "huub-pos": TABLE,
    "huub-free": TABLE,
    "cpsat-pos": TABLE,
    "cpsat-free": TABLE,
}

# Free packing from instances nearly every configuration proves to ones
# nothing proves in the limit, three random instances with 24 rectangles,
# and six PSPLIB j30 instances with resource factor 1.
MAIN_INSTANCES = {
    "pack": [
        *(f"free-{n}" for n in range(9, 17)),
        *(f"rand-n24-s{s}" for s in (1, 2, 3)),
    ],
    "sched": [f"j30{s}_{k}-f2" for s in (13, 29, 45) for k in (1, 2)],
}

# The study's second pass: for each solver's best plain model and the
# blackbox, the side of each pair that did not finish within 60 s, at 300 s.
LONG = {
    "gecode-pos": [
        *(
            (i, "table")
            for i in [
                "free-9",
                "free-10",
                "free-12",
                "free-13",
                "rand-n24-s1",
                "rand-n24-s3",
                "j3013_1-f2",
                "j3013_2-f2",
                "j3029_1-f2",
                "j3045_1-f2",
                "j3045_2-f2",
            ]
        ),
        ("free-12", "table-bb"),
        ("j3013_1-f2", "table-bb"),
    ],
    "chuffed-free": [
        ("free-12", "table"),
        ("free-13", "table"),
        ("free-14", "table"),
        ("free-14", "altvars"),
        ("free-16", "altvars"),
        ("free-16", "table-bb"),
    ],
    "huub-free": [("free-16", "table"), ("free-16", "table-bb"), ("rand-n24-s2", "table")],
    "cpsat-free": [("free-16", "table"), ("free-16", "table-bb")],
}

# (instance, model) cells per configuration.
Cells = dict[str, list[tuple[str, str]]]


@dataclass(frozen=True)
class RunSet:
    cells: Cells
    timeout_s: int


def family(instance: str) -> str:
    """The family of an instance name: PSPLIB-derived names start with j30."""
    return "sched" if instance.startswith("j30") else "pack"


def run_sets() -> dict[str, RunSet]:
    every = [i for f in FAMILIES for i in MAIN_INSTANCES[f]]
    main_cells = {s: [(i, m) for i in every for m in ms] for s, ms in CELLS.items()}
    return {"main": RunSet(main_cells, 60), "long": RunSet(LONG, 300)}


def data_file(name: str, root: Path = HERE) -> Path:
    """The .dzn file of an instance name."""
    sub = "instances/sched" if family(name) == "sched" else "instances"
    return root / sub / f"{name}.dzn"


def model_file(instance: str, key: str) -> Path:
    return MODELS_DIR / MODELS[family(instance)][key]


def write_instance_list(rows: list[tuple[str, str]], path: Path, data=data_file) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for name, key in rows:
            w.writerow([name, str(model_file(name, key)), str(data(name))])


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    name = Path(model_field).name
    for files in MODELS.values():
        for key, file in files.items():
            if Path(file).name == name:
                return key
    raise KeyError(f"no model {name}")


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


def restrict(sets: dict[str, RunSet], only: list[str] | None, fam: str | None) -> dict[str, RunSet]:
    """The cells of `sets` of the configurations in `only` and the family `fam`.

    None keeps every configuration or family. Run sets left empty are dropped.
    """
    out = {}
    for name, spec in sets.items():
        cells = {
            s: [(i, m) for i, m in rows if fam is None or family(i) == fam]
            for s, rows in spec.cells.items()
            if only is None or s in only
        }
        cells = {s: rows for s, rows in cells.items() if rows}
        if cells:
            out[name] = RunSet(cells, spec.timeout_s)
    return out


def configuration(name: str, fam: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB),
        free_search=s.free,
        other_flags=dict(s.flags),
        extra_model_files=[MODELS_DIR / SEARCHES[s.search][fam]],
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
) -> None:
    """One mzn-bench run per family and configuration, in out_dir/<family>/<configuration>/."""
    # The library reports its call counts on stderr when it unloads.
    os.environ["ENERGY_BB_STATS"] = "1"
    for setting, cells in spec.cells.items():
        for fam in FAMILIES:
            rows = [(i, m) for i, m in cells if family(i) == fam]
            if not rows:
                continue
            run_dir = out_dir / fam / setting
            instances = run_dir / "instances.csv"
            write_instance_list(rows, instances, data)
            print(f"==> {run_set}/{fam}/{setting}: {len(rows)} runs, {spec.timeout_s} s")
            bench.run(
                instances=instances,
                base=HERE,
                configurations=[configuration(setting, fam, run_dir)],
                out_dir=run_dir,
                timeout=timedelta(seconds=spec.timeout_s),
                job_name=f"energy-{run_set}-{fam}-{setting}",
                mem_cap_mb=MEM_CAP_MB,
                slurm=slurm,
                jobs=jobs,
                dry_run=dry_run,
                extra={"run_set": run_set, "family": fam, "timeout_s": spec.timeout_s},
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
    p.add_argument(
        "--only",
        nargs="+",
        choices=list(SETTINGS),
        metavar="CONFIGURATION",
        help="run only these configurations",
    )
    p.add_argument("--family", choices=FAMILIES, help="run only this family")
    args = p.parse_args()

    if args.run_set == "gaps":
        from energy import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo = gaps(sets, done)
    else:
        todo = {name: sets[name] for name in (sets if args.run_set == "all" else [args.run_set])}
    todo = restrict(todo, args.only, args.family)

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
