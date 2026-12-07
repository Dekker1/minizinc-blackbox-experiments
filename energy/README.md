# Fixed-energy tasks

A cumulative task whose duration `d` and height `h` are both variables, with
the product `d · h = E` fixed, looks to a standard cumulative propagator like
a task of energy `lb(d) · lb(h)`. For a rectangle of area 24 that may be
3 × 8 or 8 × 3, that is 9, not 24. Gecode and Chuffed have no cumulative
with energy variables. Yang, Schutt and Stuckey (CPAIOR 2019) added one to
Chuffed's time-table edge finding, but their built-in is not public. This
experiment asks whether a blackbox bounds propagator that performs energetic
reasoning with the exact `E` beats the strongest plain MiniZinc model in
each solver. Because every output depends on every input bound, its reason
blueprint is dense; the second question is what that density costs the
learning solvers.

There are two problem families:

- **Free rectangle packing.** Each rectangle has a fixed area and any
  integer shape with that area. All rectangles go into a strip of fixed
  width, and the strip height is minimised.
- **Scheduling with fixed work content.** Each task of a PSPLIB j30 project
  has fixed work `W` on one renewable resource and may run with any shape
  `d · h = W` within a height range. Precedences hold, and the makespan is
  minimised. This is the discrete time/resource trade-off problem (De Reyck,
  Demeulemeester and Herroelen, 1998) with exact work content.

This experiment is ported from the showcase study
(`blackbox-showcases/study/energy`);
[Differences from the study](#differences-from-the-study) lists what changed.

## Layout

```
models/            the shared parts, the ingredients, the wrappers and the searches
blackboxes/        energy_bb.cpp, the energetic-reasoning blackbox library (built by install.sh)
instances/         free-N, rand-*, gap-* packing instances, sched/ scheduling instances, generate.py
benchmarks/        the 60 PSPLIB j30 files the scheduling instances come from, with checksums
bench.py           runs the preliminary run sets or the final grid (locally or on SLURM), or only the runs the study lacks
study.py           imports the study's runs and checks that they match this experiment
validate.py        the validator the collector runs on every solution
analysis.py        builds the tables and figure from the raw results only
crosscheck.py      runs every model and solver on small instances through the campaign path
tests/             unit tests, the C++ brute-force test of the propagator, data checks and a Huub bug reproduction
report/            the preliminary report (preliminary.tex) and its generated data
```

## Models

`models/packing.mzn` holds the packing part every model shares: the corners
`x, y`, the shape `width, height`, the far corners `right, top` and the
objective `strip_height`, with the area bound as its lower bound. `diffn`
keeps the rectangles apart (Gecode's native `nooverlap`; Chuffed's standard
pairwise decomposition). Two symmetry breakers apply: rectangles of equal
area are ordered by `(y, x)`, and the rectangle with the largest unique area
is reflected into the lower-left quarter. The reflection cut Gecode's nodes
on free-8 from 900k to 185k in the study's pilot. `models/sched.mzn` holds the shared
scheduling part: starts, durations, heights, precedences and the energy
bound `makespan ≥ ceil(ΣW / R)`.

Small model files add one ingredient each, and the wrappers `pack-*.mzn`
and `sched-*.mzn` combine them. The solve item comes from a `search-*.mzn`
file on the command line.

### Plain models

Every plain model links each shape to its area with a table of divisor pairs
and adds cumulative relaxations over the shape variables, one along each
axis for packing. Beyond that:

- **table** (`pack-table`, `sched-table`) adds nothing more. Gecode maps the
  cumulative with variable sizes to `cumulatives`, which does no
  energetic reasoning. Chuffed maps it to `cumulative_vars`, which performs
  time-tabling and time-table edge finding on `lb(d) · lb(h)`.
- **altopt** (`pack-altopt-shape`, `sched-altopt`) adds one Boolean per
  divisor shape and a cumulative over optional tasks of fixed size, one per
  shape. In Gecode, the `var opt` starts reach the native optional
  cumulative, with time-tabling and edge finding on the exact sizes.
- **altvars** (`pack-altvars-shape`, `sched-altvars`) adds the same
  Booleans and a cumulative whose usage per shape is 0 or its size. Chuffed
  has no optional cumulative, so this form lets `cumulative_vars` see the
  exact area once a shape is chosen.

The alternative-shapes models are the strongest plain formulation we found
for letting a solver's own reasoning see exact energies. They only help once
the shapes are chosen.

Huub has a cumulative with variable durations and usages, `diffn` and
`table`, but no optional cumulative, so altopt does not apply to it. Under
free search, table and altvars are about equally strong in Huub, and this
experiment runs table. CP-SAT handles the table, `diffn` and the cumulative
with variable sizes natively, so table suits it too.

### The blackbox

`blackboxes/energy_bb.cpp` implements one propagator per resource over the
capacity `K` and, per task, `S_i, C_i, D_i, H_i` (start, end, duration,
height). It takes the number of tasks and their energies as arguments. For
each task, it tracks the divisor shapes within the current bounds and the
start range of each shape. For every window `[a, b)` with `a` an earliest
or latest start and `b` an earliest or latest end, it computes each task's
least energy inside the window over its shapes, using its exact area. It
then fails on overload, raises `lb(K)` (the objective, along `x`) and
prunes each shape's start range. A shape whose range becomes empty is
dropped, which tightens `D` and `H`. It runs one round per call and lets
the solver call it again. Inputs
with any bound beyond ±2³⁰ come back unchanged, which guards against
overflow on Huub's 64-bit bounds.

The reason blueprint is dense: every output cites all `8n + 1` input
bounds.

The blackbox models add `bb-exact.mzn` to a plain model and change nothing
else: **table-bb**, **altopt-bb** and **altvars-bb**. The ablation,
**table-bbweak**, adds `bb-weak.mzn` instead. It runs the same windows and
rules but counts each task as one shape `lb(D) × lb(H)`, as a standard
cumulative does. The difference between table-bb and table-bbweak is the
contribution of the exact energies alone.

### Searches

The baseline and the blackbox use the same search in every pair:

- **pos** (`search-positions`, `search-sched-starts`): `y` smallest first
  with the minimum value, then `x`, then the shapes. For scheduling,
  starts first, then shapes. Shapes stay open while positions are decided.
- **wdeg** (`search-wdeg`, `search-sched-wdeg`): `dom_w_deg` on the
  positions, then the shapes, with Luby restarts. Gecode only.
- **shapes** (`search-shapes`, `search-sched-shapes`): every shape first,
  then the positions. Gecode only. This is the search under which altopt
  pays off.
- **free**: Chuffed, Huub and CP-SAT with `-f` and the pos annotation.

### Variants tried and not kept

The study tried these and dropped them (its `PROGRESS.md` has the numbers):

- An `int_times` link instead of the table (`pack-times`). The table was
  always at least as strong.
- altopt with the pos and wdeg searches in Gecode. It gave the same tree as
  table (185,334 nodes on free-8) and took 2.5 times as long, so table is
  Gecode's baseline for those searches.
- altopt without the cumulatives over the shape variables. It was much
  weaker (free-6: 51k nodes against 36).
- Restarts with the deterministic pos search in Gecode. Neither table nor
  table-bb proved free-10 either way.
- Gecode's shapes search on scheduling for the study's suite. It ended far
  from the optimum (56, 47 and 83 against 48, 38 and 68 on j3013_1, j3014_1
  and j3029_1). This experiment runs it anyway to complete the grid.
- A random packing family resembling free-N (`wide-nN-sS`, areas uniform
  in `[2N − 1, N²]`). Every configuration proved these instances on the
  first dive, so they are not copied here.
- Scheduling instances with every height from 1 to the capacity (`-f0`).
  The study generated them without using them in its suite, so they are not
  copied here.

## Instances

`instances/generate.py` writes every instance, and `--check` compares the
output with the committed files.

- **free-N**, N = 4..18: Yang, Schutt and Stuckey's free family, with areas
  `i · (2N − i)`, `i = 1..N`. Yang et al. minimise the bounding-box area,
  but their free model's shape domains are unpublished, and with every
  divisor shape allowed the bounding-box problem is trivial: all rectangles
  `1 × E_i` side by side fill a `total × 1` box. Here the strip has width
  `ceil(sqrt(total area))` and the height is minimised. On every free-N
  proved so far, the optimum equals the area bound, so the work is finding a
  packing at the bound or refuting one.
- **rand-nK-sS**: K rectangles of area `a · b`, `a, b` uniform in 2..6, from
  a fixed seed. Only the three with K = 24 are in the suite; the smaller
  ones are easy for most configurations.
- **gap-sS**: small instances in a narrow strip whose optimum is above the
  area bound. The cross-check uses them.
- **sched/**: the PSPLIB j30 parameter sets with resource factor 1 (every
  job uses every resource), sets 13–16, 29–32 and 45–48, instances 1–5. The
  generator keeps the 30 real jobs, their precedences and the most loaded
  resource. Job j gets work `W_j = d_j · r_j` and any shape `d · h = W_j`
  with `h` in `[ceil(r_j / 2), min(R, 2 r_j)]` (`-f2`); the original mode is
  always allowed. The `-kK` files keep only the first K jobs and are used for
  the cross-check.

[SOURCES.md](SOURCES.md) records where the areas and the PSPLIB files come
from and under what terms.

The suite has 17 instances: free-9 to free-16 and rand-n24-s1 to s3 for
packing, and j3013, j3029 and j3045, instances 1 and 2, for scheduling.
At 60 s, free-16 is out of reach for every configuration, so the best
objective found on it shows how close each configuration gets.

## Configurations

`bench.py` has a preliminary grid with two run sets and a final grid
(`bench.py final`) with one:

| grid | run set | instances | cells | limit |
|------|---------|-----------|-------|-------|
| preliminary | `main` | the 17 | every cell of `CELLS` | 60 s |
| preliminary | `long` | the study's decisive pairs | every cell of `LONG` | 300 s |
| final | `main` | the 17 | `FINAL_MODELS` and `FINAL_ABLATIONS` | 300 s |

`all` and `gaps` cover the preliminary grid only. The rest of this section
describes the preliminary grid; [The final grid](#the-final-grid) describes
the final one.

A configuration is a solver with one search. Each configuration runs these
models on both families:

| solver | configuration | models |
|--------|---------------|--------|
| Gecode | `gecode-pos` | table, table-bb, table-bbweak |
| Gecode | `gecode-wdeg` | table, table-bb |
| Gecode | `gecode-shapes` | altopt, altopt-bb |
| Chuffed | `chuffed-pos` | table, table-bb |
| Chuffed | `chuffed-free` | table, altvars, table-bb, altvars-bb, table-bbweak |
| Huub | `huub-pos`, `huub-free` | table, table-bb |
| CP-SAT | `cpsat-pos`, `cpsat-free` | table, table-bb |

Each solver's baseline under each search is the strongest plain model the
study found for it: table for Gecode's pos and wdeg searches, altopt for its
shapes search, table and altvars for Chuffed's free search (each wins on
different instances) and table elsewhere. Every blackbox model is a plain
model plus the propagator, with the same search.

At 300 s, the `long` run set reruns whichever side of the study's decisive
pairs did not finish within 60 s, in `gecode-pos`, `chuffed-free`,
`huub-free` and `cpsat-free`.

Every run gets one thread and a 4 GB memory cap.

### The final grid

The final grid locks each configuration to one plain model and one blackbox
model per family, chosen from the preliminary `main` runs by the analysis's
best-variant rule: most instances proved within 60 s, ties broken by mean
PAR2. Every run has a 300 s limit, compilation included.

| configuration | plain | blackbox | why |
|---------------|-------|----------|-----|
| `gecode-pos` | table | table-bb | the only models run under pos; table-bb is Gecode's best blackbox (7 of 11 packing, 4 of 6 scheduling) |
| `gecode-wdeg` | table | table-bb | the only models run under wdeg; table is Gecode's best plain variant on packing (4 proved) |
| `chuffed-pos` | altvars | altvars-bb | only table ran under pos, so this takes `chuffed-free`'s choice |
| `chuffed-free` | altvars | altvars-bb | packing: altvars proves 9 against table's 7, while altvars-bb and table-bb both prove 10 with altvars-bb at a lower PAR2 (15.9 against 17.7); scheduling: tied counts, with altvars and altvars-bb ahead on PAR2 |
| `huub-pos`, `huub-free` | table | table-bb | table and altvars are about equally strong in Huub, which has no optional cumulative |
| `cpsat-pos`, `cpsat-free` | table | table-bb | CP-SAT handles the table and the variable-size cumulative natively |

Both families have the same winners, but `FINAL_MODELS` in `bench.py`
records the choice per family. Gecode's best plain search is wdeg and its
best blackbox search is pos, so the final grid keeps both, which gives the
best plain against the best blackbox and the like-for-like pair under each
search. `gecode-shapes` is left out. Its altopt baseline proves 2 packing
instances against table's 4 under wdeg, and no Gecode plain variant proves
a scheduling instance at 60 s.

The weak-energy ablation stays where the preliminary grid ran it, on every
instance: table-bbweak on `gecode-pos` and `chuffed-free`. Because
`chuffed-free`'s locked blackbox is altvars-bb, it also keeps table-bb, the
ablation's reference. The `long` run set is dropped, since every final run
already has 300 s.

### Runs reused from the study

The study already ran most of this grid's `main` runs in campaign 1 (at
60 s) and all of the `long` runs in its second pass (at 300 s). They ran on the same
machine with the stack pinned in `software/`: MiniZinc 2.11.0, Chuffed
0.14.0 and the Huub and CP-SAT proofs of concept. For Gecode, the study and
the gap runs used 6.6.1, whereas `software/` pins 6.6.2. The two versions
explore the same search trees here. In the cross-check, every Gecode run
has the same nodes, failures and solutions under both. The study's runs are
imported rather than repeated. For every file a record names, `study.py`
checks that the study's copy still has the digest recorded at run time. It
also checks that each model and search file matches this experiment's copy
(apart from comments, layout and the line naming the blackbox library) and
that each instance file is identical. For the blackbox library, it checks
that the binary was built after its source last changed. That source must
match the one this experiment's blackbox started from, apart from comments
and layout (`study.py` records its digest).

`bench.py gaps` runs the rest, all in `main`:

- Gecode's wdeg and shapes searches on scheduling, and the weak ablation on
  every instance (on scheduling the study ran only pos, and it ran the
  ablation only on free-9 to free-11);
- Chuffed's pos search on scheduling, and altvars, altvars-bb and
  table-bbweak under free search;
- Huub and CP-SAT with the pos annotation on every instance (the study ran
  it on free-12 and free-13), and with free search on the three scheduling
  instances the study left out.

The gap runs used the same machine on 4 December 2026, four at a time,
starting at a load average of 4.2. Every solution from them passes the
validator.

Huub's packing runs were then repeated. `software/huub` carries
upstream's fix for a `diffn` bug (see [A Huub bug](#a-huub-bug)), and
every packing model has variable sizes, so the fix can change any of them.
These are the `main` cells of `huub-pos` and `huub-free` and the `long`
cells of `huub-free`, rerun with

```sh
uv run python energy/bench.py all --name prelim --only huub-pos huub-free --family pack --jobs 4
```

They replace both imported and gap runs. The reruns used the same
machine on 5 December 2026, four at a time. Scheduling has no `diffn`, so
Huub's scheduling runs stand.

The analysis joins the imported and new runs, and its `source` column
records where each run came from. For runs shorter than 10 s, the study timed each run three
times and kept the median; it recorded no peak memory. Its records keep each
solution's objective but not its variable values, so the validator that ran
during the study is the only check on those solutions.

## Running

Set up the stack first (see the top-level README). `install.sh` builds the
blackbox library and writes `models/blackbox_libs.mzn`, which holds its
absolute path and is not in git.

```sh
uv run python energy/study.py                          # import the study's runs
uv run python energy/bench.py gaps --name prelim --jobs 4
uv run python energy/analysis.py --name prelim --report energy/report/data
cd energy/report && latexmk preliminary
```

`study.py --from <results directory>` reads the study's records from another
location. The final grid runs on its own, without the study's runs:

```sh
uv run python energy/bench.py final --name final --slurm
uv run python energy/analysis.py --name final --no-import --report energy/report/final
```

Its run set is called `main`, like the preliminary one, so the analysis reads
it unchanged; with no `long` run set, `long.csv` stays empty. To run the whole
preliminary grid instead, use `bench.py all`. `bench.py <run set>` runs one
run set, and `--dry-run` prints what it would run. Raw results go to
`results/<name>/`, and the analysis writes its CSVs
next to them. With `ENERGY_BB_STATS=1`, which `bench.py` sets, the library
prints its call count when it unloads, and the analysis reports that count.

## Correctness

`make -C energy check` runs all of the following:

- `tests/test_energy_bb.cpp`, built from source: 50,000 random resources of
  1 to 5 tasks, each enumerated exhaustively. On the first call, at the
  fixpoint of repeated calls and on a call at the fixpoint, the propagator
  must not fail when a schedule exists and must keep the hull of all
  schedules, in both modes. No output is unsound. At the fixpoint, the
  exact mode detects 32,191 of 32,267 infeasible cases and brings 344,790 of
  350,474 bounds to the hull (98.4%); the weak mode detects 17,450 and
  brings 211,266 (60.3%).
- The library check: the installed library (the one the models load) fails
  on a resource that only the exact energies overload, does not fail on it
  in weak mode and leaves bounds beyond 2³⁰ unchanged.
- The data checks: the instances regenerate byte for byte, the PSPLIB files
  match their checksums and the free family's areas are Yang et al.'s.
- The validator checks: it accepts known optimal solutions and rejects
  broken ones (wrong area, outside the strip, overlap, broken precedence,
  overload and wrong objective).
- The import and analysis checks: the study's names map to this
  experiment's, and the import ignores only comments, layout and the
  library path. The analysis check confirms that disagreeing optima are
  flagged.
- `crosscheck.py`: runs small instances through `bench.py` and the
  collector, with every configuration and every model it can run, at 20 s.
  The packing instances are free-5 to free-7, rand-n6-s1,
  rand-n8-s2, gap-s1 and gap-s10; the scheduling instances are four
  sub-projects of 8 jobs and two of 10. Every solution must pass the
  validator, and every instance must have exactly one proved optimum, equal
  to the one the study's own cross-check found. Every run proves
  optimality.

`validate.py` checks every solution from the instance file alone. For
packing, it checks each shape's area, containment and non-overlap.
For scheduling, it checks the allowed shapes, the precedences, the load at
every start and the makespan. In both, it checks that the reported objective
is the strip height or makespan. The analysis runs it on every solution of
every run and fails if two runs prove different optima or if any run reports
an objective below a proved optimum.

Unlike the ReLU experiment, this one has no incomplete-blueprint control.
We tried two incomplete blueprints: one citing only each task's own bounds
and the capacity, the other citing only the capacity. On the small packing
instances, only Huub gave a wrong answer (free-7: 17, where the optimum is
16). Chuffed and CP-SAT stayed correct with and without free search, so the
control would not show that they build their explanations from the
blueprint. The ReLU experiment's control shows it for all three.

## A Huub bug

In the study, one run had an invalid solution: rand-n24-s2 with the plain
table model and Huub's free search. Its eighth solution had two overlapping
rectangles, and the same happened in the study's 300 s rerun. The model has
no blackbox, and the study reproduced the overlap with stock Huub 100.1.0,
so the bug is in Huub's `diffn`, not in the blackbox proof of concept.

`tests/huub-diffn.mzn` is a minimal reproduction: six rectangles of total
area 11 in a 2 × 5 strip (area 10). Huub 100.1.0 returns a solution with
two overlapping rectangles, while Gecode reports the instance unsatisfiable.
The bug requires variable sizes; with the sizes fixed, Huub also reports it
unsatisfiable. Huub's `develop` branch fixes the bug in commit 18dd4f4
("target and source optimization in no_overlap for non-fixed sizes"), which
is not in a release yet. `software/huub` carries that commit, and a test
checks that the installed Huub reports the reproduction unsatisfiable.

With the fix, all of Huub's packing runs are valid. The plain free-search
run on rand-n24-s2 now proves the optimum (21) in under a second at both
limits. Every other run ends with the same outcome and objective as before.
Of the 32 runs that finished both before and after the fix, 28 explore the
same tree. The other four are free-search runs on free-12, rand-n24-s1 and
rand-n24-s3. Before the fix, the analysis listed the invalid run as a known
solver bug instead of failing; its `KNOWN_INVALID` list is now empty.

## Differences from the study

- The solver grid is complete: every configuration runs each of its models
  on every instance. See [Runs reused from the study](#runs-reused-from-the-study)
  for what that adds.
- The blackbox library is built by CMake's Release build
  (`-O3 -DNDEBUG`) instead of the study's Makefile (`-O3`). The library has
  no assertions, so the binaries do the same work, and `study.py` checks
  that the sources are the same.
- The cross-check runs through the campaign's own path (`bench.py`,
  mzn-bench and the collector) instead of a separate script, on every
  configuration, including CP-SAT, at 20 s instead of 10 s.
- The validator also checks the reported objective.
- New short runs are not repeated. The study repeated runs under 10 s three
  times and found them deterministic in nodes.

## Limitations

- **The instances are constructed.** No public benchmark has exact work
  content with free shapes. The packing family adapts Yang et al.'s areas
  to a strip objective, and the scheduling family is derived from PSPLIB.
  Both are documented and can be regenerated from seeded or public sources, but a
  reviewer may still see them as made for the purpose.
- **The natural competitor is not available.** Yang et al.'s energy-aware
  time-table edge finding inside Chuffed, with real explanations, would be
  the fair comparison for the learning solvers. It is not public.
- **The blueprint is dense by design.** Every explanation cites all
  `8n + 1` bounds, so the learning solvers get long, weak nogoods. This
  experiment measures that cost rather than avoiding it.
- **One global propagator dilutes `dom_w_deg`.** A failure of the blackbox
  raises the weight of every variable it covers, so Gecode's wdeg search
  loses its focus. The study saw this on an easy random instance, where the
  blackbox run stalled at its first solution, and the plain table model without
  restarts stalls the same way.

## Results

The numbers below combine the 207 study runs and 144 gap runs that still
stand with the 47 Huub reruns. They are preliminary; the final runs will be
on the SLURM cluster. Instances
proved within 60 s by the best plain variant and the best blackbox variant:

| solver | packing (of 11), plain → blackbox | scheduling (of 6), plain → blackbox |
|--------|----------------:|------------------:|
| Gecode | 4 → 7 | 0 → 4 |
| Chuffed | 9 → 10 | 4 → 5 |
| Huub | 10 → 10 | 4 → 5 |
| CP-SAT | 10 → 10 | 4 → 6 |

Gecode, which does not learn, gains from pruning alone: it explores about
26,000 nodes per second with the blackbox against 238,000 without, and
still proves more. The weak ablation proves 4 packing instances and no
scheduling instance, so most of the gain comes from the exact energies.

On the instances both variants prove, the learning solvers need 1.6 to 9
times fewer nodes or failures with the blackbox, but run at 0.54 to 0.91
times the speed of the best plain variant. What they gain is proofs: one
or two more scheduling instances each, and free-14 for Chuffed. Huub and
CP-SAT each prove 10 packing instances with and without the blackbox.
With the fixed search,
the blackbox proves more instances in every learning solver except Huub on
packing (5 against 8).

The full tables, the per-instance figure and the 300 s reruns are in
`report/preliminary.tex`.
