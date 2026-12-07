#!/usr/bin/env python3
"""Run the p-dispersion experiment, locally or on SLURM.

    uv run python dispersion/bench.py all --name prelim --jobs 4
    uv run python dispersion/bench.py all --name full --slurm
    uv run python dispersion/bench.py gaps --name prelim --jobs 4
    uv run python dispersion/bench.py all --name try --dry-run
    uv run python dispersion/bench.py final --name final --slurm
    uv run python dispersion/bench.py final-highs --name final-highs --slurm
    uv run python dispersion/bench.py highs --name try --dry-run

Two run sets on the 50 published instances that instances/published.py
prepares (run `published.py prepare` first), each 180 s a run, compilation
included:

    pub    every configuration but HiGHS x its formulations in FORMULATIONS
    highs  the HiGHS configurations x their formulations in HIGHS_FORMULATIONS

A model key names a formulation of the link between min_distance and the
selected sites (MODELS); a configuration is a solver with fixed or free
search (SETTINGS). Each configuration runs the formulations it can run:
Gecode all four, the other solvers the tuple set and the pairwise
blackbox. A cell's solution search is the model's own (models/pdispersion.mzn)
unless the configuration uses free search.

HiGHS ignores search annotations, so it has one configuration, `highs`,
which runs the tuple set and both blackbox formulations; the native model
is Gecode's own constraint. `highs-noreason` is its ablation of the
blackbox explanations (MZN_MIP_BLACKBOX_REASONS, see
highs-blackbox/README.md). Both blackboxes are bounds blackboxes, which
HiGHS explains by default, so there is no ablation that adds explanations.
For HiGHS, MiniZinc linearises each pair's table with one binary per
tuple, and on the smallest published instance the compiler passes 6 GB
within two minutes, before the solver starts. The wrapper does not see
that memory: on SLURM the job's memory request ends such a run, locally
only the time limit does. HiGHS is not in `final`; `final-highs` runs it.

The headline measure is the solver's peak memory, which common/wrapper.py
records exactly; a solver above MEM_CAP_MB is killed and the run counts as a
memout. MiniZinc's own memory while compiling is not measured here (see the
README).

`gaps` runs only the cells the showcase study did not (study.py imports its
runs first): Chuffed with the model's search, and all of `highs`.

`final` is the final grid: the same `pub` run set at FINAL_TIMEOUT_S, with
each configuration's locked plain and blackbox formulations (FINAL_MODELS)
and, in Gecode, the native propagator as a reference (FINAL_REFERENCE).

`final-highs` is the optional HiGHS part of the final grid, a job set of its
own under its own run name: the run set `highs`, so that
highs-blackbox/extract.py finds it, with the locked HiGHS formulations of
HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at FINAL_TIMEOUT_S.

Raw results go to dispersion/results/<name>/<run set>/<configuration>/.
analysis.py reads them, with the imported runs. With --slurm, set
BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
INSTANCES_DIR = HERE / "instances"
RESULTS = HERE / "results"

sys.path.insert(0, str(INSTANCES_DIR))
import published

# The study's cap, which it applied to the whole process tree (MiniZinc and
# the solver); here it applies to the solver.
MEM_CAP_MB = 10_000
TIMEOUT_S = 180

# Model key: (file, uses the blackbox, description).
MODELS = {
    "tuple": ("pdisp-tuple.mzn", False, "a distance variable per pair, one shared table"),
    "native": ("pdisp-gecode.mzn", False, "gecode_minimum_distance (Gecode only)"),
    "bb": ("pdisp-bb.mzn", True, "one blackbox over all positions"),
    "bbpair": ("pdisp-bbpair.mzn", True, "one blackbox per pair of positions"),
}


@dataclass(frozen=True)
class Setting:
    """A solver with fixed or free search."""

    solver: str
    free: bool = False
    env: dict = field(default_factory=dict)


SETTINGS = {
    "gecode": Setting(solvers.GECODE),
    "chuffed": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat": Setting(solvers.CPSAT),
    "highs": Setting(solvers.HIGHS),
    "highs-noreason": Setting(solvers.HIGHS, env={"MZN_MIP_BLACKBOX_REASONS": "none"}),
}

# The formulations each configuration runs.
FORMULATIONS = {
    "gecode": ["tuple", "native", "bb", "bbpair"],
    **{s: ["tuple", "bbpair"] for s in ("chuffed", "chuffed-free", "huub-free", "cpsat")},
}

# HiGHS runs every formulation a MIP solver can, the tuple set and both
# blackboxes. It explains both blackboxes by default; the ablation runs them
# without the explanations.
HIGHS_FORMULATIONS = {
    "highs": ["tuple", "bb", "bbpair"],
    "highs-noreason": ["bb", "bbpair"],
}

RUN_SET = "pub"
HIGHS_RUN_SET = "highs"

# The final grid: 300 s per run, compilation included.
FINAL_TIMEOUT_S = 300

# The final grid's locked variants, (plain, blackbox) per configuration, chosen
# from the preliminary `pub` runs by fewest memouts, then lowest median solver
# peak. `tuple` is the only plain MiniZinc formulation in every configuration.
# Gecode's `native` is not a plain baseline but the reference the reports
# compare against, so Gecode also runs it (FINAL_REFERENCE).
FINAL_MODELS = {
    # bbpair: no memouts against bb's 13 (MiniZinc compiled bb at a median
    # 1.9 GB against 0.5 GB), though bb's median solver peak was lower.
    "gecode": ("tuple", "bbpair"),
    # The learning solvers run only tuple and bbpair; tuple ran out of memory
    # on 31 (chuffed), 30 (chuffed-free), 35 (huub-free) and 33 (cpsat) of the
    # 50 instances, bbpair on none.
    "chuffed": ("tuple", "bbpair"),
    "chuffed-free": ("tuple", "bbpair"),
    "huub-free": ("tuple", "bbpair"),
    "cpsat": ("tuple", "bbpair"),
}
# Reference formulations the final grid runs besides the locked pair.
FINAL_REFERENCE = {"gecode": ("native",)}


def cells(formulations: dict[str, list[str]] = FORMULATIONS) -> bench.Cells:
    """(instance, model key) cells per configuration."""
    return {s: [(i, m) for i in published.stems() for m in ms] for s, ms in formulations.items()}


def run_sets() -> dict[str, bench.RunSet]:
    """The run sets, `pub` and `highs`."""
    return {
        RUN_SET: bench.RunSet(cells(), TIMEOUT_S),
        HIGHS_RUN_SET: bench.RunSet(cells(HIGHS_FORMULATIONS), TIMEOUT_S),
    }


def final_formulations(setting: str) -> list[str]:
    """The locked plain and blackbox formulations of a configuration, then its references."""
    return [*FINAL_MODELS[setting], *FINAL_REFERENCE.get(setting, ())]


def final_run_sets() -> dict[str, bench.RunSet]:
    """The final grid: `pub` with the locked formulations, at FINAL_TIMEOUT_S."""
    cells = {
        s: [(i, m) for i in published.stems() for m in final_formulations(s)] for s in FINAL_MODELS
    }
    return {RUN_SET: bench.RunSet(cells, FINAL_TIMEOUT_S)}


# The HiGHS final grid's locked formulations, as (setting, model key), both
# with the blackbox explanations on. Plain: tuple, the only plain
# formulation HiGHS can run (native is Gecode's own constraint). In the
# preliminary highs run set (180 s, partial), no tuple run got past
# compilation. Blackbox: bb, not the bbpair the CP final grid locks. On
# bins-n500-p50-i0 and i1 (k0), bb finds a selection and bbpair, whose
# compilation alone takes 43 to 52 s, finds none; in the cross-check both
# prove every small instance, bb in less total time. bb's solver peak on
# those two instances is 1.2 to 1.5 GB against bbpair's 0.46 GB.
HIGHS_FINAL = [("highs", "tuple"), ("highs", "bb")]

# The smallest published instances: the four smallest grid instances
# (150 to 400 sites), which the preliminary run has not reached, and one
# instance with 500 sites from each of grid-55, gkd, mdgb and bins. In 180 s,
# bb finds a selection on bins-n500-p50-i0-k0 and none on
# mdgb-b15-n500-p50-i1-k0. For the tuple model, MiniZinc's own memory while
# compiling is not measured by the harness; locally it passed 6 GB within two
# minutes (see the module docstring), so on SLURM the job's memory request
# may end those runs first.
HIGHS_FINAL_INSTANCES = [
    "grid-20-n150-p50-i0-k0",
    "grid-20-n150-p50-i1-k0",
    "grid-20-n300-p100-i0-k0",
    "grid-40-n400-p100-i0-k0",
    "grid-55-n500-p70-i0-k0",
    "gkd-d1-n500-p50-i1-k0",
    "mdgb-b15-n500-p50-i1-k0",
    "bins-n500-p50-i0-k0",
]


def final_highs_run_sets() -> dict[str, bench.RunSet]:
    """The HiGHS final grid: its instances with the locked HiGHS formulations."""
    cells: dict[str, list[tuple[str, str]]] = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((i, key) for i in HIGHS_FINAL_INSTANCES)
    return {HIGHS_RUN_SET: bench.RunSet(cells, FINAL_TIMEOUT_S)}


def model_file(key: str) -> Path:
    return MODELS_DIR / MODELS[key][0]


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    name = Path(model_field).name
    for key, (file, _, _) in MODELS.items():
        if file == name:
            return key
    raise KeyError(f"no model {name}")


def data_files(stem: str, key: str, directory: Path | None = None) -> str:
    """The data files of a cell, joined with ':' (the blackbox models add the .bb.dzn)."""
    d = directory if directory is not None else published.directory(stem)
    files = [d / f"{stem}.dzn"]
    if MODELS[key][1]:
        files.append(d / f"{stem}.bb.dzn")
    return ":".join(str(f) for f in files)


def write_instance_list(rows: list[tuple[str, str]], path: Path, data=data_files) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for stem, key in rows:
            w.writerow([stem, str(model_file(key)), data(stem, key)])


def configuration(name: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=s.env),
        free_search=s.free,
    )


def run(
    todo: bench.Cells,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    timeout_s: int = TIMEOUT_S,
    data=data_files,
    run_set: str = RUN_SET,
) -> None:
    """One mzn-bench run per configuration, in out_dir/<configuration>/."""
    for setting, rows in todo.items():
        run_dir = out_dir / setting
        instances = run_dir / "instances.csv"
        write_instance_list(rows, instances, data)
        print(f"==> {run_set}/{setting}: {len(rows)} runs, {timeout_s} s")
        bench.run(
            instances=instances,
            base=HERE,
            configurations=[configuration(setting, run_dir)],
            out_dir=run_dir,
            timeout=timedelta(seconds=timeout_s),
            job_name=f"dispersion-{run_set}-{setting}",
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
    sets = run_sets()
    p.add_argument("run_set", choices=[*sets, "all", "gaps", "final", "final-highs"])
    bench.add_run_arguments(p)
    args = p.parse_args()

    missing = [s for s in published.stems() if not (published.directory(s) / f"{s}.json").exists()]
    if missing:
        raise SystemExit(f"{len(missing)} instances missing: run instances/published.py prepare")
    if args.run_set == "final":
        todo = final_run_sets()
    elif args.run_set == "final-highs":
        todo = final_highs_run_sets()
    elif args.run_set in sets:
        todo = {args.run_set: sets[args.run_set]}
    else:
        todo = sets
    if args.run_set == "gaps":
        from dispersion import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo = bench.gaps(todo, done)
    for name, spec in todo.items():
        run(
            spec.cells,
            RESULTS / args.name / name,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
            timeout_s=spec.timeout_s,
            run_set=name,
        )


if __name__ == "__main__":
    main()
