#!/usr/bin/env python3
"""Run the fixed-energy experiment, locally or on SLURM.

    uv run python energy/bench.py all --name prelim --jobs 4
    uv run python energy/bench.py main --name rerun --slurm
    uv run python energy/bench.py long --name try --dry-run
    uv run python energy/bench.py gaps --name prelim --jobs 4
    uv run python energy/bench.py all --name prelim --only huub-pos huub-free --family pack
    uv run python energy/bench.py final --name final --slurm
    uv run python energy/bench.py final-highs --name final-highs --slurm

The preliminary grid has three run sets, each with one time limit:

    main   17 instances x every (model, configuration) cell in CELLS   60 s
    long   the study's decisive pairs (LONG) at a longer limit        300 s
    highs  17 instances x the HiGHS cells in HIGHS_CELLS               60 s

`final` runs the final grid instead: one run set, `main`, with the 17
instances, each configuration's locked plain and blackbox models
(FINAL_MODELS) and the weak-energy ablation (FINAL_ABLATIONS), at 300 s.
`all` and `gaps` are the preliminary grid only.

`final-highs` is the optional HiGHS part of the final grid, a job set of its
own under its own run name: the run set `highs`, so that
highs-blackbox/extract.py finds it, with the locked HiGHS models of
HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at 300 s.

There are two problem families: free rectangle packing (`pack`, instances/)
and scheduling with fixed work content (`sched`, instances/sched/). A model
key names the same formulation in both (MODELS). A configuration is a solver
with one search (SEARCHES): `pos` places rectangles bottom-up or starts tasks
earliest first with the shapes last, `wdeg` is dom_w_deg with Luby restarts
(Gecode), and `shapes` fixes every shape first (Gecode). `-free` is
Chuffed's, Huub's or CP-SAT's free search with the `pos` annotation.
HiGHS ignores search annotations, so it has one configuration, `highs`,
which gets the `pos` file and runs every model; `highs-noreason` is its
ablation of the blackbox explanations (MZN_MIP_BLACKBOX_REASONS, see
highs-blackbox/README.md). Every blackbox here is a bounds blackbox, which
HiGHS explains by default, so there is no ablation that adds explanations.
HiGHS is not in `final`; `final-highs` runs it.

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
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers
from common.bench import RunSet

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
    env: dict = field(default_factory=dict)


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
    "highs": Setting(solvers.HIGHS, "pos"),
    "highs-noreason": Setting(solvers.HIGHS, "pos", env={"MZN_MIP_BLACKBOX_REASONS": "none"}),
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

# HiGHS runs every plain model, since which one a MIP solver does best on is
# its own question, and every blackbox model, the weak one included. It
# explains every blackbox here by default; the ablation runs the blackbox
# models without the explanations.
HIGHS_CELLS = {
    "highs": [*PLAIN, *BLACKBOX, *ABLATION],
    "highs-noreason": [*BLACKBOX, *ABLATION],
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


# The final grid's limit, compilation included.
FINAL_LIMIT_S = 300

# The final grid's (plain, blackbox) model keys per configuration and family,
# chosen from the preliminary runs in `main` by the analysis's best variant:
# most instances proved within 60 s, ties broken by mean PAR2 (README,
# "Results"; results/prelim/variants.csv). gecode-shapes is left out: its
# altopt baseline proves 2 packing instances against table's 4 under wdeg,
# and no Gecode plain variant proves a scheduling instance.
FINAL_MODELS = {
    # The only models run under pos: altopt gave table's tree and took longer
    # in the study. table-bb proves 7 of 11 packing instances and 4 of 6
    # scheduling instances, table 2 and 0. table-bb is Gecode's best blackbox.
    "gecode-pos": {"pack": ("table", "table-bb"), "sched": ("table", "table-bb")},
    # The only models run under wdeg. table is Gecode's best plain variant on
    # packing (4 proved); on scheduling neither proves an instance.
    "gecode-wdeg": {"pack": ("table", "table-bb"), "sched": ("table", "table-bb")},
    # Only table ran under pos, so this takes chuffed-free's choice.
    "chuffed-pos": {"pack": ("altvars", "altvars-bb"), "sched": ("altvars", "altvars-bb")},
    # Packing: altvars proves 9 against table's 7; altvars-bb and table-bb
    # prove 10, PAR2 15.9 against 17.7. Scheduling: altvars and table prove
    # 4, PAR2 43.6 against 43.8; altvars-bb and table-bb prove 5, PAR2 31.1
    # against 36.2.
    "chuffed-free": {"pack": ("altvars", "altvars-bb"), "sched": ("altvars", "altvars-bb")},
    # Table only: under free search table and altvars were about equally
    # strong in the study, and Huub has no optional cumulative for altopt.
    "huub-pos": {"pack": ("table", "table-bb"), "sched": ("table", "table-bb")},
    "huub-free": {"pack": ("table", "table-bb"), "sched": ("table", "table-bb")},
    # Table only: CP-SAT handles the table and the variable-size cumulative natively.
    "cpsat-pos": {"pack": ("table", "table-bb"), "sched": ("table", "table-bb")},
    "cpsat-free": {"pack": ("table", "table-bb"), "sched": ("table", "table-bb")},
}

# The ablation kept in the final grid, on every instance, where main ran it:
# table-bbweak against table-bb isolates the exact energies. chuffed-free
# keeps table-bb as the ablation's reference, since its locked blackbox is
# altvars-bb.
FINAL_ABLATIONS = {
    "gecode-pos": ["table-bbweak"],
    "chuffed-free": ["table-bb", "table-bbweak"],
}


def family(instance: str) -> str:
    """The family of an instance name: PSPLIB-derived names start with j30."""
    return "sched" if instance.startswith("j30") else "pack"


def run_sets() -> dict[str, RunSet]:
    every = [i for f in FAMILIES for i in MAIN_INSTANCES[f]]
    main_cells = {s: [(i, m) for i in every for m in ms] for s, ms in CELLS.items()}
    highs_cells = {s: [(i, m) for i in every for m in ms] for s, ms in HIGHS_CELLS.items()}
    return {
        "main": RunSet(main_cells, 60),
        "long": RunSet(LONG, 300),
        "highs": RunSet(highs_cells, 60),
    }


def final_run_sets() -> dict[str, RunSet]:
    """The final grid, as one run set named `main` so that analysis.py reads it."""
    cells = {}
    for setting, by_family in FINAL_MODELS.items():
        ablations = FINAL_ABLATIONS.get(setting, [])
        cells[setting] = [
            (i, m) for f in FAMILIES for i in MAIN_INSTANCES[f] for m in [*by_family[f], *ablations]
        ]
    return {"main": RunSet(cells, FINAL_LIMIT_S)}


# The HiGHS final grid's locked models, as (setting, model key), both with
# the blackbox explanations on. The preliminary highs run set (60 s) proves
# no instance with any model, so the evidence is the incumbents and the
# cross-check. Plain: table finds a packing or schedule on 14 of the 17
# instances, altvars on 9 and altopt on 2, and on each of the 14 table's is
# the best of the plain models. It is also what most configurations of the CP
# final grid lock. Blackbox: table-bb finds a better packing than table on
# free-12..14 and a packing on rand-n24-s1..3, where table finds none, and a
# schedule on 5 of the 6 scheduling instances, altvars-bb on 3. In the
# cross-check, both models prove every small instance, table-bb faster than
# table on most of them. The third entry is the explanation ablation:
# without explanations, table-bb finds a packing or schedule on 7 of the 17
# instances against 16 with them, and where both find one, explanations give
# a better one on 3 and the same on the other 4.
HIGHS_FINAL = [("highs", "table"), ("highs", "table-bb"), ("highs-noreason", "table-bb")]

# A subset of the final grid's instances. In 60 s, HiGHS gets the same
# packing from both models on free-9..11, a better one from the blackbox on
# free-12..14 and free-16, and a packing only from the blackbox on
# rand-n24-s1. On scheduling, both models find schedules on j3013_1, j3029_1
# and j3045_1, and only the plain model on j3045_2.
HIGHS_FINAL_INSTANCES = [
    *(f"free-{n}" for n in (9, 10, 11, 12, 13, 14, 16)),
    "rand-n24-s1",
    "j3013_1-f2",
    "j3029_1-f2",
    "j3045_1-f2",
    "j3045_2-f2",
]


def final_highs_run_sets() -> dict[str, RunSet]:
    """The HiGHS final grid: its instances with the locked HiGHS models, at 300 s."""
    cells: dict[str, list[tuple[str, str]]] = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((i, key) for i in HIGHS_FINAL_INSTANCES)
    return {"highs": RunSet(cells, FINAL_LIMIT_S)}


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


# With this set, the library prints its call counts on stderr when it unloads.
# The solver's shim sets it, so a SLURM task does not depend on its environment.
STATS_ENV = {"ENERGY_BB_STATS": "1"}


def configuration(name: str, fam: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(
            s.solver, name, run_dir, MEM_CAP_MB, env={**STATS_ENV, **s.env}
        ),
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
    p.add_argument("run_set", choices=[*sets, "all", "gaps", "final", "final-highs"])
    bench.add_run_arguments(p)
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
        todo = bench.gaps(sets, done)
    elif args.run_set == "final":
        todo = final_run_sets()
    elif args.run_set == "final-highs":
        todo = final_highs_run_sets()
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
