# Shared harness

`common/` is the part of every experiment that is not about the experiment:
which solver binaries run, how a run set is scheduled, what is measured
besides mzn-bench's own records, and how the raw files become one table. Each
experiment's `bench.py` builds its configurations and hands them to `common/`.
The experiment's analysis step reads the table that the collector writes.

mzn-bench (pinned at `7b34485`) writes a solution trace and a statistics file
per run, and nothing else. The experiments need four more things from a run:

- the solver's stderr, where the blackbox call counters are;
- the peak memory of the solver process;
- whether a run finished within its limit, since MiniZinc does not stop
  compiling when the limit is reached;
- a check of every solution.

## Modules

`solvers.py` loads the pinned solvers by path from their config files in
`software/install`, because MiniZinc and minizinc-python search other places
too and take the first config with a matching id (`windfarm/FINDINGS.md` #25).
`wrapped_solver` writes a copy of a pinned config into the run set's directory.
The copy's executable is a shell script that runs `wrapper.py` with the real
binary. The script also fixes the side-file directory and the memory cap, so a
SLURM task depends on nothing in its environment. `EFFORT_STATISTIC` names
each solver's effort measure: nodes for Gecode and Chuffed, failures for Huub
and CP-SAT.

`wrapper.py` runs the solver as its child process and writes one side file per
run, `<run set>/side/<task>_<pid>.json`. The file holds:

- the peak resident set, from `wait4`, so it is exact and counts only the
  solver;
- wall time, user and system time, and the exit status;
- the last 64 KB of stderr.

The solver's stdout and stderr still reach MiniZinc unchanged. With a memory
cap, the wrapper polls the solver's resident set (`/proc` on Linux,
`proc_pid_rusage` on macOS) and kills the solver if it exceeds the cap; the
collector then reports that run as a memout. `RLIMIT_AS` cannot do this job
because the solvers reserve far more address space than they ever touch. The
wrapper uses only the standard library, since the shell script runs it by path.

MiniZinc stops a solver by signalling its process group, and SLURM signals
every process in a job step, so the solver receives each signal directly. The
wrapper catches these signals and ignores them because it only needs to outlive
the solver. If it forwarded them, the solver would get each signal twice.

`bench.py` provides `stage_instances` (absolute paths, checked to exist), the
`--slurm` guard, and `run`. `run` writes `run.json` (the record the collector
needs) and refuses to mix two run sets in one directory. It then executes the
set on SLURM, or locally with `jobs` runs at a time. A local run starts
mzn-bench's own task script once per task, with the `SLURM_ARRAY_TASK_ID` that
SLURM would give it, so local and SLURM run sets have the same layout. A dry
run stages and records everything, checks that each configuration survives the
JSON round trip that a SLURM task makes, and prints the `sbatch` command.

`collect.py` joins `run.json`, the staged instance list, mzn-bench's files
and the side files into one row per run. mzn-bench numbers tasks so that
`task - 1 = (row - 1) * C + c`, where row is the instance's line in the staged list (from 1), C is the
number of configurations and c is a configuration's index in `run.json`. The collector uses that formula to
find each run's side file and checks the configuration name the wrapper
recorded. The output columns are described at the top of the module. The ones
the analyses use most:

- `solved_within_limit`: the run proved its answer, and mzn-bench's wall time
  (compilation included) is within the limit;
- `outcome`: `solved`, `limit`, `memout`, `error`, `invalid` or `missing`;
- `effort`, `peak_rss_mb`, and any columns the experiment's stderr parser adds;
- `valid`: the result of running the experiment's validator on every solution;
- `optimum_conflict`: two configurations claim different optima for the same
  instance, so at least one of them is wrong.

`rerun_instances` selects the instances for a second pass at a longer limit:
those where one side of a (plain, blackbox) pair reached the limit and
neither side failed.

## Checks

```sh
make common-check                                       # the next two commands
uv run pytest -q common/tests
uv run python common/selftest/selftest.py               # about 15 s
uv run python common/selftest/selftest.py --slurm --dry-run
```

The unit tests run the wrapper on a toy allocator; its measured peak must lie
between the allocated size and 40 MB above it. On macOS, the overhead measures
13 MB. The tests also cover a memout, the stderr tail, and a signal to the
process group; they run the collector on hand-made run sets as well.

The self-test runs Golomb rulers with 5, 8 and 11 marks on the four pinned
solvers (plus Gecode under a 1 MB cap) with a 3 s limit, all through mzn-bench
and the wrapper. It checks that every run has its files and a recorded peak,
that every solution is a valid ruler, that 5 and 8 marks reach the known
optima, and that the capped run on 11 marks is a memout.
