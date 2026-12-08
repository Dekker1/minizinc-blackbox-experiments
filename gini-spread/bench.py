#!/usr/bin/env python3
"""Run the Gini/Spread jobshop experiment, locally or on SLURM.

    uv run python bench.py MinDis                 # locally, one run after another
    uv run python bench.py MinDis --slurm         # one SLURM array task per run
    uv run python bench.py MaxEff --slurm

Four Chuffed configurations, all with free search, on the same instances:

    chuffed-dcmp     Spread/Gini as a MiniZinc decomposition         (mode -2)
    chuffed-bb       bounds propagator written in MiniZinc           (mode 666)
    chuffed-bbval    value blackbox in C++, once X is fixed          (mode 333)
    chuffed-native   Ek et al.'s native Chuffed propagator           (mode 9)

Raw results go to results/<objective>/<configuration>/, one run set and one
SLURM array job per configuration. Nothing here aggregates: that is
analysis.py, run separately once the runs are finished.

With --slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST (comma
separated). mzn-bench runs locally when given neither, so bench.py refuses
--slurm without one rather than run the whole set on the login node.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import minizinc
from mzn_bench import Configuration

from common import bench as harness

ROOT = Path(__file__).resolve().parent

SLURM_PARTITION = os.environ.get("BB_SLURM_PARTITION")
SLURM_NODELIST = os.environ.get("BB_SLURM_NODELIST")

# The pinned solvers' configs. minizinc.Solver.lookup also searches ~/.minizinc,
# the user's mzn_solver_path and the system directories, and returns whichever
# config sorts first: on a laptop with Homebrew's Gecode 6.4.0, that one.
SOLVER_CONFIGS = ROOT.resolve().parent / "software" / "install" / "share" / "minizinc" / "solvers"


def solver(solver_id: str) -> minizinc.Solver:
    """The pinned solver with this id, loaded from its config in software/install."""
    for msc in sorted(SOLVER_CONFIGS.glob("*.msc")):
        if json.loads(msc.read_text())["id"] == solver_id:
            return minizinc.Solver.load(msc)
    raise LookupError(f"no solver {solver_id} in {SOLVER_CONFIGS}: run software/install.sh")


# Configuration name -> (solver id, model mode). The names are what analysis.py
# and the paper's figure use.
CONFIGURATIONS = {
    "chuffed-dcmp": ("org.chuffed.chuffed", -2),
    "chuffed-bb": ("org.chuffed.chuffed", 666),
    "chuffed-bbval": ("org.chuffed.chuffed", 333),
    "chuffed-native": ("org.chuffed.chuffed_ek", 9),
}


def configurations(objective: str, names: list[str]) -> list[Configuration]:
    return [
        Configuration(
            name=name,
            solver=solver(CONFIGURATIONS[name][0]),
            free_search=True,
            extra_data={"mode": CONFIGURATIONS[name][1], "Case": objective},
        )
        for name in names
    ]


def stage_instances(csv_path: Path, out_dir: Path) -> Path:
    """Copy the instance list next to the results, with absolute paths.

    A SLURM task runs on a compute node from its own working directory, so every
    path it reads must be absolute and on shared storage. The staged copy is also
    the record of what a set of results was run on, and analysis.py reads it.
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    # Relative paths are relative to gini-spread/, wherever the list itself is,
    # so a subset written elsewhere can reuse lines from instances/*.csv.
    def absolute(field: str) -> str:
        return ":".join(
            str(p if p.is_absolute() else (ROOT / p).resolve())
            for p in (Path(f) for f in field.split(":") if f)
        )

    with csv_path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise SystemExit(f"{csv_path} lists no instances")
    for row in rows:
        row["model"] = absolute(row["model"])
        row["data_file"] = absolute(row["data_file"])
        for path in [row["model"], *row["data_file"].split(":")]:
            if not Path(path).exists():
                raise SystemExit(f"{csv_path}: {path} does not exist")

    staged = out_dir / "instances-submitted.csv"
    with staged.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["problem", "model", "data_file"], dialect="unix")
        w.writeheader()
        w.writerows(rows)
    return staged


def preflight() -> None:
    """Fail now rather than in every array task."""
    libs = ROOT / "models" / "blackbox_libs.mzn"
    if not libs.exists():
        raise SystemExit(f"{libs} is missing: run ../software/install.sh first")
    for line in libs.read_text().splitlines():
        if '"' in line:
            path = Path(line.split('"')[1])
            if not path.exists():
                raise SystemExit(
                    f"{libs.name} names {path}, which does not exist here.\n"
                    "It was written on another machine: run ../software/install.sh blackboxes"
                )


def one_configuration_command(args: argparse.Namespace, name: str) -> list[str]:
    """The bench.py command that runs one configuration of this run on its own."""
    cmd = [sys.executable, str(Path(__file__).resolve()), args.objective,
           "--configurations", name, "--out", str(args.out),
           "--timeout", str(args.timeout), "--memory", str(args.memory)]
    if args.instances:
        cmd += ["--instances", str(args.instances)]
    if args.slurm:
        cmd.append("--slurm")
    return cmd


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("objective", choices=["MinDis", "MaxEff"])
    p.add_argument("--slurm", action="store_true")
    p.add_argument("--instances", type=Path, default=None,
                   help="instance list (default: instances/<objective>.csv)")
    p.add_argument("--configurations", nargs="+", choices=list(CONFIGURATIONS),
                   default=list(CONFIGURATIONS))
    p.add_argument("--timeout", type=float, default=1200, help="seconds per run")
    p.add_argument("--memory", type=int, default=8192, help="MB")
    p.add_argument("--out", type=Path, default=None,
                   help="results directory (default: results/<objective>)")
    args = p.parse_args()

    if args.slurm and not (SLURM_PARTITION or SLURM_NODELIST):
        raise SystemExit("--slurm needs BB_SLURM_PARTITION and/or BB_SLURM_NODELIST")
    preflight()
    args.out = (args.out or ROOT / "results" / args.objective).resolve()
    if args.instances:
        args.instances = args.instances.resolve()

    # One run set per configuration, each in its own directory. On SLURM, a
    # run set is one array job, and all four configurations together
    # (4 x 320 tasks) are over a MaxArraySize of 1001. Each configuration gets
    # a process of its own. analysis.py collects the result files
    # recursively, so it reads the directories together.
    if len(args.configurations) > 1:
        for name in args.configurations:
            subprocess.run(one_configuration_command(args, name), check=True)
        return

    (name,) = args.configurations
    out = args.out / name
    instances = args.instances or ROOT / "instances" / f"{args.objective}.csv"
    staged = stage_instances(instances, out)
    # common/task.py runs each task, from a copy on the node's local disk
    # under SLURM (see its docstring).
    timeout = timedelta(seconds=args.timeout)
    configs = configurations(args.objective, [name])
    if not args.slurm:
        harness.run_local_parallel(staged, configs, out, timeout, jobs=1)
        return
    harness.submit(
        staged,
        configs,
        out,
        timeout,
        job_name=f"gini-spread-{args.objective}-{name}",
        memory=args.memory,
        nodelist=SLURM_NODELIST.split(",") if SLURM_NODELIST else None,
        partition=SLURM_PARTITION.split(",") if SLURM_PARTITION else None,
    )


if __name__ == "__main__":
    main()
