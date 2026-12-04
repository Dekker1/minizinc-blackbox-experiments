> **Note (December 2026).** These findings were measured on the MiniZinc 2.10.x
> binary bundles, in the paper repository's `experiments/` folder, which also
> held the FJSSP-W and table allocation benchmarks. This repository builds
> MiniZinc 2.11.0, Gecode 6.6.1 and Chuffed 0.14.0 from source (see the
> top-level README), so #17 (which bundle to download) no longer applies.
>
> Gecode 6.6.1 fixes #2. On macOS, a trivial Python value blackbox over
> `blackbox_exec` now answers 162 219 calls in 10 seconds from a single process;
> Gecode 6.6.0 answered 168 calls from 168 processes on the same model. It is
> not the model #2 measured, so these rates do not compare with #2's. The
> Linux error quoted in #18 no longer exists in Gecode's source, which now runs
> exec blackboxes through a POSIX process backend, but exec mode has not been
> measured again on Linux. The experiments still go through `bb/bbshim.c` and
> `blackbox_dll`, which never depended on Gecode's exec mode. Finding #25 is
> new; the rest have not been measured again on 2.11.0, though the interface
> checks in `smoketest/run.sh` all pass.

# Interface findings

Measured against MiniZinc 2.10.0 (build 2699451462) with the bundled `fzn-gecode`
and `fzn-chuffed`, macOS arm64. Re-verified on the command-line bundle's 2.10.1
edge build (see #17): all twelve interface checks pass on both solvers there, and
#2 still holds. Reproduce with `smoketest/run.sh`.

## What works

All four propagator shapes work on both Gecode and Chuffed: relational value,
functional value, bounds, and bounds with a `_reason` template. Both transports
(`blackbox_exec`, `blackbox_dll`) work on both solvers.

## 1. A functionally-defined objective silently reports the par stub's value

This one corrupts results without any error message, and the wind farm model in
`cp26/blackbox.tex` App. C is written the broken way.

```minizinc
function list of int: score(list of int: xs) = [0];        % par overload
function list of var int: score(list of var int: xs)
  ::minizinc_value_propagator ::blackbox_exec("python3", ["bb.py"]);

var int: obj ::output = score(x)[1];    % WRONG -- always reports 0
```

A functional value propagator needs a par overload so the compiler can size its
output. But `obj` here is a *defined* variable, so it is not emitted as a
FlatZinc output variable; MiniZinc reconstructs it in the `.ozn` by calling the
par overload. The generated `.ozn` reads, literally:

```
function array [1..infinity] of int : score(array [1..infinity] of int: xs) = [0];
array [1..1] of int: r = array1d(1..1,score(x));
int: obj = r[1];
```

So the reported objective is whatever the stub returns. Search still uses the
real blackbox value — only the reported one is wrong, which is the worst case.

The fix is to declare the output as a real decision variable and bind it with a
constraint, so the solver reports it:

```minizinc
array[1..1] of var LB..UB: r;
constraint r = array1d(1..1, score(x));
var LB..UB: obj = r[1];                 % correct: -30 at x = [0,0,0,0]
```

## 2. Gecode spawns a fresh process per propagation in exec mode

The handbook says "the solver starts the program **once** ... and then
communicates over the program's standard input and output streams". Chuffed does
this. Gecode does not: each propagation gets a new process (verified by distinct
`getpid()` values and a per-process call counter that never leaves 1).

Throughput on a trivial Python blackbox, 10s budget:

| solver  | transport      | calls/s | ms/call |
|---------|----------------|--------:|--------:|
| Gecode  | `blackbox_exec`|      69 |   14.41 |
| Gecode  | `blackbox_dll` |  37 044 |    0.03 |
| Chuffed | `blackbox_exec`|  61 006 |    0.02 |
| Chuffed | `blackbox_dll` |  60 759 |    0.02 |

The 14.4 ms is interpreter startup (bare `python3 -c pass` is ~10 ms here). It is
paid per call regardless of how cheap the blackbox is, so Gecode exec-mode caps
any experiment at ~70 evaluations/second.

This looks like a Gecode-side bug rather than a documented limitation — worth
reporting upstream.

**Workaround:** `bb/bbshim.c`, a `blackbox_dll` library that forks the program
once and speaks the documented exec-mode wire protocol down a pipe. The same
Python blackbox then runs unchanged under either transport, and Gecode recovers
full speed (69 → 37 044 calls/s, 537x).

```minizinc
::blackbox_dll("bbshim", ["python3", "bb/fjsspw.py", "instance.json"])
```

`fzn_clone` forks an independent worker per solver thread, so `-p` is safe.

## 3. Chuffed has no float `on_restart` support

`chuffed/experimental/on_restart/` ships only the bool and int redefinitions;
Gecode ships float ones too. So the simulated-annealing idiom from the CP26
paper, which keeps a `var float` temperature and calls `last_val(temp)`, aborts
on Chuffed with:

```
Error: evaluation error: Abort: experimental on_restart feature `last val float'
not supported by target solver
```

Chuffed needs an integer-temperature variant of the SA predicate. Worth writing
both so the two solvers stay comparable.

## 3b. A too-small objective domain reports UNSATISFIABLE, not a bound error

The objective variable is constrained to equal what the blackbox returns, so its
declared domain silently becomes a hard constraint on the blackbox's output. Get
it wrong and every leaf fails:

```
=====UNSATISFIABLE=====      % after 127930 blackbox evaluations
```

Nothing in that output points at the domain. It cost a while to find, on an
instance that was in fact feasible and whose optimum was a third above the
declared bound. `gen_data.py` now derives the bound from the simulator's own
factors and asserts an actual evaluation falls inside it.

## 4. Value propagators give no objective bound before a leaf

Expected, but it shapes every experiment: a value propagator only fires once all
its inputs are fixed, so branch-and-bound has no objective bound to prune with
and degenerates into enumeration. The restart-driven LNS search is not a tuning
choice here, it is what makes the pattern work at all. Both configurations are
kept so the paper can show the gap.

## 5. `relax_and_reconstruct` does nothing without a restart sequence

It is Gecode's LNS annotation, and LNS is implemented on top of restarts, so with
the default `--restart none` the annotation is inert. Measured on `ta-l-loose`,
30-second runs:

| configuration              | objective |
|----------------------------|----------:|
| BAB (no LNS)               |   763 125 |
| LNS, `--restart none`      |   665 070 |
| LNS, `--restart luby`      |   770 790 |
| LNS, `--restart geometric` |   770 790 |

Left alone it looks like LNS *hurts*. The LNS configuration in `bench.py` passes
`--restart luby --restart-scale 250`.

## 6. Model and baselines must agree on the objective's units

Not an interface issue, but the one that would have quietly invalidated the most.
Chuffed has no float blackbox channel, so the model's objective is revenue in
cents; the Python side naturally returned dollars. Both write an `objective`
column into the same collected CSV, and nothing anywhere compares them --
`mzn-gecode-bab 763125` sat next to `baseline-ils 7707.90` in one table, looking
like a 100x win for MiniZinc.

`tests/test_tablealloc.py::test_blackbox_matches_python` pins the two paths
together by running the actual subprocess and comparing it against the object the
baselines call.

## 7. Blackbox evaluation counts have to be smuggled out

mzn-bench cannot see them: the blackbox is a subprocess of the solver, its stderr
is discarded, and its state dies with it. `bb/protocol.py` writes counters to
`results/<b>/bbstats/bbstats_<task>_<pid>.json`, keyed by `SLURM_ARRAY_TASK_ID` --
which mzn-bench sets per array task on SLURM *and* sets itself when looping
locally, so one mechanism covers both. `analysis/collect_bb.py` inverts
mzn-bench's own indexing (`task - 1 = (row - 1) * n_configs + config_index`) to
attribute them, taking row and configuration orderings from `instances.csv` and
`bench.py` rather than sorting -- sorting either misattributes silently.

Worth reporting separately from the raw call count: most calls are cache hits on
allocations the search revisits. On `ta-l-loose`, Gecode BAB made 91 999 calls
covering 191 distinct simulations.

## 8. Blackbox optimizers cannot reach the feasible region unaided

About how the baselines are set up rather than about the interface. On
`ta-l-loose` (24 integer variables, 11 linear constraints):

- `scipy.differential_evolution` with `constraints=LinearConstraint(...)` never
  evaluates the objective **once** in its whole budget: it stops with
  `The solution does not satisfy the constraints, MAXCV = 356.0`.
- Optuna TPE over the same box proposed 630 layouts and evaluated none.

Reported as-is that is a strawman, so both are given the benchmark's repair
operator, and `de-cons` is kept as the unaided control. The repair operator
itself needs care: a deterministic greedy version collapsed thousands of
proposals onto 7 distinct allocations, which measures the repair rather than the
searcher. Randomising which offending table is removed fixed it, and
`test_repair_preserves_diversity` guards it.

## 9. The FJSSP-W simulator lets a disruption make an operation *shorter*

Both disruption channels in `vendor/FJSSP-W-Competition/util/graph.py` do

```python
self.all_nodes[operations[i][0]].end = operations[i][1][1]   # the event's duration
```

They assign the operation's end time to the *duration of the disruption* instead
of adding it, and `Node.update_values` then reads the operation's duration back
as `end - start`. So a machine breakdown or a worker absence can leave an
operation finishing sooner than planned.

That breaks the lower bound the model relies on. With the noise model
guaranteeing a sampled makespan of at least 2.0x the deterministic one, sampled
makespans reached **1.9939x** with worker unavailability switched on, and stayed
above 2.0 with it off. Posted as a hard constraint, that bound would cut off the
optimum and the solver would report the remaining best as optimal.

`patches/fjsspw-unavailability-delays.patch` changes both to `+=`, against the
pinned commit so it is auditable, and `setup.sh` applies it idempotently.
`tests/test_fjsspw.py::test_lower_bound_is_sound` is what caught it and is what
would catch a regression.

## 10. A table column with large values makes Chuffed unusable

Chuffed could not find a single solution to a **21-operation** FJSSP instance in
30 seconds -- with or without the blackbox, with or without a search annotation,
free search or not -- while Gecode solved it immediately.

The cause was the expected-duration column of the `table` constraint that fixes
each operation's (machine, worker, duration). It held durations scaled by 1000,
so values ran to ~10^6, and Chuffed builds an eager domain representation for the
variables a table constrains. Flooring the expected durations to whole time units
instead -- `max_edur` from 1050000 down to 770 -- and moving the scale factor
into the comparison made Chuffed solve the same instance in 2311 nodes.

Nothing in the failure pointed at the table; it presented as the solver simply
never returning.

## 11. A sound analytic bound on the blackbox barely pays

The model can bound the simulator's answer from below without simulating: every
sampled duration is at least `(1 + offset)` times its planned value, and a
machine, a worker and a job each work serially so the makespan is at least the
load on any one of them. All four bounds hold pointwise in every replication.

They prune almost nothing. On `2c_Hurink_rdata_50`, 20-second runs:

| solver  | bound | nodes | failures | blackbox calls |
|---------|-------|------:|---------:|---------------:|
| Gecode  | on    |  1325 |      595 |            596 |
| Gecode  | off   |  1357 |      611 |            612 |
| Chuffed | on    |   878 |      609 |            610 |
| Chuffed | off   |   887 |      618 |            619 |

Same objective in every case. Measuring how tight each bound is on a real
schedule explains why -- as a percentage of the simulated makespan it must beat:

| bound                   | % of the objective |
|-------------------------|-------------------:|
| deterministic makespan  |              90.9% |
| machine load            |              53.8% |
| worker load             |              41.8% |
| job chain               |              21.1% |

Only the deterministic bound is close, and the search minimises start times
anyway, so it rarely proposes a schedule bad enough to reject. The load bounds
see worker reliability, which the deterministic bound cannot, but they are far
too loose to bind.

There is a tension worth stating plainly: a bound is tight exactly when the
simulator's answer is nearly determined by quantities CP already has -- which is
when the blackbox was not needed. The configurations where the bound pays are the
configurations where the benchmark is uninteresting.

## 12. What makes the simulator worth calling is not correlation

The first version of this benchmark was degenerate. `create_uncertainty_vector`
fixes the alpha:beta ratio at 10 for every worker, and Beta(a, 10a) has mean 1/11
whatever `a` is -- so every worker inflated durations by the same 9% on average.
Simulated and deterministic makespan correlated at **0.9966**.

Sampling the ratio per worker (mean inflation ~5% to 40%) and enabling worker
unavailability fixes it, but plain correlation is the wrong thing to measure:
across a wide spread of schedules it stays high for trivial reasons, since a
schedule twice as long deterministically is twice as long simulated.

The decision-relevant measure is the residual. Among the **10 deterministically
best** schedules, the simulated makespan spans about **20%** on both instances
checked. Minimising the deterministic makespan leaves you choosing blind among
schedules a fifth apart, which is what the simulator is for.

## 13. On FJSSP-W, a randomised list scheduler beats CP plus blackbox

At equal wall-clock (30 s, `2c_Hurink_rdata_50`, robust makespan, lower better):

| method                       | robust makespan | evaluations |
|------------------------------|----------------:|------------:|
| `baseline-greedy` / `random` |          18 820 |       ~1090 |
| `baseline-ils`               |          18 921 |        1138 |
| MiniZinc Gecode LNS          |          21 348 |       ~1070 |
| MiniZinc Gecode BAB          |          22 810 |        1072 |

Both sides get about the same number of oracle calls, because the simulator takes
99% of the wall-clock either way. The difference is the *quality* of the
schedules each proposes, and there the domain heuristic wins by ~13%.

The first version was far worse and that part *was* our fault: branching
`indomain_min` on `mach`/`work` picks the lowest-numbered legal machine, which is
an arbitrary rule, and scored 36051. Branching on expected duration instead
(`int_search(edur, first_fail, indomain_min)`) took it to 22810. Beyond that the
search annotation stopped mattering -- `dom_w_deg` and `input_order` on the
assignment variables both land on exactly 22810, and branching on `start` first
cannot even find a solution in 25 s. LNS at 85% is the best neighbourhood size
(50/70/85/95 give 22968/22812/21348/22438).

Why the gap persists: a dispatching rule assigns each operation to whichever
machine and worker will *finish* it earliest given the loads built up so far. No
static variable/value ordering expresses that -- picking the globally shortest
option instead piles work onto the fastest machine. The natural fix, seeding LNS
from the heuristic, is not available either: the three-argument
`relax_and_reconstruct(x, pct, init)` that takes an initial solution is declared
in `gecode/gecode.mzn`, not `globals.mzn`, so including it would stop the model
compiling for Chuffed. And it would not have helped here anyway -- the
*deterministic* list schedule scores 28740, worse than LNS reaches unaided. The
baselines' 18820 comes from a thousand randomised restarts, which is their entire
budget.

This is worth reporting rather than engineering around. It says the blackbox
interface is not a substitute for a good constructive heuristic on a problem that
has one, and it locates where hybrid solving does pay: benchmarks where
feasibility itself is hard, so there is no cheap way to construct a good
candidate at all. That is the `tablealloc` tight instances -- where differential
evolution and TPE find nothing feasible whatsoever -- and it is the reason the
wind farm benchmark is worth building.

## 14. On wind farm layout, CP plus blackbox beats the domain heuristic

The counterpart to #13, and the reason to keep both benchmarks. Discrete IEA37
Case Study 1, 36 turbines on 593 candidate sites with 3376 conflicting pairs,
40 seconds per method, AEP in MWh, higher better:

| method                 |     AEP | vs best baseline |
|------------------------|--------:|-----------------:|
| **mzn-gecode-lns**     | **837 136** |        **+1.2%** |
| `baseline-smart-start` | 827 203 |                  |
| `baseline-ils`         | 808 852 |            -2.2% |
| `baseline-random`      | 784 739 |            -5.1% |
| `baseline-de`          | 779 369 |            -5.8% |
| mzn-gecode-bab         | 779 302 |            -5.8% |

For scale: the IEA37 baseline layout scores 737 883 and the best published
*continuous* optimum is 882 383, which bounds any discrete layout from above.

What is different from FJSSP-W is the shape of feasibility. Here it is a
cardinality-constrained independent set -- exactly M turbines, no two closer than
two rotor diameters -- which is a hard combinatorial structure with no cheap
constructive heuristic that is also good. In FJSSP-W, feasibility has a
well-known constructive answer (list scheduling), and that answer is strong
enough that CP cannot catch it. The interface pays where feasibility is the
difficulty and does not where it is not.

LNS is doing the work, not branch-and-bound: plain BAB ties with random search at
779 302. With 449 binary variables, depth-first search with a static value order
explores one lexicographic corner, and the whole gain comes from restarting into
a different part of the space. The neighbourhood size is sharply tuned though --
on wf-16-coarse, keeping 70/85/95% of the incumbent gives 392 278 / 403 576 /
403 884, but 98% collapses to 344 658, leaving too little free to escape.

## 15. PyWake reproduces the IEA37 published AEPs exactly, with the right model

`IEA37SimpleBastankhahGaussian` emits a warning that it "is not representative of
the setup used in the literature" and points at
`py_wake.literature.iea37_case_study1.IEA37CaseStudy1`. Taking the hint matters:
the literature model reproduces the published baseline AEPs to the digit --
366941.57 / 737883.10 / 1294974.30 MWh for 16/36/64 turbines -- and is also 5-15x
faster (0.6-2.7 ms against 4-13 ms), because it skips building an xarray result.

`tests/test_windfarm.py::test_reproduces_published_iea37_aep` pins it. Worth
having: a wrong wake model, turbine or wind rose would otherwise produce
plausible-looking energy figures that no other check would question.

## 16. Blackbox paths are absolute, so instances are machine-specific

The `blackbox_dll` / `blackbox_exec` annotation's arguments are passed to the
solver verbatim, and MiniZinc resolves only the *library or executable* name --
not the arguments. The blackbox program's path and its instance file are
arguments, so they have to be absolute: the solver's working directory is not
something a model can predict, and under SLURM it is not the submission
directory.

That makes every generated `.dzn` specific to the machine that generated it.
Copy a checkout to a cluster and each propagation fails to load its library,
once per call, with nothing tying it back to the paths. `gen_data.py` must be
re-run on each machine, and `bench.py` now refuses to start when a `.dzn` names a
path that does not exist locally -- cheaper than discovering it a thousand array
tasks in.

The same class of mistake, one level up: an array task runs on a compute node, so
the instance list itself must be on shared storage. A subset written to `/tmp`
exists on the submission host and nowhere else, and every task dies with a bare

```
FileNotFoundError: [Errno 2] No such file or directory: '/tmp/one.csv'
```

`bench.py` now stages whatever it is given into
`results/<benchmark>/instances-submitted.csv`, resolving every path to absolute
first, and submits that copy -- which also leaves a record of exactly what was
run beside the results.

## 17. Use the command-line MiniZinc bundle, not the IDE bundle

MiniZinc ships two distributions, and only one of them runs on a compute node.

`github.com/MiniZinc/MiniZincIDE/releases` builds `fzn-gecode` as `gecode_gist`,
Gecode's Qt/OpenGL search-tree viewer. Solving never reaches an OpenGL call --
Gist is a separate, interactive mode -- but the dynamic loader refuses to start
the binary regardless:

```
fzn-gecode: error while loading shared libraries: libGL.so.1:
cannot open shared object file: No such file or directory
```

And libGL is only the first link: satisfying it produces `libEGL.so.1 => not
found` next. Stubbing them one at a time is the wrong shape.

`github.com/MiniZinc/libminizinc/releases/tag/edge` publishes a command-line
bundle instead, whose `scripts/package_cli.sh` states the difference outright --
*"Uses the non-Qt `gecode` build (not gecode_gist), so the package has no Qt
dependency"*. Its `fzn-gecode` needs only libc, libdl, libgcc_s, libm, libpthread
and libstdc++, and it ships Gecode 6.4.0 and Chuffed 0.14.0 **with** their
blackbox redefinitions. `software_install.sh` uses it.

Not the `minizinc-compiler-only-*` asset from the same release: it carries
`std/experimental/blackbox*` but no solver binaries and no Gecode or Chuffed
mznlib, so every model aborts with "not implemented for the selected solver".

Two things made this take longer than it should have. Chuffed was unaffected, so
six passing and six failing checks read as "Gecode lacks blackbox support" rather
than "a shared library is missing" -- and the smoketest was discarding stderr,
turning the only informative output into `=====ERROR=====`. It now prints the
solver's own message and a reproduce command. `software_install.sh` likewise now
*runs* each solver on a real model instead of only checking that mznlib files
exist, which is what catches an unloadable binary at install time.

The CLI bundle's `edge` tag is a rolling build of `develop`: its filenames embed
a CI run id and the publish job deletes the previous set, so the installer
resolves the asset through the GitHub API rather than hardcoding a URL, and
records what it actually got in `software/INSTALLED.txt`. Worth quoting that in
the paper -- the current edge build reports **2.10.1**, not the 2.10.0 the rest
of this file was measured against.

Re-verified on 2.10.1: all twelve interface checks pass on both solvers, and
finding #2 still holds -- Gecode exec mode 67 calls/s against 39 088 through the
DLL shim, so `bb/bbshim.c` is still required.

## 18. Gecode has no working persistent-process blackbox; Chuffed does

This is the same gap as #2 seen from the other side, and together they say
something cleaner than either alone.

On Linux, Gecode refuses the exec transport outright:

```
Error: BlackBoxExec: Persistent process blackboxes are not supported on this platform
```

On macOS it accepts it but never actually keeps the process: every propagation
gets a fresh one, which is the 67 calls/s in #2. So Gecode does not implement
persistent-process blackboxes anywhere -- on one platform it degrades to
respawning, on the other it declines.

Chuffed implements them properly, and on the *same* Linux machine all five
exec-mode checks pass for Chuffed while all five fail for Gecode. So this is
solver-specific, not a property of the platform, and the handbook's unqualified
description of `blackbox_exec` holds for one of the two supporting solvers.

Measured on the Linux command-line build (`software/INSTALLED.txt` records the
exact one):

| solver  | `blackbox_exec`            | `blackbox_dll` |
|---------|----------------------------|----------------|
| Gecode  | unsupported on this platform | works        |
| Chuffed | works                      | works          |

It does not affect the experiments. All three benchmarks reach their oracle
through `::blackbox_dll(bb_lib, bb_args)` and none uses `blackbox_exec` -- a
choice first made for speed, since exec mode caps Gecode near 70 evaluations per
second. Portability turns out to be the larger reason.

`bb/bbshim.c` is what makes that free: it forks the blackbox program once and
speaks the documented exec-mode wire protocol down a pipe, so the same Python
oracle runs unchanged under either transport. The fork is in our code rather than
the solver's, so it does not depend on the solver's persistent-process support --
which is precisely why the DLL transport works for Gecode on Linux where the exec
transport will not start.

`smoketest/run.sh` separates the two accordingly. DLL transport plus a functional
value propagator returning a correct objective is *required* and fails the build.
The `blackbox_exec` checks and the bounds propagators are *reported*: they print
`n/a` where the solver says the transport is unsupported, and the run still
succeeds. Weakening the check would be dishonest if the benchmarks needed exec
mode -- they do not, and the required check is exactly what they do need.

## 19. Concurrent baseline seeds clobbered each other's result files

`BASELINE_SEEDS = 5` runs each baseline method five times per instance, as
separate processes -- separate SLURM array tasks on the cluster. `ResultWriter`
named its files `{row}_{configuration}_sol.yml`, and `configuration` was just
`baseline-<method>`, with no seed in it. So all five seeds of `baseline-ils` on
one instance opened the *same* path.

Concurrently, as they do under SLURM, the writes interleave and the file stops
being valid YAML:

```
ruamel.yaml.scanner.ScannerError: mapping values are not allowed here
  in ".../1_baseline-ils_sol.yml", line 25, column 43
```

which is what `mzn-bench collect-objectives` hit. Run one after another instead
-- which is what every local test in this repo had been doing, with `--seeds 1`
or a small local loop -- there is no crash at all, because each `open(path, "w")`
truncates cleanly before the next seed starts. It is silent instead: only the
last seed to finish leaves any trace, and the other four are simply gone. That
is the worse failure, and it would have passed every check in this repo, because
nothing here was asserting *how many* seeds' results existed, only that the ones
present were well-formed.

Fixed by separating two things that had been conflated: the value written into
each record's `"configuration"` field, which analysis groups by, and the path a
writer uses on disk. `harness.ResultWriter.file_id` (default: fall back to
`configuration`, which reproduces mzn-bench's own naming exactly, unaffected)
lets `baselines/runner.py` write to `{row}_baseline-<method>-seed<k>_sol.yml`
while every record still says `configuration: baseline-<method>`. `validate.py`
now reads that field from the stats file -- always written, even for a run that
found no solution -- rather than parsing it back out of the filename, since the
filename no longer identifies the configuration on its own.

Verified with five seeds launched concurrently against the same (row, method):
five distinct files, five distinct objectives, all reporting the shared
configuration, correctly grouped into one row by `analysis.tables`. Regression
test in `harness.py`'s `demo()`.

**If you have baseline results from before this fix**, discard and re-run them --
depending on timing they hold either a corrupted file or only one of five seeds'
worth of data, and neither is visible from the CSV alone.

## 20. scipy's differential evolution stopped itself early, breaking "equal wall-clock"

`baseline-de` finished in 6.7s against every other method's full 60s timeout, on
the same instance. Not the oracle's budget: reproduced locally, `differential_
evolution` returned `success=True, message="Optimization terminated
successfully"` after 5 generations and 1440 calls -- its own default `tol=0.01`
convergence check, independent of `maxiter`.

Why `de` triggers it and `de_cons` (same call, next to it) mostly does not:
`de`'s proposals are repaired (`NEEDS_REPAIR = {"de", "tpe"}`), and repair is a
deterministic prefix-then-fill construction, so many raw population members
collapse onto the same or near-identical feasible layout. The population's
fitness spread tightens fast and scipy calls it converged -- correctly, by its
own criterion, and wrongly for a benchmark whose whole basis is comparing
methods at equal wall-clock. `de_cons` isn't repaired, infeasible proposals stay
`+inf`, and the wider spread keeps it from tripping the same check, but nothing
guaranteed that on every instance.

Fixed with `tol=0`: the convergence condition `population_std <= atol + tol *
|mean|` then requires an exactly-zero spread, so only `OutOfBudget` ends a run.
Verified locally with a stand-in budget: before, converged in 1.9s at 1440 calls;
after, ran the full window at ~2000 calls/second with no early return.

**Any DE results collected before this fix are not comparable to the other
methods** -- they were run on a fraction of the intended budget. Re-run them.

## 21. Model parameters and configuration data drifted apart, unnoticed until the cluster

An entire round of cluster runs produced nothing usable for two of three
benchmarks, from the same underlying mistake in opposite directions.

`bench.py` supplies model parameters through mzn-bench's `extra_data`, and every
declared-but-unassigned parameter must appear there -- no more, no less.
Making `lns_percentage` configurable meant unassigning it in the model and adding
it to `extra_data`; that was done for two models out of three. Separately,
`use_bound` was added to fjsspw's model as the ablation switch and never added to
any configuration.

| benchmark  | fault                                    | MiniZinc's answer |
|------------|------------------------------------------|-------------------|
| fjsspw     | `use_bound` declared, never supplied     | `symbol error: variable 'use_bound' must be defined` |
| tablealloc | `lns_percentage` assigned *and* supplied | `type error: multiple assignment to the same variable` |
| windfarm   | consistent                               | ran fine          |

Both are compile-time errors, so every MiniZinc run failed instantly: 42 jobs for
fjsspw, 24 for tablealloc, each holding a 900-second allocation. Nothing upstream
noticed. `make check` passed, because nothing was compiling the models against
the configurations that would actually be used -- the local tests all invoked
models with hand-written `-D` flags that happened to be correct.

What made it hard to see from the results: the two failures did not present
alike. fjsspw's runs recorded `status: ERROR` with the message intact, but
tablealloc's recorded `status: UNSATISFIABLE` with `error: None` -- indis-
tinguishable in the CSV from a model that genuinely has no solution. The visible
symptom in both cases was a *downstream* one, `analysis/collect_bb.py` aborting
with "no counter files", because a solver that dies before its first propagation
never starts a blackbox and so never writes counters.

Two fixes. `tests/test_configurations.py` compiles every (benchmark,
configuration) pair with exactly the `extra_data` that will be sent -- verified
against both faults by reintroducing each and confirming the relevant three tests
fail. And `collect_bb.py` no longer treats missing counters as fatal: they are
one supplementary column, and aborting there discarded the objectives, the
validated re-scoring and the figures along with them. It now warns, says which of
the three possible causes it is, and carries on.

## 22. The wind farm "domain baseline" was misattributed

`baseline-smart-start` was named after, and documented as "the same idea as",
TopFarm's `smart_start`. Checking the actual source rather than the signature,
both halves of that were wrong.

**It is a different algorithm.** TopFarm's `smart_start` scores a placement step
with a single vectorised AEP-*map* pass: the standalone AEP of a probe turbine in
the existing wake field, which ignores the new turbine's wake back onto the
turbines already placed. It costs 0 or `n_turbines` evaluations. Ours scores
every remaining candidate by the true AEP of the resulting partial layout --
about `n_turbines * n_candidates` evaluations, 159 730 in a 900-second run. Ours
is the stronger greedy (exact objective, not a surrogate) at far higher cost, so
the docstring's claim about what TopFarm costs was simply false.

**It is not a published method, and not from the paper the benchmark comes from.**
TopFarm presents `smart_start` as a warm start -- "improve your initial layout
*before optimization*" -- and its own examples list "smart start" and "smart start
+ 50 iter. optimization" as separate rows, the former being what the latter
improves on. And it was never an IEA37 Case Study 1 entrant: the NREL report
(NREL/CP-5000-72935) contains no occurrence of TopFarm, DTU, "smart start" or
"greedy". That study's 10 submissions were continuous optimisers, won in all
three farm sizes by SNOPT with Wake Expansion Continuation.

Renamed to `greedy-exact` and documented as ours. It is a fair thing to have to
beat; it is not evidence about anybody's published algorithm.

What is still missing, and should be said plainly in the paper: we compare
against no published wind-farm method at all. The natural discrete comparator is
Cazzaro & Pisinger's neighbourhood-search MILP (WES 8:1453, 2023), whose
formulation and candidate-set recipe we borrowed but whose *algorithm* we never
ran. The IEA37 numbers we quote are continuous optima and serve only as an
unreachable ceiling for a discrete grid. So the defensible claim is "beats a
strong greedy and a set of standard blackbox optimisers on a shared oracle", not
"beats the state of the art".

Two published-number caveats while here. The paper's Table 2 gives the best
16-turbine AEP as 418 924.41 MWh (sub4), while the result YAMLs in the case-study
repository give 421 561.90 for the best participant -- different vintages of the
same study, and the paper's table is the citable one. And a prior version of this
file quoted the repository figures without saying which they were.

## 23. The best wind farm methods exploit exactly what a blackbox interface hides

Asked to compare against the best method from IEA37 Case Study 1 that uses the
blackbox simulation, the answer turned out to be that there essentially is not
one, and the reasons are worth the paper's space.

**The winner is not a blackbox method.** SNOPT+WEC took first place in all three
farm sizes by differentiating the wake model. Six of the ten submissions were
gradient-based. None is reachable through a `AEP(layout) -> float` oracle.

**Nor is the best gradient-free one.** The full pseudo-gradient (Quaeghebeur,
Bos & Zaaijer, *Wind Energy Science* 6:815, 2021; submissions 3 and 9 of the case
study) is the best GF entry at every size. But its whole efficiency claim --
about seven wake-model calls per iteration -- rests on constructing a per-turbine
search direction from *internals*: per-turbine, per-direction wake losses, and
per-pair "blame fractions" splitting each turbine's loss over the turbines waking
it. A scalar objective cannot supply either. The methods that a blackbox
interface can host are the two weakest GF entries, a basic GA and a simple PSO,
10-11% behind at 36 and 64 turbines.

**And none of the ten was discrete.** Every submission optimised continuous
coordinates. The pseudo-gradient update is a real-valued vector field with an
adaptive step measured in rotor diameters and a constraint repair that projects
onto arbitrary points; on a candidate grid at 1.7 diameters, most intended moves
round to nothing. There is no published discrete variant, so a candidate-set
formulation has no in-study comparator at all.

That is not a reason to give up on the comparison, because the case study exists
precisely so results on one shared objective can be compared, and our oracle
reproduces its baselines to the digit. `analysis/literature.py` sets our
validated AEP against all ten published entries directly -- no reimplementation,
so no fidelity risk. On 16 turbines, `mzn-gecode-lns` reaches 403 224 MWh:

| | AEP (MWh) | vs ours |
|---|---:|---:|
| SNOPT+WEC (best overall, gradient-based) | 418 924 | +3.90% |
| **mzn-gecode-lns (ours, discrete)** | **403 224** | -- |
| Full pseudo-gradient (best gradient-free) | 402 319 | -0.22% |
| Basic genetic algorithm | 392 588 | -2.64% |
| Simple particle swarm | 388 758 | -3.59% |
| (provided layout) | 366 942 | -9.00% |

So the blackbox interface lands just past the best published gradient-free
method and 3.75% short of the best gradient-based one -- while choosing from a
fixed candidate set, which can only cost energy against a continuous optimum over
the same site. Both directions of that comparison are informative, and the
caveats printed by `analysis/literature.py` belong beside the numbers.

Two corrections while here. WES 8:1453 (2023) is Pérez-Rúa, Stolpe & Cutululis,
not Cazzaro & Pisinger as cited earlier; their code is "available upon request"
and needs CPLEX, so it is not a comparator we can run. And the case-study
repository holds two entries (par11, par12) that post-date the paper and beat
every number in it; they are excluded here as undocumented, but an earlier
version of these notes quoted par12's figures as "best published" without saying
so.

## 24. Two of the three benchmarks had no source-paper baseline at all

The wind farm baseline turned out to be misattributed (#22), which prompted the
same question of the other two. The answers were worse.

**tablealloc ran no SimOpt solver.** All five baselines were generic ones of our
own. SimOpt ships solvers meant for exactly this problem, and `RNDSRCH` is the
one compatible with `TABLEALLOCATION-1` -- every other shipped solver declares
`variable_type = CONTINUOUS`, and this problem is `DISCRETE`. That was noted
during the initial survey and then skipped for expedience. Our `random` baseline
is a uniform sampler, not RNDSRCH, which is a different algorithm.

**fjsspw's "method from the literature" was mostly ours.** `method_greedy` ran
the suite's `GreedyFJSSPWSolver` once and then spent the remaining ~99.9% of the
budget sampling *our* randomised list scheduler. Since `method_random` does
exactly that too, `baseline-greedy` and `baseline-random` were the same method
under two names, which is why both reported 18820 on 2c_Hurink_rdata_50 -- and
the suite's authors were being credited with a number their solver contributed
one sample to.

Both are now fixed.

`bb/tablealloc.py::method_simopt_rndsrch` runs SimOpt's `RandomSearch.solve`
itself -- their loop, their improvement rule, their MRG32k3a stream for drawing
candidates. Two adaptations, both to make it our problem rather than theirs:
`check_deterministic_constraints` and `get_random_solution` are overridden to our
enriched feasible set (zoning, staffing, refurbishment budget) so it samples the
constraints we actually pose; and `replicate` returns our oracle's value, which
is the same SimOpt model averaged over `reps` replications, so every method is
scored by one function and RNDSRCH's calls are counted in the same currency.
`simulate` is overridden to skip SimOpt's model RNG priming, which is unreachable
once `replicate` no longer touches the model. Measured on ta-m-loose at 12
seconds: 59 512 evaluations, best 532 725 cents -- matching what Gecode LNS
reaches there.

`bb/fjsspw.py::method_greedy` now runs their solver and stops. One dispatching
pass, one schedule, one evaluation, 0.03 s. On 2c_Hurink_rdata_50 it scores
32 314.5, not the 18 820 previously reported under its name -- so the honest
figure is far worse than the borrowed one, and the gap between it and everything
else is the actual result. `baseline-random` continues to measure what restarts
are worth.

Still missing for fjsspw: the competition repository we vendor ships no
lower/upper bound tables. Those live in the separate 402-instance
`FJSSP-W-Benchmarking` repository, whose `instances/InstanceData` records
best-known results from "a combination of state-of-the-art solvers and a GA".
Comparing deterministic makespans against those would be the fjsspw equivalent
of the wind farm's published-numbers comparison, and is not done.

## 25. A solver id can silently run another installation of that solver

`minizinc --solver org.gecode.gecode` does not mean the Gecode installed next to
that `minizinc`. MiniZinc collects solver configs from `MZN_SOLVER_PATH`,
`~/.minizinc/solvers`, the `mzn_solver_path` entries in the user's
`Preferences.json`, its own `share/minizinc/solvers` and system directories such
as `/opt/homebrew/share/minizinc/solvers` and `/usr/local/share/minizinc/solvers`.
Every config with the requested id stays registered. The command line runs the
first one it loaded, and it reads `MZN_SOLVER_PATH` first. If a requested
version matches none of them, MiniZinc falls back to any config with that id,
without a warning.

On the laptop where this repository was set up, four configs claimed
`org.gecode.gecode`: the pinned 6.6.1, a 6.6.0 build listed in
`Preferences.json`, Homebrew's 6.4.0 and a 6.3.0 under `/usr/local`. The command
line picked 6.6.0. minizinc-python's `Solver.lookup`, which both `bench.py`
scripts used, takes the first matching entry from `minizinc --solvers-json`;
that was Homebrew's 6.4.0, which it then ran as
`--solver org.gecode.gecode@6.4.0`. Nothing failed. The runs produced plausible
results from a solver we had not pinned. Chuffed was right only because no other
Chuffed was installed, and Gini/Spread uses nothing else. A local Gecode result
from before the fix is suspect; on a cluster, it depends on what else is
installed there.

There are now two defences, one for each way of running a solver, and a check:

- `env.sh` puts `software/install/share/minizinc/solvers` first on
  `MZN_SOLVER_PATH`, so the command line and anything that shells out to it find
  the pinned configs first.
- `bench.py` loads each solver from its config file in `software/install` with
  `minizinc.Solver.load`, which passes the file's path as `--solver`. mzn-bench
  reloads the same path in each SLURM job.
- `software/check.sh` runs each solver id with `-v` and fails if the solver
  library MiniZinc reads comes from outside `software/install`. With
  `MZN_SOLVER_PATH` unset, it fails on that laptop, as it should.

`Solver.load` parses the config with Python's `json`, which is stricter than
MiniZinc: Chuffed's `chuffed.msc` ends a list with a trailing comma, so loading
it failed. `install.sh` now removes the comma from the installed copies, and
`check.sh` verifies that every installed config is valid JSON.
