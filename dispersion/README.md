# p-dispersion with distance constraints

The p-dispersion problem with distance constraints (pDD) selects p of n
candidate sites so that the smallest distance between any two selected
sites is as large as possible, while each pair of positions stays at least
a required distance apart (Ploskas, Stergiou and Tsouros, CP 2023). Iosif
et al. (ModRef 2025, CP 2026) found that the table model, which links each
pair of positions to its distance by a table of every site pair, is the
fastest CP model on small instances. From 400 sites on, however, it runs
out of memory. This experiment asks whether a minimum-distance blackbox
propagator avoids that cost in the same solver, with the same search. Peak
memory is the headline measure. A formulation that needs a tenth of the
memory is a result even at equal speed.

The short answer comes from 700 runs on 50 published instances (180 s
and a 10 GB cap per run): 600 imported from the showcase study and 100
new runs of Chuffed with the model's search.

- In Chuffed, Huub and CP-SAT, the table model runs out of memory on 30
  to 35 of the 50 instances (31 with the model's search and 30 with free
  search in Chuffed, 35 in Huub and 33 in CP-SAT). The pairwise blackbox
  never does. Where both solvers start, the table model needs at least 14
  times the memory of the blackbox in Chuffed and Huub and at least 6
  times in CP-SAT. These are lower bounds, since a memout counts as at
  least the cap. The blackbox finds a solution on 32 instances in Chuffed
  with either search, 32 in Huub and 27 in CP-SAT; the table model finds
  one on 2, 0 and 0.
- In Gecode, the table model's memory use was mostly an artefact of the
  FlatZinc parser, which copied the shared table into every constraint that
  named it. With Gecode 6.6.1, the table model runs out of memory on 34
  instances; with the parser fix of 6.6.2, on none. Its median solver peak
  drops to 418 MB, below the blackbox's 481 MB. The blackbox still finds a
  solution on 33 instances against 14, and a better one on 25 against 2.
- The table model's pair distances are domain variables, and table
  propagation punches a hole in their domains for every distance that does
  not occur. Finer distances mean more holes. With Gecode 6.6.2 on the five
  classes run at 0, 1 and 2 decimals, the table model finds a solution on
  6, 4 and 2 of 10 instances, and the blackbox on 6 at every precision. The
  blackbox only bounds the minimum distance, which is all branch and bound
  needs (Lagerkvist, ModRef 2026).
- Gecode's native minimum-distance propagator is better than both: it uses
  a median of 18 MB, finds a solution on 49 instances and is never worse
  than the blackbox. The blackbox is the way to get this reasoning into
  solvers that lack such a propagator.

None of the 700 runs proves an optimum within 180 s. Load on the machine
was high during the study's campaign (see [Limitations](#limitations)),
so the times and primal integrals are noisy; memory and memouts do not
depend on load. All numbers here are preliminary, as the final runs will
be on the SLURM cluster. [Differences from the study](#differences-from-the-study)
lists what changed in the port.

## Layout

```
models/            the base model and the four formulations of the minimum distance
blackboxes/        pdisp_bb.cpp, the blackbox library (built by install.sh)
instances/         generate.py and the small instances, published.py for the benchmark
bench.py           runs the benchmark (locally or on SLURM), or only the runs the study lacks
study.py           imports the study's runs and checks that they match this experiment
validate.py        the validator the collector runs on every solution
brute.py           an exact solver without a CP solver, for the small instances
analysis.py        builds the tables from the raw results only
crosscheck.py      runs every formulation and solver on the small instances through the campaign path
tests/             unit tests, the library against a restatement of its rule and data checks
report/            the preliminary report (preliminary.tex) and its generated data
```

## Models

Every model includes `models/pdispersion.mzn`: the data and its
validation, `site[i]` for each position, `min_distance` as the objective,
`all_different(site)` and, when every pair has the same requirement, an
ordering of the positions. Positions are labelled, as in Lagerkvist (ModRef
2026): `requirement[i, j]` belongs to positions i and j. The search is
`dom_w_deg` on the sites, smallest site first, then `min_distance` from its
largest value. The base model says nothing about how `min_distance` relates
to the sites; each formulation adds that link.

| Model | Formulation |
| --- | --- |
| `tuple` (`pdisp-tuple.mzn`) | a distance variable per pair of positions, linked to the two sites by one table of all n(n − 1) site pairs and their distances, shared by every pair; the requirement is a lower bound on the pair's variable and `min_distance` is the minimum of the pair variables |
| `native` (`pdisp-gecode.mzn`) | `gecode_minimum_distance`, the propagators of Lagerkvist (ModRef 2026) in Gecode 6.6 (Gecode only) |
| `bb` (`pdisp-bb.mzn`) | one blackbox over all positions |
| `bbpair` (`pdisp-bbpair.mzn`) | the same rule as one blackbox per pair of positions |

`tuple` is the table model M_tb of Iosif et al. (CP 2026), with one change:
all pairs share one table, and the requirement bounds the pair's distance
variable instead of filtering the table rows. Table propagation then
removes exactly the rows a filtered table would omit, and MiniZinc holds the
table once. Building a filtered table per pair took 47 s to compile at
n = 200 in the earlier p-dispersion project.

### The blackbox

`blackboxes/pdisp_bb.cpp` is a bounds propagator. A bounds propagator sees
only [lb, ub] of each variable, so `models/pdisp-assignment.mzn` gives each
position one boolean per site, channelled to `site[i]`, through which the
blackbox sees and removes sites. The rule is forward checking:

- for an assigned position i at site a and every other position j, every
  site b with distance[a, b] < max(requirement[i, j], lb(min_distance)) is
  removed from j;
- for that same a and j, `min_distance` is at most the largest distance
  from a to a site still possible for j that meets the requirement.

In `bbpair`, each pair gets its own blackbox, so the reason blueprint is
exact: a site removed from j is explained by the site of i and
lb(min_distance) alone. In `bb`, one blackbox explains every pruning by
every site, which Gecode can use (since it ignores reasons) but the
learning solvers cannot use well. `bb` therefore runs only in Gecode.

The distance matrix reaches the library by reference. `<instance>.bb.dzn`
names a binary copy of the matrix (`<instance>.dist`) by its absolute path,
and the model passes that path with a checksum computed in MiniZinc from the
model's own `distance` array. The library recomputes the checksum and aborts
on a checksum mismatch, a read error or an unexpected variable count. In
these models the blackbox is the only link between `min_distance` and the
sites, so a blackbox that silently propagated nothing would accept wrong
solutions. Passing the matrix as annotation text would put one copy into
every pair's annotation, n²p²/2 numbers in all.

### Choosing the baseline

Iosif et al. compare two CP models in Choco, OscaR, CP Optimizer and
CP-SAT: the element model M_el and the table model M_tb. On the small
classes, M_tb finds good solutions much faster with every solver. From 400
sites on, it runs out of memory in Choco, OscaR and CP-SAT. M_el scales
in memory but searches slowly. `tuple` is M_tb with the shared table, so
it is the stronger of their two models where it fits in memory. The search
is close to the `paper-afc` search of the ModRef 2026 paper, which was the
strongest there.

## Instances

`instances/published.py prepare` downloads the published benchmark of
Iosif, Ploskas, Stergiou and Tsouros (MIT licence, pinned commit) and
converts it, as their readers do, into `instances/published/` (about 550 MB,
not in git). The benchmark has 21 classes of ten instances: MDPLIB-based classes
(GKD, MDG-a and MDG-b, 100 to 2000 sites), grids up to 1000 sites and
the BINS case study (waste bins in Kozani, 500 to 2000 sites), with p from
5 to 150. [SOURCES.md](SOURCES.md) has the details and the conversion rule.

The run uses the first two instances of 15 classes with 150 to 2000 sites
at k = 0 decimals, the precision of the published experiments, which keep
only the integer part of each distance. On five of the classes with
real-valued distances (BINS with 500 and 2000 sites, MDG-b15, MDG-b40 and
GKD d1 with 500 sites), it adds k = 1 and 2. That gives 50 instances.

`instances/generate.py` writes the 12 small instances in
`instances/small/` (in git), with 12, 16 and 20 sites, Euclidean and
uniform distances and two seeds. They are for the cross-check.

## Configurations

A configuration is a solver with the model's search or with free search:

| Configuration | Solver | Search | Formulations |
| --- | --- | --- | --- |
| `gecode` | Gecode 6.6.2 | model | all four |
| `chuffed` | Chuffed 0.14.0 | model | tuple, bbpair |
| `chuffed-free` | Chuffed 0.14.0 | free | tuple, bbpair |
| `huub-free` | Huub with the blackbox proof of concept | free | tuple, bbpair |
| `cpsat` | CP-SAT with the blackbox proof of concept, one worker | model | tuple, bbpair |

Each run gets one thread, 180 s including compilation and a 10 GB memory
cap on the solver. The study's pilot also ran CP-SAT with free search. With the blackbox,
free search was much worse (a gap of 0.62 against 0.02 at n = 1600) and
used twice the memory; with the table model, both searches ran out of
memory. CP-SAT therefore runs the model's search.

The study also ran Gecode 6.6.1 on `tuple` and `bbpair`, which the analysis
keeps as `gecode-6.6.1` to measure the parser fix, an ablation that
`bench.py` does not repeat.

### Runs reused from the study

The study's `disp-pub` campaign ran this grid on the same machine, apart
from the Chuffed runs with the model's search. `study.py` imports those
runs. For every file a record names, it checks that the study's copy still
has the digest recorded at run time, that each model matches this
experiment's (apart from comments, layout, the order of includes and the
line naming the blackbox library) and that each instance file is identical.
It also checks that both `.bb.dzn` files name their own distance file, and
that the library was built after its source last changed. That source must
match the one this experiment's blackbox started from, apart from comments
and layout (`study.py` records its digest).

The study's `gs-*` configurations ran Gecode 6.6.1 with a local copy of the
parser change that became Gecode 6.6.2's shared array parameters. The parser
code is the same, so they are imported as `gecode`. The other 6.6.2 changes
(the unary resource and cumulative fixes, `fzn_regular_reif` and set
fixes) do not touch these models.

`bench.py gaps` runs the rest: Chuffed with the model's search on `tuple`
and `bbpair`, which completes the fixed- and free-search pair for Chuffed.
These runs used the same machine with the pinned stack, at a
load average of about 4 instead of the study's 51.

## Running

Set up the stack first (see the top-level README). `install.sh` builds the
blackbox library and writes `models/blackbox_libs.mzn`, which holds its
absolute path and is not in git.

```sh
uv run python dispersion/instances/published.py prepare     # download and convert; once per machine
uv run python dispersion/study.py                           # import the study's runs
uv run python dispersion/bench.py gaps --name prelim --jobs 4
uv run python dispersion/analysis.py --name prelim --report dispersion/report/data
cd dispersion/report && latexmk preliminary
```

`study.py --from <results directory>` reads the study's records from
another location. To run the whole preliminary grid instead, use `bench.py
all --name <name> --slurm`; add `--dry-run` to print what it would run. Raw
results go to `results/<name>/pub/<configuration>/`.

### The final grid

The final runs go to the SLURM cluster:

```sh
uv run python dispersion/bench.py final --name final --slurm
uv run python dispersion/analysis.py --name final --report dispersion/report/final
```

`final` runs the same `pub` run set on the same 50 instances, at 300 s per
run instead of 180 s, compilation included. Each configuration runs one
plain formulation and one blackbox, locked in `FINAL_MODELS` in `bench.py`
from the preliminary runs. The rule is fewest memouts, then lowest median
solver peak:

| Configuration | Plain | Blackbox | Reason |
| --- | --- | --- | --- |
| `gecode` | `tuple` | `bbpair` | `bb` ran out of memory on 13 instances, all while MiniZinc compiled it (median compiler peak 1.9 GB against 0.5 GB); `bbpair` on none. `bb` had the lower median solver peak, but the first criterion decides. |
| `chuffed`, `chuffed-free`, `huub-free`, `cpsat` | `tuple` | `bbpair` | the only formulations these solvers run; `bb` cannot explain its prunings precisely enough for learning |

`tuple` is the only plain MiniZinc formulation. Gecode also runs `native`,
which is not a plain baseline but the reference the reports compare the
blackbox against. The final grid drops `bb`, which existed only as a second
blackbox variant for Gecode. The parser ablation (Gecode 6.6.1) stays an
imported study result. The configurations are the preliminary ones, so
Huub runs only free search and CP-SAT only the model's search.

The analysis joins the study's imported runs whenever `study.py` has run on
the machine. A final run replaces the imported run of the same cell, but the
cells the final grid lacks (`bb` and `gecode-6.6.1`) still come from the
study, at 180 s, and count towards the best known objective. Analyse the
final runs where `study.py` has not run, or the tables will mix the two
limits.

## Analysis

`analysis.py` joins the new runs with the imported ones; where a run
appears in both, the new run takes precedence. Per run, it records:

- the solver's peak resident memory, with a memout counted as at least
  the cap (its recorded peak if that is higher). A
  run whose solver never started has no solver peak (MiniZinc was still
  compiling at the limit or, in the study, ran out of memory doing so);
- the final objective and its gap to the best objective any run found for
  the instance, with a gap of 1 for no solution;
- the primal integral, defined as that gap integrated over the time limit
  and divided by it, with a gap of 1 before the first solution.

It prints and, with `--report`, writes four tables: a summary per
configuration and formulation, the pairwise comparisons, the precision
sweep and the parser ablation. The pairwise table compares the table model
against the pairwise blackbox in each configuration (and, in Gecode, the
native propagator and `bb` against both), reporting the geometric mean of
the memory ratio over the instances where both solvers started.

## Correctness

`make -C dispersion check` runs all of the following:

- Tests of the library, built from source, against a Python restatement of
  its rule on 900 random bound vectors in both modes. A subprocess test
  checks that it aborts on a distance file whose checksum does not match
  the model's.
- The data checks: the small instances regenerate byte for byte, the
  published reader converts a synthetic file as the authors' readers do,
  the checksum matches the model's formula and `brute.py` agrees with
  exhaustive enumeration on 40 random instances.
- The validator checks, together with import and analysis checks on
  synthetic records: that the study's names map to this experiment's, that
  the fork artefact is corrected, that a run whose solver never started has
  no peak and that the gaps are exactly the missing Chuffed runs. They also check that
  the analysis flags a falling objective, a proved optimum that its
  solution does not reach and conflicting optima.
- `crosscheck.py`: the 12 small instances in every configuration with every
  formulation it runs, at 20 s each, through `bench.py` and the
  collector. Every solution must pass the validator, and every instance must
  have exactly one proved optimum, equal to `brute.py`'s and to the smallest
  distance of the proving run's own solution. On the pinned stack with
  Gecode 6.6.2, all runs agree.

`validate.py` checks every solution from the binary distance file and the
requirement JSON, without reading any MiniZinc: p distinct sites in range,
every requirement met and an objective no larger than the actual smallest
distance. The analysis adds the checks that need a whole run: objectives
never fall, a proved optimum equals the smallest distance of its solution
and no two runs prove different optima.

## Differences from the study

- The study ran MiniZinc 2.11.0 and Chuffed 0.14.0 from the MiniZinc IDE
  bundle. These are the releases that `software/` pins, built here from
  source.
- The study's runner polled the process tree every 0.5 s and capped the
  whole tree, MiniZinc included, at 10 GB. `common/wrapper.py` records the
  solver's exact peak with `wait4` and caps only the solver. The 13 `bb`
  memouts in Gecode happened while MiniZinc compiled (median compiler peak
  1.9 GB); a new run would not count them as memouts. The new runs do not
  measure the compiler.
- The study's polled peak can include the forked MiniZinc process while it
  starts the solver. `study.py` replaces such a peak with the trace maximum,
  as the study's own analysis did.
- The study's `disp-scale` campaign on generated instances is not
  imported. It was set up wrongly, and the campaign imported here is `disp-pub`
  on the published instances. Only the small generated instances remain,
  for the cross-check.
- The cross-check runs through `bench.py`, mzn-bench and the collector
  instead of the study's runner.

## Limitations

- **The study's machine was busy.** During `disp-pub`, the median load
  average before a run was 51 (8 to 405) on 10 cores. Times, solution
  counts and primal integrals are therefore noisy and may understate what
  each configuration finds in 180 s. Memory and memouts are not affected.
  The final runs will be on a quiet machine.
- **The element model is not run.** Iosif et al. report that M_el needs
  less memory than M_tb but searches slowly. It is the natural second plain
  baseline for the memory claim.
- **Compilation dominates the largest instances.** On 14 to 17 of the 50
  instances (those with 1000 and 2000 sites), neither `tuple` nor `bbpair`
  gets past MiniZinc's compiler in 180 s. The native model does, because it
  passes the matrix to one constraint.
- **No optimum is proved.** The quality comparison is between incumbents,
  through the final gap and the primal integral.
- **Huub runs only free search and CP-SAT only the model's search.** This
  matches the study, while Chuffed runs both. With the table model, either
  search finds a solution on 2 instances; with the blackbox, both find one
  on 32, but free search ends closer to the best known solution (median
  gap 0.04 against 0.13).

## Results

Preliminary results are in `report/preliminary.tex`.
