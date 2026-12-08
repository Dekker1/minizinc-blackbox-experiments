"""What every experiment's bench.py shares: staging, the run record, scheduling.

An experiment's bench.py builds its mzn-bench Configurations (with solvers from
`common.solvers`) and calls `run`. That stages the instance list, writes
`run.json` (the record the collector needs to map SLURM task indices back to
runs), and starts the task script (common/task.py, which runs mzn-bench's task from a copy on
the node's local disk), either as a SLURM array job or locally.

Locally, `run` starts the task script in `jobs` processes at a time, each with
the SLURM_ARRAY_TASK_ID that SLURM would give it, so a local run set and a
SLURM run set are laid out the same way. On SLURM, it submits the array job
with sbatch and returns, so a caller can submit one run set after another.
mzn-bench's own `schedule` cannot do that: it ends by replacing the Python
process with sbatch.

Most experiments describe a run set as cells: for each configuration, the
(instance, model) pairs it runs. `RunSet`, `gaps` and `add_run_arguments`
are the parts of that every bench.py shares.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration, mzn_slurm

from common import task

RUN_RECORD = "run.json"
STAGED_INSTANCES = "instances-submitted.csv"
TASK_LOGS = "task-logs"
TASK_SCRIPT = Path(task.__file__).resolve()

SLURM_PARTITION = os.environ.get("BB_SLURM_PARTITION")
SLURM_NODELIST = os.environ.get("BB_SLURM_NODELIST")

# Room above the memory cap for MiniZinc, Python and the wrapper itself, so
# that the cgroup limit SLURM enforces is never what stops a solver: a solver
# over the cap is stopped by the wrapper and recorded as a memout.
SLURM_MEMORY_HEADROOM_MB = 2048

# mzn-bench runs whichever `minizinc` is first on PATH. Without `source env.sh`
# that can be another installation, such as the MiniZinc IDE's, and every run
# would silently use it.
PINNED_MINIZINC = Path(__file__).resolve().parents[1] / "software" / "install" / "bin" / "minizinc"


def check_pinned_minizinc() -> None:
    """Refuse to run unless the `minizinc` on PATH is the pinned one."""
    found = shutil.which("minizinc")
    if found is None or Path(found).resolve() != PINNED_MINIZINC.resolve():
        raise SystemExit(
            f"minizinc on PATH is {found or 'missing'}, not {PINNED_MINIZINC}: source ./env.sh"
        )


# (instance, model key) cells per configuration.
Cells = dict[str, list[tuple[str, str]]]


@dataclass(frozen=True)
class RunSet:
    """The cells of one run set, all at one time limit."""

    cells: Cells
    timeout_s: int


def gaps(sets: dict[str, RunSet], done: set[tuple[str, str, str, int]]) -> dict[str, RunSet]:
    """The cells of `sets` not in `done`, as run sets of the same names.

    `done` holds (instance, model key, configuration, time limit) of the runs
    that need no repeat, such as those imported from the showcase study. A run
    set or configuration with nothing left is dropped.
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


def add_run_arguments(parser: argparse.ArgumentParser) -> None:
    """The options every bench.py takes: --name, --slurm, --jobs and --dry-run."""
    parser.add_argument("--name", required=True, help="results go to results/<name>/<run set>/")
    parser.add_argument("--slurm", action="store_true")
    parser.add_argument("--jobs", type=int, default=1, help="local runs at a time")
    parser.add_argument("--dry-run", action="store_true")


def stage_instances(csv_path: Path, out_dir: Path, base: Path) -> Path:
    """Copy the instance list next to the results, with absolute paths.

    A SLURM task runs on a compute node from its own working directory, so every
    path it reads must be absolute and on shared storage. Relative paths in the
    list are taken relative to `base`, the experiment's directory, wherever the
    list itself is. The staged copy is also the record of what a run set ran on.
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    def absolute(field: str) -> str:
        return ":".join(
            str(p if p.is_absolute() else (base / p).resolve())
            for p in (Path(f) for f in field.split(":") if f)
        )

    with csv_path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise SystemExit(f"{csv_path} lists no instances")
    for row in rows:
        row["model"] = absolute(row["model"])
        row["data_file"] = absolute(row.get("data_file") or "")
        for path in [*row["model"].split(":"), *row["data_file"].split(":")]:
            if path and not Path(path).exists():
                raise SystemExit(f"{csv_path}: {path} does not exist")

    staged = out_dir / STAGED_INSTANCES
    with staged.open("w", newline="") as fh:
        w = csv.DictWriter(
            fh, fieldnames=["problem", "model", "data_file"], dialect="unix", extrasaction="ignore"
        )
        w.writeheader()
        w.writerows(rows)
    return staged


def slurm_target(slurm: bool) -> tuple[list[str] | None, list[str] | None]:
    """The (nodelist, partition) to give mzn-bench.

    mzn-bench runs locally when it gets neither, so --slurm without one would
    run the whole set on the login node. That is refused here.
    """
    if not slurm:
        return None, None
    if not (SLURM_PARTITION or SLURM_NODELIST):
        raise SystemExit("--slurm needs BB_SLURM_PARTITION and/or BB_SLURM_NODELIST")
    return (
        SLURM_NODELIST.split(",") if SLURM_NODELIST else None,
        SLURM_PARTITION.split(",") if SLURM_PARTITION else None,
    )


def write_run_record(out_dir: Path, record: dict) -> None:
    """Write run.json, refusing to mix two different run sets in one directory.

    The collector maps a task index to (instance row, configuration) using the
    configuration order in this record, so a directory must hold one run set.
    """
    path = out_dir / RUN_RECORD
    if path.exists():
        old = json.loads(path.read_text())
        keys = ("configurations", "timeout_s", "mem_cap_mb", "instances")
        if any(old.get(k) != record.get(k) for k in keys):
            raise SystemExit(
                f"{path} records a different run set. Use another --out, or remove the directory."
            )
    path.write_text(json.dumps(record, indent=1) + "\n")


def run(
    *,
    instances: Path,
    base: Path,
    configurations: list[Configuration],
    out_dir: Path,
    timeout: timedelta,
    job_name: str,
    mem_cap_mb: float | None = None,
    slurm: bool = False,
    jobs: int = 1,
    dry_run: bool = False,
    extra: dict | None = None,
) -> None:
    """Stage, record and run one run set.

    `mem_cap_mb` must be the cap the configurations' wrapped solvers were
    generated with; it is recorded and sets the SLURM memory request. With
    `dry_run`, everything is staged and recorded, and the scheduler command is
    printed instead of run.
    """
    if not dry_run:
        check_pinned_minizinc()
    out_dir = out_dir.resolve()
    staged = stage_instances(instances, out_dir, base)
    with staged.open(newline="") as fh:
        n_instances = sum(1 for _ in csv.DictReader(fh))
    names = [c.name for c in configurations]
    if len(set(names)) != len(names):
        raise SystemExit(f"configuration names are not unique: {names}")

    nodelist, partition = (None, None) if dry_run else slurm_target(slurm)
    record = {
        "job_name": job_name,
        "instances": str(staged),
        "n_instances": n_instances,
        "configurations": names,
        "solvers": {c.name: c.solver.id for c in configurations},
        "timeout_s": timeout.total_seconds(),
        "mem_cap_mb": mem_cap_mb,
        "runner": "slurm" if slurm else f"local, {jobs} at a time",
        "python": sys.executable,
        **(extra or {}),
    }
    write_run_record(out_dir, record)

    memory = int((mem_cap_mb or 4096) + SLURM_MEMORY_HEADROOM_MB)
    n_tasks = n_instances * len(configurations)
    if dry_run:
        # A SLURM task rebuilds its configuration from this JSON; check that it can.
        for c in configurations:
            encoded = json.dumps(c.to_dict(), cls=mzn_slurm._JSONEnc)
            Configuration.from_dict(json.loads(encoded, cls=mzn_slurm._JSONDec))
        print(
            f"{job_name}: {n_instances} instances x {len(names)} configurations = "
            f"{n_tasks} tasks, results in {out_dir}"
        )
        if slurm:
            cmd = sbatch_command(staged, out_dir, job_name, n_tasks, memory, timeout, None, None)
            print(f"would run: {' '.join(cmd)}")
        return

    if slurm:
        submit(staged, configurations, out_dir, timeout, job_name, memory, nodelist, partition)
    else:
        run_local_parallel(staged, configurations, out_dir, timeout, max(jobs, 1))


def task_environment(configurations: list[Configuration], timeout: timedelta) -> dict[str, str]:
    """What mzn-bench's task script reads from its environment, besides the task index."""
    return {
        "MZN_SLURM_CONFIGS": json.dumps(
            [c.to_dict() for c in configurations], cls=mzn_slurm._JSONEnc
        ),
        "MZN_SLURM_TIMEOUT": str(int(timeout / timedelta(milliseconds=1))),
    }


def sbatch_command(
    staged: Path,
    out_dir: Path,
    job_name: str,
    n_tasks: int,
    memory: int,
    timeout: timedelta,
    nodelist: list[str] | None,
    partition: list[str] | None,
    cpus: int = 1,
) -> list[str]:
    """The array job that mzn-bench's `schedule` would submit, one task per run.

    The same options as mzn-bench 7b34485: one CPU per task (unless `cpus`
    says otherwise), the memory request, and a hard limit of the time limit
    plus three minutes. Each task runs common/task.py, and its output goes to
    task-logs/<task index>.log, as a local run's does.
    """
    hard_limit = math.ceil((timeout + timedelta(minutes=3)) / timedelta(minutes=1))
    cmd = [
        "sbatch",
        f"--output={out_dir / TASK_LOGS}/%a.log",
        f"--job-name={job_name}",
        f"--cpus-per-task={cpus}",
        f"--mem={memory}",
        f"--array=1-{n_tasks}",
        f"--time={hard_limit}",
    ]
    if nodelist:
        cmd.append(f"--nodelist={','.join(nodelist)}")
    if partition:
        cmd.append(f"--partition={','.join(partition)}")
    # --wrap, not the script itself: sbatch runs a copy of a script from its
    # spool directory, where task.py cannot find the repository.
    task_cmd = [sys.executable, str(TASK_SCRIPT), str(staged), str(out_dir)]
    return [*cmd, f"--wrap=exec {shlex.join(task_cmd)}"]


def submit(
    staged: Path,
    configurations: list[Configuration],
    out_dir: Path,
    timeout: timedelta,
    job_name: str,
    memory: int,
    nodelist: list[str] | None,
    partition: list[str] | None,
    cpus: int = 1,
) -> None:
    """Submit one run set as a SLURM array job, and return once sbatch has accepted it."""
    with staged.open(newline="") as fh:
        n_tasks = sum(1 for _ in csv.DictReader(fh)) * len(configurations)
    # SLURM does not make the directory of --output: without it, every task fails.
    (out_dir / TASK_LOGS).mkdir(parents=True, exist_ok=True)
    cmd = sbatch_command(
        staged, out_dir, job_name, n_tasks, memory, timeout, nodelist, partition, cpus
    )
    env = {**os.environ, **task_environment(configurations, timeout)}
    subprocess.run(cmd, env=env, check=True)


def run_local_parallel(
    staged: Path,
    configurations: list[Configuration],
    out_dir: Path,
    timeout: timedelta,
    jobs: int,
) -> None:
    """Run every task of a run set locally, `jobs` at a time.

    Each task is common/task.py in a process of its own, with the environment
    a SLURM task gets. One job at a time is the same loop.
    Tasks whose statistics file exists are skipped, so a rerun resumes.
    """
    with staged.open(newline="") as fh:
        n_tasks = sum(1 for _ in csv.DictReader(fh)) * len(configurations)
    env = {**os.environ, **task_environment(configurations, timeout)}
    script = TASK_SCRIPT
    logs = out_dir / TASK_LOGS
    logs.mkdir(parents=True, exist_ok=True)

    # A task is done when mzn-bench has written its statistics, which it does
    # last; an interrupted run set resumes with the tasks that lack them.
    names = [c.name for c in configurations]

    def done(task: int) -> bool:
        row, c = divmod(task - 1, len(names))
        return (out_dir / f"{row + 1}_{names[c]}_stats.yml").exists()

    pending = [t for t in range(1, n_tasks + 1) if not done(t)]
    if len(pending) < n_tasks:
        print(f"{n_tasks - len(pending)} of {n_tasks} tasks already done", file=sys.stderr)
    running: dict[int, tuple[subprocess.Popen, object]] = {}
    failed = []
    while pending or running:
        while pending and len(running) < jobs:
            task = pending.pop(0)
            log = (logs / f"{task}.log").open("w")
            proc = subprocess.Popen(
                [sys.executable, str(script), str(staged), str(out_dir)],
                env={**env, "SLURM_ARRAY_TASK_ID": str(task)},
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            running[task] = (proc, log)
        for task, (proc, log) in list(running.items()):
            if proc.poll() is not None:
                log.close()
                if proc.returncode != 0:
                    failed.append(task)
                del running[task]
        time.sleep(0.2)
    print(f"{n_tasks} tasks done in {out_dir}", file=sys.stderr)
    if failed:
        print(f"tasks that failed outside the solver (see {logs}): {failed}", file=sys.stderr)
