#!/usr/bin/env python3
"""Run the p-dispersion experiment, locally or on SLURM.

    uv run python dispersion/bench.py all --name prelim --jobs 4
    uv run python dispersion/bench.py all --name full --slurm
    uv run python dispersion/bench.py gaps --name prelim --jobs 4
    uv run python dispersion/bench.py all --name try --dry-run
    uv run python dispersion/bench.py final --name final --slurm

One run set, `pub`: the 50 published instances that instances/published.py
prepares (run `published.py prepare` first), 180 s each, compilation
included. A model key names a formulation of the link between min_distance
and the selected sites (MODELS); a configuration is a solver with fixed or
free search (SETTINGS). Each configuration runs the formulations it can run
(CELLS): Gecode all four, the other solvers the tuple set and the pairwise
blackbox. A cell's solution search is the model's own (models/pdispersion.mzn)
unless the configuration uses free search.

The headline measure is the solver's peak memory, which common/wrapper.py
records exactly; a solver above MEM_CAP_MB is killed and the run counts as a
memout. MiniZinc's own memory while compiling is not measured here (see the
README).

`gaps` runs only the cells the showcase study did not (study.py imports its
runs first): Chuffed with the model's search.

`final` is the final grid: the same `pub` run set at FINAL_TIMEOUT_S, with
each configuration's locked plain and blackbox formulations (FINAL_MODELS)
and, in Gecode, the native propagator as a reference (FINAL_REFERENCE).

Raw results go to dispersion/results/<name>/<run set>/<configuration>/.
analysis.py reads them, with the imported runs. With --slurm, set
BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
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


SETTINGS = {
    "gecode": Setting(solvers.GECODE),
    "chuffed": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat": Setting(solvers.CPSAT),
}

# The formulations each configuration runs.
FORMULATIONS = {
    "gecode": ["tuple", "native", "bb", "bbpair"],
    **{s: ["tuple", "bbpair"] for s in ("chuffed", "chuffed-free", "huub-free", "cpsat")},
}

RUN_SET = "pub"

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


def cells() -> bench.Cells:
    """(instance, model key) cells per configuration."""
    return {s: [(i, m) for i in published.stems() for m in ms] for s, ms in FORMULATIONS.items()}


def run_sets() -> dict[str, bench.RunSet]:
    """The one run set, `pub`."""
    return {RUN_SET: bench.RunSet(cells(), TIMEOUT_S)}


def final_formulations(setting: str) -> list[str]:
    """The locked plain and blackbox formulations of a configuration, then its references."""
    return [*FINAL_MODELS[setting], *FINAL_REFERENCE.get(setting, ())]


def final_run_sets() -> dict[str, bench.RunSet]:
    """The final grid: `pub` with the locked formulations, at FINAL_TIMEOUT_S."""
    cells = {
        s: [(i, m) for i in published.stems() for m in final_formulations(s)] for s in FINAL_MODELS
    }
    return {RUN_SET: bench.RunSet(cells, FINAL_TIMEOUT_S)}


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
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB),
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
    p.add_argument("run_set", choices=["all", "gaps", "final"])
    bench.add_run_arguments(p)
    args = p.parse_args()

    missing = [s for s in published.stems() if not (published.directory(s) / f"{s}.json").exists()]
    if missing:
        raise SystemExit(f"{len(missing)} instances missing: run instances/published.py prepare")
    todo = final_run_sets() if args.run_set == "final" else run_sets()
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
