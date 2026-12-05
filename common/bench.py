"""What every experiment's bench.py shares: staging, the run record, scheduling.

An experiment's bench.py builds its mzn-bench Configurations (with solvers from
`common.solvers`) and calls `run`. That stages the instance list, writes
`run.json` (the record the collector needs to map SLURM task indices back to
runs), and hands over to mzn-bench, either on SLURM or locally.

mzn-bench runs locally one task after another. `run` with `jobs > 1` instead
starts mzn-bench's own task script in that many processes at a time, each with
the SLURM_ARRAY_TASK_ID that SLURM would give it, so a local run set and a
SLURM run set are laid out the same way.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration, mzn_slurm, schedule

RUN_RECORD = "run.json"
STAGED_INSTANCES = "instances-submitted.csv"

SLURM_PARTITION = os.environ.get("BB_SLURM_PARTITION")
SLURM_NODELIST = os.environ.get("BB_SLURM_NODELIST")

# Room above the memory cap for MiniZinc, Python and the wrapper itself, so
# that the cgroup limit SLURM enforces is never what stops a solver: a solver
# over the cap is stopped by the wrapper and recorded as a memout.
SLURM_MEMORY_HEADROOM_MB = 2048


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
            print(
                f"would run: sbatch --job-name={job_name} --mem={memory} "
                f"--array=1-{n_tasks} {Path(mzn_slurm.__file__).resolve()} {staged} {out_dir}"
            )
        return

    if slurm or jobs <= 1:
        schedule(
            instances=staged,
            timeout=timeout,
            configurations=configurations,
            output_dir=out_dir,
            job_name=job_name,
            memory=memory,
            nodelist=nodelist,
            partition=partition,
        )
        return
    run_local_parallel(staged, configurations, out_dir, timeout, jobs)


def run_local_parallel(
    staged: Path,
    configurations: list[Configuration],
    out_dir: Path,
    timeout: timedelta,
    jobs: int,
) -> None:
    """Run every task of a run set locally, `jobs` at a time.

    Each task is mzn-bench's own task script in a process of its own, with
    the environment mzn-bench's schedule() would give it.
    """
    with staged.open(newline="") as fh:
        n_tasks = sum(1 for _ in csv.DictReader(fh)) * len(configurations)
    env = os.environ.copy()
    env["MZN_SLURM_CONFIGS"] = json.dumps(
        [c.to_dict() for c in configurations], cls=mzn_slurm._JSONEnc
    )
    env["MZN_SLURM_TIMEOUT"] = str(int(timeout / timedelta(milliseconds=1)))
    script = Path(mzn_slurm.__file__).resolve()
    logs = out_dir / "task-logs"
    logs.mkdir(exist_ok=True)

    pending = list(range(1, n_tasks + 1))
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
