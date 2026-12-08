#!/usr/bin/env python3
"""Run a benchmark, locally or on SLURM.

    uv run python bench.py windfarm mzn                  # MiniZinc, locally
    uv run python bench.py windfarm mzn --slurm          # MiniZinc, on SLURM
    uv run python bench.py windfarm baselines            # baselines, locally
    uv run python bench.py windfarm baselines --slurm    # baselines, on SLURM
    uv run python bench.py windfarm highs                # HiGHS, locally

`mzn`, `highs` and `baselines` are separate subcommands: each is one run set,
submitted as an array job of its own.

`highs` runs HiGHS on the same model and instances, at the same limit, as a run
of its own. HiGHS ignores search annotations, so it has one configuration,
`mzn-highs`. The objective is a value blackbox, which HiGHS does not explain to
its conflict analysis by default; `mzn-highs-allreason` is the ablation that
does (MZN_MIP_BLACKBOX_REASONS, see highs-blackbox/README.md). There is no plain
model to run: the wake model exists only as the blackbox.

`mzn` and `highs` run each task through common/task.py, as the other
experiments do: locally one after another, and on SLURM from a copy on the
node's local disk.

Raw results go to results/<benchmark>/, and HiGHS's to results/<benchmark>-highs/;
nothing here aggregates or plots. That is `analysis/`'s job, run separately once
the data exists.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import minizinc
from harness import read_instances, write_instances
from mzn_bench import Configuration

from common import bench as harness
from common import solvers

ROOT = Path(__file__).parent

# Cluster placement. Override per-site with the environment rather than editing
# this file, so a checkout stays runnable anywhere.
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


SEARCH_BAB, SEARCH_LNS = 0, 1


# How much of the incumbent LNS keeps on restart. Tuned per benchmark: the
# wind farm's selection vector needs a bigger neighbourhood than the
# schedulers (on wf-16-coarse, 70/85/95 give 392278/403576/403884 -- but 98
# collapses to 344658, too little left free to escape the incumbent).
LNS_PERCENTAGE = {"windfarm": 95}
LNS_DEFAULT = 85


def mzn_configurations(benchmark: str) -> list[Configuration]:
    """The MiniZinc side of the comparison.

    The search strategy is a data parameter rather than a separate model file,
    because mzn-bench varies `extra_data` per configuration but takes the model
    from instances.csv. One model, one solve item, `search_mode` switching the
    annotation -- which also keeps `mzn-bench check-solutions` able to re-run the
    model it recorded.

    Both strategies are kept deliberately. A value propagator only fires once
    every input is fixed, so branch-and-bound has no objective bound before a
    leaf (FINDINGS.md #4); LNS is what makes the pattern work and BAB is the
    control that shows why.

    The LNS configuration must ask for restarts explicitly. `relax_and_reconstruct`
    is Gecode's LNS annotation and does nothing without a restart sequence: with
    `--restart none` it scored *worse* than plain branch-and-bound on
    ta-l-loose (665070 vs 763125), and better with luby (770790).

    Every configuration reaches the blackbox through bb/bbshim.c rather than
    blackbox_exec, because in exec mode Gecode respawns the program per
    propagation and tops out near 70 evaluations/second (FINDINGS.md #2).
    """
    pct = LNS_PERCENTAGE.get(benchmark, LNS_DEFAULT)

    # Every parameter a model declares but does not assign must appear here, and
    # nothing else may: MiniZinc rejects both a missing one ("symbol error:
    # variable `use_bound' must be defined") and a surplus one assigned in the
    # model too ("multiple assignment to the same variable").
    # tests/test_configurations.py compiles every
    # (benchmark, configuration) pair to keep this honest; both of those errors
    # reached the cluster and wasted a full round of runs.
    common = {"search_mode": SEARCH_BAB, "lns_percentage": pct}

    return [
        Configuration(
            name="mzn-gecode-bab",
            solver=solver("org.gecode.gecode"),
            extra_data=dict(common),
        ),
        Configuration(
            name="mzn-gecode-lns",
            solver=solver("org.gecode.gecode"),
            extra_data=dict(common) | {"search_mode": SEARCH_LNS},
            other_flags={"restart": "luby", "restart-scale": "250"},
        ),
        Configuration(
            name="mzn-chuffed-bab",
            solver=solver("org.chuffed.chuffed"),
            extra_data=dict(common),
        ),
    ]


# The HiGHS configurations, by name, with the environment each gives the solver.
HIGHS_CONFIGURATIONS = {
    "mzn-highs": {},
    "mzn-highs-allreason": {"MZN_MIP_BLACKBOX_REASONS": "all"},
}


def highs_configurations(benchmark: str, run_dir: Path) -> list[Configuration]:
    """HiGHS on the model of mzn_configurations, through the measuring wrapper.

    The wrapper's shim is what sets each configuration's environment, so the
    solver configs it writes go to `run_dir`. The model's parameters are those
    of `mzn-gecode-bab`; HiGHS ignores the search annotation they select.
    """
    params = {
        "search_mode": SEARCH_BAB,
        "lns_percentage": LNS_PERCENTAGE.get(benchmark, LNS_DEFAULT),
    }
    return [
        Configuration(
            name=name,
            solver=solvers.wrapped_solver(solvers.HIGHS, name, run_dir, env=env),
            extra_data=dict(params),
        )
        for name, env in HIGHS_CONFIGURATIONS.items()
    ]


# Which baseline searchers to run per benchmark, and how many seeds each gets.
# Stochastic methods need repeats; the literature comparators are listed by the
# benchmark module itself via extra_methods().
BASELINE_METHODS = ["random", "ils", "de", "de-cons", "tpe"]
BASELINE_SEEDS = 5


def instances_csv(benchmark: str, override: Path | None = None) -> Path:
    path = override or ROOT / "models" / benchmark / "instances.csv"
    if not path.exists():
        raise SystemExit(f"{path} missing -- run `uv run python gen_data.py {benchmark}` first")
    return path


def stage_instances(csv: Path, out_dir: Path) -> Path:
    """Copy the instance list next to the results, with every path absolute.

    Two reasons. A SLURM array task runs on a compute node, so anything it reads
    must be on shared storage -- pointing `--instances` at /tmp works on the
    submission host and then fails on every task with a bare FileNotFoundError,
    because /tmp is node-local. And keeping the list that was actually submitted
    beside its results is the record of what a set of numbers came from.

    Paths are resolved against the original file's directory before being
    rewritten, so a relative instances.csv survives being moved.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for inst in read_instances(csv):
        def absolute(field: str) -> str:
            return ":".join(
                str(p if p.is_absolute() else (csv.parent / p).resolve())
                for p in (Path(f) for f in field.split(":") if f)
            )

        rows.append((inst.problem, absolute(inst.model), absolute(inst.data_file)))

    staged = out_dir / "instances-submitted.csv"
    write_instances(staged, rows)
    return staged


def check_slurm_placement(use_slurm: bool) -> None:
    """Refuse `--slurm` without a partition or a node list.

    sbatch would place the jobs on the default partition, which on a cluster
    is not the one the experiments are timed on. The baseline path would meanwhile call sbatch and succeed, so
    the two halves of one experiment would run in different places.
    """
    if use_slurm and not (SLURM_PARTITION or SLURM_NODELIST):
        raise SystemExit(
            "--slurm needs a placement: set BB_SLURM_PARTITION and/or "
            "BB_SLURM_NODELIST.\nWithout one, sbatch would place the tasks on "
            "the default partition."
        )


def preflight(benchmark: str, instances: Path) -> None:
    """Fail now, not once a thousand array tasks have started.

    The .dzn files carry *absolute* paths to the shim library and the blackbox
    program, because the annotation's arguments are handed to the solver verbatim
    and its working directory is not ours to predict. Those paths are baked in
    wherever `gen_data.py` last ran, so a checkout copied to a cluster -- or
    simply moved -- has .dzn files pointing at a machine that is not this one.
    The solver's failure mode for that is a dlopen error per propagation.
    """
    rows = read_instances(instances)
    if not rows:
        raise SystemExit(f"{instances} lists no instances")

    for path in rows[0].data_files:
        path = path if path.is_absolute() else instances.parent / path
        if path.suffix != ".dzn" or not path.exists():
            continue
        for line in path.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() not in ("bb_lib", "bb_args"):
                continue
            for token in value.split('"'):
                if token.startswith("/") and not Path(token).exists():
                    raise SystemExit(
                        f"{path.name} refers to {token}, which does not exist here.\n"
                        f"The .dzn files were generated on another machine; re-run\n"
                        f"  uv run python gen_data.py {benchmark}"
                    )


def run_mzn(args: argparse.Namespace) -> None:
    check_slurm_placement(args.slurm)
    preflight(args.benchmark, instances_csv(args.benchmark, args.instances))
    highs = args.part == "highs"
    name = f"{args.benchmark}-highs" if highs else args.benchmark
    out = ROOT / "results" / name
    configurations = (
        highs_configurations(args.benchmark, out) if highs else mzn_configurations(args.benchmark)
    )
    staged = stage_instances(instances_csv(args.benchmark, args.instances), out)
    # The blackbox runs in a subprocess of the solver, so its evaluation counts
    # cannot reach mzn-bench. It drops them here instead, labelled by task id,
    # and analysis/collect_bb.py folds them back in. Inherited through
    # minizinc -> fzn-gecode -> the blackbox, in both local and SLURM modes.
    os.environ["BB_STATS_DIR"] = str((out / "bbstats").resolve())
    # common/task.py runs each task, from a copy on the node's local disk
    # under SLURM (see its docstring). The blackbox program, bb/windfarm.py,
    # still runs from shared storage.
    timeout = timedelta(seconds=args.timeout)
    out = out.resolve()
    if not args.slurm:
        harness.run_local_parallel(staged, configurations, out, timeout, jobs=1)
        return
    harness.submit(
        staged,
        configurations,
        out,
        timeout,
        job_name=f"bb-{name}",
        memory=args.memory,
        nodelist=SLURM_NODELIST.split(",") if SLURM_NODELIST else None,
        partition=SLURM_PARTITION.split(",") if SLURM_PARTITION else None,
        cpus=args.cpus,
    )


def baseline_jobs(csv: Path, extra: list[str], seeds: int) -> list[tuple[int, str, int]]:
    rows = [i.row for i in read_instances(csv)]
    methods = BASELINE_METHODS + extra
    return [(r, m, s) for r in rows for m in methods for s in range(seeds)]


def run_baselines(args: argparse.Namespace) -> None:
    import importlib

    check_slurm_placement(args.slurm)
    preflight(args.benchmark, instances_csv(args.benchmark, args.instances))
    module = importlib.import_module(f"bb.{args.benchmark}")
    extra = sorted(getattr(module, "extra_methods", dict)())
    out = ROOT / "results" / args.benchmark
    staged = stage_instances(instances_csv(args.benchmark, args.instances), out)
    jobs = baseline_jobs(staged, extra, args.seeds)

    def cmd(row: int, method: str, seed: int) -> list[str]:
        return [
            sys.executable, "-m", "baselines.runner",
            "--benchmark", args.benchmark,
            "--method", method,
            "--instances", str(staged),
            "--row", str(row),
            "--timeout", str(args.timeout),
            "--seed", str(seed),
            "--out", str(out),
        ]

    if not args.slurm:
        for row, method, seed in jobs:
            print(f"[{row}/{method}/seed{seed}]", flush=True)
            subprocess.run(cmd(row, method, seed), cwd=ROOT, check=False)
        return

    # One array task per (instance, method, seed). The task looks its own
    # parameters up by line number, mirroring how mzn-bench indexes instances.
    jobs_file = out / "baseline_jobs.txt"
    jobs_file.write_text("".join(f"{r} {m} {s}\n" for r, m, s in jobs))
    script = out / "baseline_array.sh"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "set -eu\n"
        f'read -r ROW METHOD SEED < <(sed -n "${{SLURM_ARRAY_TASK_ID}}p" {jobs_file})\n'
        f"cd {ROOT}\n"
        f"exec {sys.executable} -m baselines.runner --benchmark {args.benchmark} \\\n"
        f'  --method "$METHOD" --instances {staged} \\\n'
        f'  --row "$ROW" --timeout {args.timeout} --seed "$SEED" --out {out}\n'
    )
    script.chmod(0o755)

    sbatch = [
        "sbatch",
        f"--job-name=bb-{args.benchmark}-baselines",
        f"--array=1-{len(jobs)}",
        f"--cpus-per-task={args.cpus}",
        f"--mem={args.memory}",
        f"--time={int(args.timeout // 60) + 2}",
        "--output=/dev/null",
    ]
    if SLURM_PARTITION:
        sbatch.append(f"--partition={SLURM_PARTITION}")
    if SLURM_NODELIST:
        sbatch.append(f"--nodelist={SLURM_NODELIST}")
    sbatch.append(str(script))
    print(" ".join(sbatch))
    subprocess.run(sbatch, check=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("benchmark", choices=["windfarm"])
    p.add_argument("part", choices=["mzn", "highs", "baselines"])
    p.add_argument("--slurm", action="store_true")
    p.add_argument("--instances", type=Path, default=None,
                   help="override instances.csv, e.g. to run a subset")
    p.add_argument("--timeout", type=float, default=900, help="seconds per run")
    p.add_argument("--memory", type=int, default=8192, help="MB")
    p.add_argument("--cpus", type=int, default=1)
    p.add_argument("--seeds", type=int, default=BASELINE_SEEDS,
                   help="repeats per baseline method; stochastic search needs several")
    args = p.parse_args()

    (run_baselines if args.part == "baselines" else run_mzn)(args)


if __name__ == "__main__":
    main()
