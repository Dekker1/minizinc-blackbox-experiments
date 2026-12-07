# Time-dependent transition times (TD-TSPTW)

A single vehicle serves a set of customers, each inside its time window, and
returns to the depot. The time to go from i to j depends on when the vehicle
leaves i: leaving at time t, it arrives at `arr_ij(t)`, a nondecreasing (FIFO)
function. The objective is the return time. This is the time-dependent
travelling salesman problem with time windows, TD-TSPTW, and it stands in for
any machine with sequence- and time-dependent setups.

The constraint under test is the transition
`succ[i] = j -> reach[j] >= arr_ij(leave[i])`. Plain MiniZinc can state it
exactly in two ways: tabulate `arr_ij` over the departure window and use
`element`, or encode the arrival function segment by segment with linear
constraints. A blackbox bounds propagator evaluates `arr_ij` directly. The
question is whether, on recognised benchmarks, the blackbox beats the
strongest plain model in the same solver, and how that depends on the number
of segments per arc and on the time resolution.

The experiment is ported from the showcase study
(`blackbox-showcases/study/transitions`). What changed is listed under
[Differences from the study](#differences-from-the-study).

## Layout

```
models/            td-base.mzn (shared), the three transition encodings, reasons, searches
blackboxes/        tdpwl.cpp and tdsine.cpp, the two blackbox libraries (built by install.sh)
instances/raw/     the benchmark files, as downloaded (SOURCES.md)
instances/         selection.json, references.csv, MANIFEST.sha256
make_instances.py  builds instances/generated/ from raw/ and the sine generator
tdlib.py           instances, exact evaluation, segments, validation
bench.py           the six run sets, the final grid, or only what the study lacks
study.py           imports the study's runs and checks they match this experiment
validate.py        the validator the collector runs on every solution
analysis.py        tables and the figure, from the raw results only
crosscheck.py      every model and solver on small instances, against brute force
tests/             unit tests, data checks, the incomplete-blueprint control
report/            the preliminary report (preliminary.tex) and its generated data
```

## Models

`models/td-base.mzn` holds everything except the transition constraint and
the search:

- `circuit(succ)` over the customers and the depot. `succ[i]` holds only arcs
  that can be met: arc (i, j) is removed when a vehicle that leaves i at its
  earliest end still arrives after j's latest start.
- `start[i]` in the customer's window, `depart` fixed at the depot's ready
  time (under FIFO, waiting at the depot never helps) and `objective`, the
  return time.
- For every allowed arc, `time_dependent_transition(i, j, succ[i] = j)` over
  `leave[i]` (end of service) and `reach[j]` (start of service).
- Implied constraints: a `disjunctive` over the starts, with each duration
  equal to the service time plus the smallest transition out of the customer,
  and lower bounds on the objective from every customer's earliest return to
  the depot.

Three encodings of the transition constraint, each in its own file:

- **table** (`td-table.mzn`): `arr_ij` as an array over the departure window,
  through `element`. Its size is arcs × window length × S, where S is the
  time scale. The ari15 tables at S = 100 have 16 million entries.
- **pwl** (`td-pwl.mzn`): the integer arrival function as segments
  `arr(t) = ceil((P t + Q) / R)`, with a forward and a backward inequality per
  segment. Its size does not depend on S or on the window, only on the number
  of segments. Gecode propagates it to the same fixpoint as the table (its
  search trees are identical, which `crosscheck.py` checks), but every change
  of `leave[i]` wakes every segment constraint of every arc out of i.
- **bb-pwl** and **bb-sine** (`td-bb-pwl.mzn`, `td-bb-sine.mzn`): one
  `blackbox_bounds` propagator per arc over
  `(bool2int(succ[i] = j), leave[i], reach[j])`. `tdpwl.cpp` takes the same
  segments as the pwl model and evaluates by binary search; `tdsine.cpp`
  evaluates the sine family's formula. Both are bounds consistent for one
  arc. A call costs O(log segments) for `tdpwl` and O(log window) for
  `tdsine`, whatever S is.

The reason blueprint (`reason-exact.mzn`) names, for each output bound, the
input bounds it depends on. Chuffed, Huub and CP-SAT build their explanations
from it. `reason-coarse.mzn` declares that every output depends on every
input; it is the ablation.

The search (`search-fixed.mzn`) branches on `succ` (first fail, smallest
value first; customers are numbered by window start), then on the times, all
`indomain_min`. `search-lns.mzn` adds Gecode's
`relax_and_reconstruct(succ, 70)`, run with Luby restarts.

### Variants tried and not kept

- `disjunctive_strict` as the implied constraint. Chuffed 0.14.0 then
  reports feasible instances unsatisfiable (ari15 15_70_A_A1 with every
  model, ari18r 15_70_A_50_A1 with the blackbox). Every duration is
  positive, so the non-strict `disjunctive` states the same thing, and with
  it every configuration proves the right optima.
- A path-building search, with an `order` array channelled to `succ`. Better
  on one pilot instance, worse on another.
- The first pwl encoding, with only the forward inequality. It is weaker
  than the table: Gecode needed 9,133 nodes on sine-n8-T1000 against 5,163.
  With the backward inequality the trees are identical.

Neither plain model dominates. The pwl model is the fastest when arcs have
one or two segments (ari15) and the slowest on the sine family, where every
run of
constant transition time is a segment. Both are therefore baselines in the
preliminary runs, and the analysis takes the better of them per solver and
instance set. The final grid runs only the better one per configuration
(see [The final grid](#the-final-grid)).

## Instances

Sources, URLs, licences and the conversion to integers are in [SOURCES.md](SOURCES.md).

| family | source | segments per arc | instances |
|--------|--------|------------------|-----------|
| `ari18r` | Arigliano et al. 2018b, 73 zones, speeds rounded to 0.01 | 24–72 | 11, n = 15 and 20; S = 10, two also at S = 1 |
| `ari15` | Arigliano et al. 2015, 3 zones | 1.4–1.5 | 2, n = 40; S = 1, 10 and 100 |
| `sine` | generated, two sine terms per arc | 48–488 | 3, n = 16 and 18; horizons 2,000 and 20,000 |

The study picked them in a pilot with Gecode, the blackbox and the fixed
search, to cover the range from easy to out of reach:

- ari18r with β = 0.5 and n = 15: six instances the blackbox proves within
  30 s and one it does not (15_70_A_50_A3).
- ari18r with n = 20: two instances unproven in 30 s, for the anytime
  comparison.
- ari18r with β = 0, the widest windows: two instances where depth-first
  search is far from the optimum, so Gecode also runs LNS on them.
- ari18r at S = 1 for two instances, to separate resolution (the table
  shrinks tenfold) from segment count (unchanged).
- ari15: solved in under a second by every model. These instances show the
  case with few segments and the resolution axis, as the table grows from 0.16
  to 16 million entries.
- sine: one instance proved in 0.2 s and two unproven in 30 s.

The instances are built on each machine, not stored in git:

```sh
uv run python transitions/make_instances.py --check   # compares with MANIFEST.sha256
```

## Configurations

`bench.py` has six run sets, each with a single time limit. The first five
are one mzn-bench run each:

| run set | instances | models | configurations | limit |
|---------|-----------|--------|----------------|-------|
| `ari18r` | 13 | table, pwl, bb-pwl | MAIN | 60 s |
| `ari15` | 6 | table, pwl, bb-pwl | MAIN | 20 s |
| `sine` | 3 | table, pwl, bb-sine, bb-pwl | MAIN | 60 s |
| `lns` | 2 (ari18r, β = 0) | table, pwl, bb-pwl | `gecode-lns` | 60 s |
| `coarse` | 4 (ari18r) | bb-pwl with the coarse blueprint | LCG | 60 s |
| `long` | 13 (ari18r and sine), 42 cells | table, pwl, bb-pwl | `gecode-fixed`, `chuffed-fixed`, `huub-free`, `cpsat-free` | 300 s |

MAIN is `gecode-fixed` and LCG; LCG is Chuffed, Huub and CP-SAT, each
with the model's search (`-fixed`) and with free search (`-free`). Every
configuration uses the same search file with every model, so the blackbox and
its baselines always share their annotations. Gecode has no free search.
With the fixed search, its three exact models explore the same tree, so the
comparison is cost per node and what that buys within the limit.

`bb-pwl` on the sine family checks that the generic segment library does as
well as the dedicated sine evaluator.

The `long` run set is the study's second pass. It takes the five
like-for-like pairs the study reported: `table` against `bb-pwl` with
`gecode-fixed`, and `pwl` against `bb-pwl` with `gecode-fixed`,
`chuffed-fixed`, `huub-free` and `cpsat-free`. On each instance where one
side of a pair did not finish within 60 s, the unfinished side runs again at
300 s. A run that finished within 60 s cannot change with a longer limit, so
it is reused. Where neither side finished, the study reran only one instance
per pair. The cells differ across configurations, so the run set has one
mzn-bench run per configuration.

### The final grid

`bench.py final` is the grid for the final runs. It has the run sets
`ari18r`, `ari15`, `sine`, `lns` and `coarse`, with the same instances and
configurations as above, and every run at 300 s. Each configuration runs one
plain model (its baseline) and one blackbox model, locked per instance family
in `FINAL_MODELS`:

| configuration | `ari18r` | `ari15` | `sine` |
|---------------|----------|---------|--------|
| `gecode-fixed` | table, bb-pwl | pwl, bb-pwl | table, bb-sine |
| `chuffed-fixed`, `chuffed-free` | table, bb-pwl | pwl, bb-pwl | table, bb-sine |
| `huub-fixed`, `huub-free` | pwl, bb-pwl | pwl, bb-pwl | table, bb-sine |
| `cpsat-fixed`, `cpsat-free` | pwl, bb-pwl | pwl, bb-pwl | table, bb-sine |
| `gecode-lns` (run set `lns`) | table, bb-pwl | | |

The choice follows the analysis's best-variant rule on the preliminary run
sets: most instances proved, ties broken by mean PAR2. Where that also ties,
other evidence from the same runs decides:

- `ari18r`: Gecode and Chuffed with the fixed search prove instances only
  with the table. Neither plain model proves any instance for Huub, CP-SAT or
  Chuffed with free search. Chuffed's free search takes the table, which
  finds the better tour on every instance. Huub takes pwl, which finds a tour
  on more instances. CP-SAT takes pwl because its table model exceeds the
  memory cap on four or five instances. In the `long` run set, Gecode's pwl
  model proves one instance the table does not, at 298 s; that is too close
  to the limit to overturn the 60 s result.
- `ari15`: pwl proves every instance with every configuration and is never
  slower in PAR2 than the table.
- `sine`: the table proves at least as many instances as pwl everywhere.
  bb-sine proves as many as bb-pwl and has the lower PAR2, except with
  `chuffed-fixed`, where the two differ by less than a millisecond on the
  one instance they prove, with the same nodes; it takes bb-sine, as
  `chuffed-free` does.
- `gecode-lns`: LNS proves nothing on the wide-window instances, so it takes
  the models of `gecode-fixed`, which the LNS table compares it with.

The `lns` run set is in the final grid because the analysis reports the best
tour LNS finds against the fixed search. So is the coarse ablation, on every
LCG configuration, against the locked bb-pwl. The final grid has no `long`
run set, since at 300 s every run already has the long limit. It also leaves
out `bb-pwl` on the sine family and the second plain model of each
configuration; the preliminary runs already compared them.

The locked models differ across the configurations of `ari18r`, so that run
set has one mzn-bench run per configuration, in
`results/<name>/ari18r/<configuration>/`. The analysis reads it unchanged.

Every run gets one thread and an 8 GB memory cap. The wrapper records each
run's peak memory, and the analysis counts any run that exceeds the cap as
unsolved and lists it. CP-SAT's table model on five ari18r instances and
Chuffed's pwl model on the largest sine instance exceed the cap.

### Runs reused from the study

The study already ran much of this grid: part of the 20 s and 60 s run sets
in campaign 1, and the whole `long` run set in its second pass. They ran on the same machine with the stack pinned in `software/`: MiniZinc 2.11.0,
Chuffed 0.14.0 and the Huub and CP-SAT proofs of concept. For Gecode, the
study and the gap runs used 6.6.1, whereas `software/` pins 6.6.2. The two
versions explore the same search trees here. In the cross-check, every
Gecode run has the same nodes, failures and solutions under both. The Huub
sources differ only in the versions of some parsing crates in `Cargo.lock`,
and the CP-SAT sources only in the error path for an invalid model. The
study's runs are imported rather than repeated. For every file a record
names, `study.py` checks that the study's copy still has the digest recorded
at run time. It also checks that the copy matches this experiment's file
apart from comments, layout and the line naming the blackbox library (for
models) or the generator's comment line (for data). For the blackbox
libraries, it checks that each binary was built after its source last
changed, and that the source is, apart from comments and layout, the one
this experiment's blackbox started from (`study.py` records its digest).
Finally, it checks that the study's 300 s runs are exactly the cells of the
`long` run set.

`bench.py gaps` runs the rest:

- Huub and CP-SAT on the instances and models the study left out;
- Chuffed's free search with `pwl`, and every Chuffed variant the study did
  not run on the sine family;
- Gecode's fixed search on the two wide-window instances;
- the coarse ablation for Huub and CP-SAT.

The gap campaign ran on 4 December 2026 with Gecode 6.6.1, starting at a load
average of 4.5. The analysis joins the two halves, and its `source` column
says which campaign each run comes from.

The two halves record different things. The study timed runs shorter than
10 s three times and kept the median, and it recorded no peak memory. Its
records keep each solution's objective but not its values, so the
study's validator, which ran during every run, is the only check of those
solutions.

## Running

Set up the stack first (top-level README). `install.sh` builds the blackbox
libraries and writes `models/blackbox_libs.mzn`, which holds their absolute
paths and is not in git.

```sh
uv run python transitions/make_instances.py
uv run python transitions/study.py                          # import the study's runs
uv run python transitions/bench.py gaps --name prelim --jobs 4
uv run python transitions/analysis.py --name prelim --report transitions/report/data
cd transitions/report && latexmk preliminary
```

`study.py --from <dir>` reads the study's results directory (the one holding
`campaign-1/` and `pass2/`) from another location.

The final runs use the final grid on SLURM and leave out the study's runs:

```sh
uv run python transitions/bench.py final --name final --slurm
uv run python transitions/analysis.py --name final --no-import --report transitions/report/final
```

`bench.py all` runs the whole preliminary grid instead, and `bench.py <run
set>` runs one run set. `--dry-run` prints what a command would run. Raw
results go to `results/<name>/`, and the analysis writes its CSVs
next to them.

## Correctness

`make -C transitions check` runs all of the following:

- `tests/test_tdpwl.cpp` and `tests/test_tdsine.cpp`: 50,000 random
  functions and boxes each. The output box must equal the bounds-consistent
  box found by brute force, and every changed bound must follow from the
  bounds its blueprint names.
- The data check: for every arc and every departure time of the test
  instances, the segments, the table and both libraries equal the direct
  evaluation (exact rationals for IGP, the formula for sine).
- The library check: the installed libraries, the ones the models load,
  against the relation on random boxes.
- `crosscheck.py`: small instances through `bench.py` and the
  collector, with every model and every MAIN configuration. All proved
  optima must equal the brute-force optimum (sine) or the known one (IGP), and
  every solution must pass the validator. On each instance, Gecode with the
  fixed search must explore the same number of nodes with every model that
  solves it; a run stopped at the limit has explored only part of its tree.
- The control: with a blueprint that leaves out one input bound
  (`tests/reason-incomplete.mzn`), Chuffed, Huub and CP-SAT must each give
  at least one wrong answer (an invalid solution, a wrong optimum, a claim of
  unsatisfiability, or an error). They do, which shows all three build their
  explanations from the blueprint, so the coarse ablation measures
  something.

`validate.py` recomputes every arrival from the instance JSON, never from
the tables or segments the models read. The analysis runs it on every
solution of every run, and fails if two runs prove different optima for the
same instance or a run finds a tour below a proved optimum.

## Differences from the study

- The solver grid is complete: every solver runs every model on every
  instance, with both searches. The study ran Huub and CP-SAT on a subset
  and left out Chuffed's free search with pwl. The study's runs are reused
  (see [Runs reused from the study](#runs-reused-from-the-study)).
- On the wide-window instances, Gecode runs LNS as well as the fixed search,
  not instead of it.
- The coarse ablation covers Huub and CP-SAT as well as Chuffed.
- New short runs are not repeated. The study repeated runs under 10 s three
  times and found them deterministic in nodes.
- The cross-check runs through the campaign's own path (bench.py, mzn-bench
  and the collector) instead of a separate script.
- `ari18x`, the one test instance with exact speeds, checks that rounding
  the speeds does not move its optimum.

## Results

Preliminary results are in `report/preliminary.tex`. They are from local
runs and guide the work; the final numbers will come from running the final
grid on the SLURM cluster.
