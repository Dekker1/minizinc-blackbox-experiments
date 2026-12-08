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
binary. The script also fixes the side-file directory, the memory cap and any
variables passed as `env` (such as a blackbox library's switch for its call
counters), so a SLURM task depends on nothing in its environment.
`EFFORT_STATISTIC` names each solver's effort measure: nodes for Gecode,
Chuffed and HiGHS, failures for Huub and CP-SAT.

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
needs) and refuses to mix two run sets in one directory. It then submits the
set to SLURM as one array job, or runs it locally with `jobs` runs at a time.
Either way it starts `task.py` once per task, with the `SLURM_ARRAY_TASK_ID`
that SLURM gives it, so local and SLURM run sets have the same layout. A
task's output goes to `task-logs/<task index>.log` in the run set's directory.

`task.py` calls mzn-bench's task function for the run. Under SLURM (or with
`BB_STAGE=1`) it first copies to the node's `TMPDIR` everything the timed run
reads: `software/install` without headers and static libraries, the solver
config, shim and wrapper, the task's model and data files, and the `.mzn`
files of every experiment's `models/` directory. Paths to these files in the
copied text files, the configuration, the instance list and `PATH`,
`LD_LIBRARY_PATH` and `MZN_SOLVER_PATH` are changed to the copy, and the
results come back to the run set's directory when the run ends. A task whose
copy still names `software/install` on shared storage fails with an `_err.txt`
file. mzn-bench's own staging is off: it copies only the model's own
directory, so an include from another experiment fails, and it leaves the
solver and the blackboxes on shared storage. Two things still load from shared
storage: the Python interpreter that runs the wrapper, and a blackbox that is
a program of its own (windfarm's). On macOS, a run from the copy starts
seconds later than a run from the repository (probably the system's scan of
a new binary), so do not use `BB_STAGE=1` for timings there. On SLURM, `run` returns once sbatch has accepted the job, so an
experiment's `bench.py` can submit its run sets one after another. It does not
go through mzn-bench's `schedule`, which ends by replacing the Python process
with sbatch. A dry run stages and records everything, checks that each
configuration survives the JSON round trip that a SLURM task makes, and prints
the `sbatch` command.

Most experiments describe a run set as cells: for each configuration, the
(instance, model) pairs it runs, all at one time limit. `RunSet` holds that,
and `gaps` removes the cells already covered by imported runs, such as those
from the showcase study. `add_run_arguments` adds the options every `bench.py`
takes: `--name`, `--slurm`, `--jobs` and `--dry-run`.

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

Every row also carries the run set's `limit_s` and `run_set` from `run.json`,
so an analysis takes the limit from the data rather than from code. With
`keep_solutions`, a `trace` column holds each run's solutions in order, as
(time, output variables) pairs, so an analysis that needs them does not parse
mzn-bench's files a second time. `collect_tree` collects every run set under a
directory into one table, and `merge_imported` adds imported runs for the
cells that the new runs do not cover.

`metrics.py` defines the measures the analyses use to compare variants, the
same in every experiment. A run is solved when its outcome is `solved`. PAR2
is a solved run's time, and twice the limit for any other run. The best
variant in a set solves the most runs, with ties broken by lower mean PAR2. A
ratio between two runs floors both sides first, at 0.01 s for times and at 1
for nodes or failures, so a run that ends at the root still counts. `geomean`
rejects a value that is not positive instead of dropping it, since a zero
there means a floor is missing.

`study.py` holds what the experiments' study importers share. An importer
reads the showcase study's records for one problem, then checks that each file
a record names still has its recorded digest and equals this experiment's copy
apart from comments and layout. It also checks the blackbox library the study
ran. That library must be newer than its sources, and those sources must match
a recorded digest of the source the experiment started from. The digest is
recorded rather than computed from `blackboxes/`, so rewriting a blackbox
without changing what it computes does not break the import. Mapping a record
to a configuration, a model and an instance stays in each experiment's
importer.

`blackbox/bounds.hpp` is the C++ part, shared by the blackbox libraries. In
bounds mode, `fzn_blackbox` receives an input array with each variable as a
pair `[lb, ub]`, in argument order, and writes the tightened pairs to an output
array in the same layout. `Input` and `Output` wrap the two arrays and index
them by variable, so a propagator reads `in[x].lb()` and writes
`out[x].set_ub(v)` instead of computing offsets. Each library names its own
variables on top of that: in p-dispersion, `g.objective(in).ub()` is the upper
bound of `min_distance`. The libraries include the header by relative path, so
their CMake builds need no extra setup.

## Checks

```sh
make common-check                                       # the next two commands
uv run pytest -q common/tests
uv run python common/selftest/selftest.py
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
