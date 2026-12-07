# Automatic LP relaxation

The LP-relaxation experiment (`../lp-relaxation/`) found that a blackbox
solving the LP relaxation at every node lets Chuffed and Huub prove knapsack
instances that their best plain models cannot. That blackbox needs its LP
written out by hand, one model at a time. MiniZinc already writes an LP for
any model: its linear library turns a model into a MIP for the MIP solvers
(Belov, Stuckey, Tack and Wallace, CP 2016). This experiment reuses that
library inside the compiler. With `--lp-relax`, the compiler compiles the
model a second time with the linear library, extracts the LP relaxation of
the result, and adds one propagator over the original model's variables that
solves that LP with HiGHS. Nothing in the model has to change.

The questions are where this works at all, what it costs, and on which
problems it pays. The second half of this file is a sweep of the MiniZinc
Challenge archive that answers them problem by problem: which problems the LP
relaxation helps, which it leaves alone, and which it harms or breaks.

## How it works

The compiler pass lives in `../software/minizinc/lib/lp_relax.cpp`, with an
overview in `include/minizinc/lp_relax.hh` next to it. The propagator is
`liblp_relax` (`../software/lp-relax/README.md`).

1. **Side compilation.** The model is compiled in a separate environment
   with the linear library. While it flattens, the pass records which flat
   variable each top-level integer and Boolean variable of the model became.
   The side compilation has its own budgets: past 30 s of wall time, or past
   twice the column and nonzero limits in flat items, it stops and the LP is
   not added.
2. **Extraction.** The linear FlatZinc gives the rows (`int_lin_*`,
   `float_lin_*`, and the binary comparisons and `bool_eq`), the column bounds
   and kinds, and the objective. A float row whose coefficients become
   integers after scaling by a power of two up to 2^40 is scaled; any other
   float row is dropped, as are constraints the extraction does not know.
   Dropping a row only weakens the relaxation.
3. **Links.** A CP variable and an LP column are linked when they are the same
   top-level declaration (by name, and by position for an array element) in
   the two compilations. Only top-level variables are linked; the linear
   library's auxiliary variables stay internal LP columns.
4. **Injection.** The ordinary compilation for the target solver runs
   unchanged. Once its top-level items are flattened and its output model is
   built, one call `mzn_lp_relaxation(...)` adds the propagator over the
   objective and the linked variables, with the LP as strings.

The LP is sound for every subproblem because the linear library's model has
the same integer solutions as the original (projected on the original
variables), and a link only ever ties a variable to its own column.

### The CP model does not change

The comparison is one solver with the propagator against the same solver
without it, so the CP model has to be the plain one plus the propagator. A
link would break that for a variable that the plain compilation removes: the
link uses the variable, so it stays in the CP model with its definition. The
pass therefore skips a link when the CP model mentions the variable only in
the constraints that define it and the variable is not an output. It follows
aliases (`x = y`) to the variable that carries the uses.

A Boolean whose definition MiniZinc defers (a top-level `var bool: b = ...`)
is skipped too when nothing mentions it, since the output model computes it.
Linking it would flatten its definition into the CP model. A skip costs at
most a link. The LP keeps the variable as an internal column, with its rows
and static bounds. Two cases lose a link that would have been harmless: a
deferred Boolean whose definition common subexpression elimination already
shares with a constraint (project-planning), and a variable whose declared
domain is tighter than its definition, which the plain compilation keeps
(ship-schedule).

The challenge inventory (below) checks the rule on every instance. It
compares the plain FlatZinc with the FlatZinc compiled with `--lp-relax`,
and reports any difference beyond the propagator, its array of columns, and a
`bool2int` view for each linked Boolean.

### Controls

On the command line:

| Flag | Effect |
| --- | --- |
| `--lp-relax` | add the LP relaxation |
| `--no-lp-relax` | do not, even if the solve item asks for it |
| `--lp-relax-options <opts>` | options as below, applied after the annotation's |
| `--lp-relax-verbose` | summarise the side compilation, and list the skipped links |
| `--lp-relax-dump <file>` | write the extracted LP as JSON |
| `--lp-relax-library <file>` | use another propagator library |

In the model (`std/stdlib/stdlib_lp_relax.mzn`), the solve annotation
`lp_relax` or `lp_relax("opts")` enables the relaxation. On constraints,
`lp_include` and `lp_exclude` put a constraint in or leave it out, and
`lp_link` marks a variable to link under `link=annotated`. Without the
relaxation every annotation has no effect.

| Option | Meaning |
| --- | --- |
| `default=include` (default) or `default=exclude` | every constraint in the LP unless `lp_exclude`, or only those marked `lp_include` |
| `link=all` (default) or `link=annotated` | link every top-level integer and Boolean variable, or only those marked `lp_link` |
| `link-unused` | also link variables that the CP model uses only to define them; a diagnostic, since it changes the CP model |
| `max-columns=n`, `max-nonzeros=n` | size limits of the LP (20000 and 400000); past them the LP is not added |
| `max-side-time=s` | wall-time budget of the side compilation (30 s; 0 for none) |
| `max-rcf-links=n` | with more links, the propagator bounds only the objective (1000) |
| `relax` or `relax-library=dir` | compile the LP with a relaxation library first in the search path (below): `relax` for the one installed with the standard library, `relax-library=dir` for another |
| `include-calls=f+g`, `exclude-calls=f+g` | keep only (or drop) rows produced through a call to any of the named predicates or functions in the model or a library; the objective's rows always stay. For ablations, `exclude-calls=cumulative` drops the rows from every cumulative |
| `attribute` | record in the dump the MiniZinc path behind every row and auxiliary column (for `parts.py`; slows the side compilation) |
| anything else | passed to the propagator: `rcf` or `bound`, `warm` or `cold`, `adapt[=k]`, ... |

The compiler reports what happened in `%%%mzn-stat` lines: `lpRelaxStatus`
(`added`, `too-large`, `empty`, `unsupported`, `unsat`, `infeasible` or
`no-links`), the LP's size, the links made and the links skipped as unused.

## Correctness

`make check` (or `make lp-auto-check` from the root) runs the tests in
`tests/`:

- `test_compiler.py` covers the pass. Each model in `tests/models/` holds
  one linking case: an alias, an output-only variable, a variable that only
  the search uses, and deferred Booleans. On every solver, the links made and
  skipped must match the case, and the CP model must be the plain one plus the
  propagator. Each case catches a compiler built with that rule removed. The
  tests also cover the triggers and their precedence, a malformed option, and
  that the automatic LP restricted to the hand-written LP's rows reproduces
  `../lp-relaxation`'s runs node for node on Chuffed and Gecode. With
  `MZN_REFERENCE` set to an unmodified compiler, they also check that without
  `--lp-relax` the compiler writes exactly what the unmodified one writes.
- `test_models.py` checks the annotated copies in `models/` against their
  originals in `../lp-relaxation/models/` and
  `../planning-scheduling/models/`. Without `--lp-relax` a copy compiles to
  its original's FlatZinc and output model. With it, every solver proves the
  original's optimum.
- `test_families.py` covers the family harness below: each run's model key
  is recovered from its row, the plain rows are the source experiments' own,
  and the automatic keys differ only in their flags.
- `test_harness.py` covers the challenge harness: instance selection,
  solution encoding, verdicts and the structure check.

## The model families

Two experiments already have an LP blackbox written by hand:
`../lp-relaxation` (multidimensional knapsack and generalised assignment, on
the OR-Library and Chu and Beasley instances) and `../planning-scheduling`
(Hooker's planning and scheduling instances). On their problems the
automatic LP can be held against three baselines: the plain model, the
strongest plain model (the plain model with the root cut), and the LP written
by hand. `bench.py` runs them on the same instances, with these model keys:

| Key | Model | Compared with |
| --- | --- | --- |
| `plain` | the source experiment's plain model | |
| `rootcut` | the plain model with the root cut | |
| `hand` | the hand-written LP blackbox, without the root cut | |
| `auto` | the annotated copy in `models/`, with `--lp-relax` | `plain`, `rootcut`, `hand` |
| `autoadapt` | `auto` with the propagator's adaptive back-off | `auto` |
| `matched` | the copy with `--lp-relax` and `default=exclude` | `hand` |
| `relax`, `relaxadapt` | `auto` and `autoadapt` with the relaxation library (below) | `auto`, `relax` |

The source experiment's own `bench.py` builds the rows of `plain`, `rootcut`
and `hand`, with its search data, seed and settings, so those runs are the
same runs as there. `auto` against `plain` changes only the LP, since the
copy compiles to the original's FlatZinc without the flag. `matched` has the
rows the copy marks `lp_include`, which are those of the hand-written LP, so
against `hand` it shows what the automatic path costs for the same LP: the
side compilation, and the propagator in place of the hand-written one.

`analysis.py` checks every solution with the source experiment's validator
and every proved optimum against the published one, and reports the pairs
above, the best plain key against the best automatic one, the compile cost
and the LP's cost per call.

### The final grid

`bench.py --final` runs only the automatic side, at 300 s. The plain model
with the root cut and the hand-written LP are already in the final grids of
`../lp-relaxation` and `../planning-scheduling`, and `analysis.py --import`
reads those runs instead of repeating them. The lp-relaxation final grid
includes the hand-written LP with the root cut (the key `handcut` here), so
`hand` (the reference for `matched`) runs in this grid too. `FINAL_*` in
`bench.py` fixes the grid:

- Settings: Gecode, and Chuffed and Huub with free search. In the
  preliminary runs, free search proved at least as many instances as fixed
  search under every key.
- Keys: `autoadapt`, `matched` and `hand` on lp-relaxation, and
  `relaxadapt` and `matched` on planning and scheduling. `autoadapt` takes
  0.12 to 0.16 of `auto`'s solve time on GAP types A to D, and is within
  7 % of it on the knapsack instances. On planning and scheduling, the
  relaxation library cuts the LP from 20,500 rows to 187 with the same root
  bound.
- Instances: twelve from lp-relaxation's final grid (`mknap1-07`, `weing8`,
  `weish30`, `pb7`, `cb1-01`, `cb5-11`, `cb9-21`, `gap1-1`, `gap8-1`,
  `gap12-1`, `gapa-1`, `gapd-1`) and six from planning and scheduling's main
  set (`c24j3m1`, `de24j3m1`, `df26j3m1`, `e35j7m1`, `e40j8m1`,
  `e50j10m1`). Both sets range from easy to out of reach at 300 s.

That is 144 runs, or at most 12 CPU-hours.

## The challenge sweep

`challenge/` runs the MiniZinc Challenge archive
(`https://github.com/MiniZinc/mzn-challenge`, at a pinned commit; Stuckey,
Feydy, Schutt, Tack and Fischer, AI Magazine 35(2), 2014) through four steps.
Each problem carries its own licence, so the archive is fetched into
`challenge/corpus/`, which git ignores; `corpus.py list` gives each
instance with its problem's licence file.

1. `inventory.py` compiles every instance for every solver, plain and with
   `--lp-relax`, and solves nothing. It records whether the LP was added (or
   why not), its size, the compile times and peak memory, and whether the CP
   model changed. The 2008–2010 models written in MiniZinc 1.x syntax compile with
   `compat.mzn`, which supplies what MiniZinc 2 dropped.
2. `bench.py` runs the instances whose LP was added, through mzn-bench,
   locally or with `--slurm`. An instance that appears in several years runs
   once, under its first year. Each solver setting runs three configurations
   that differ only in the LP: none, the LP on every call, and the LP with
   the propagator's adaptive back-off (`adapt`). The default settings are
   Gecode, Chuffed and Huub, the last two with fixed and free search. CP-SAT
   has an LP relaxation of its own, so it gets spot checks
   (`--settings cpsat cpsat-free`) instead. The time limit includes
   compilation, so the LP pays for its side compilation.
3. `validate.py` checks every solution by solving the original model with
   the solution's values fixed, with plain Gecode and no LP.
4. `analysis.py` reads only the raw results. It pairs each LP run with the
   plain run of the same instance and setting, and gives each pair a verdict
   (issue, win, loss or tie). It then classes each problem as issue, n/a,
   gain, neutral, mixed or harm. Its docstring defines each.

Every record carries an identifier of the compiler build (the binary and its
standard library). The inventory redoes records from another build, and the
bench and the analysis refuse to mix builds.

The sweep is a screen, not the paper's comparison. Its baseline is the
challenge model as submitted, with that model's search, not the strongest
model we can write. Problems that gain or are harmed are the candidates for
a full comparison with a strong baseline, and are rerun at full length on
SLURM.

## Which parts of a model the LP needs

The linear library is written for MIP solvers, so it states every
constraint exactly. A cumulative becomes a time-indexed decomposition or,
past a size limit, a task decomposition of big-M rows; a lexicographic order
becomes a chain of big-M rows; diffn becomes a disjunction per pair of
rectangles. The propagator needs much less. Its LP only has to be a
relaxation, so any row can be dropped or replaced by a weaker implied row
without losing a solution. The question is which rows move the bound.

### Measuring parts

`parts.py` answers that for one LP. With the compiler's `attribute` option,
the dump carries the MiniZinc path behind every row, and the tool groups the
rows into parts by two names. The construct is the innermost call in the
model's own files: a global, an element (an array access with a variable
index), or `linear` for a constraint the model states linearly. The route is
the first predicate in the linear library on the way down, which says how
that construct was linearised. Rows from the linear library's domain encoding
go to the construct of the encoded variable. For each part, the tool solves
the root LP with HiGHS three times: with every part, without the part, and
with the part alone plus the objective's rows. It also counts the part's
big-M rows.

`challenge/parts_sweep.py` runs `parts.py` on one instance per challenge
problem whose LP the inventory added for Gecode, taking the instance of
median LP size from the problem's first year. A challenge instance has no
published optimum, so a part's contribution is its share of the LP's gain
(the bound with every part minus the bound from the objective's rows alone).
Of the 182 problems, 104 have a gain above zero. Across those,
`parts_sweep.py summary` gives these numbers for the recurring parts:

| Construct / route | Problems | Median share of rows | Problems losing >10 % of the gain without it | Problems where it contributes under 1 % either way |
| --- | --- | --- | --- | --- |
| linear constraints, stated directly | 94 | 4.7 % | 65 | 23 |
| element, `array_var_int_element` | 36 | 19.3 % | 19 | 17 |
| alldifferent, `eq_encode` | 8 | 2.1 % | 5 | 1 |
| all_different, `eq_encode` | 8 | 0.8 % | 3 | 5 |
| circuit, `forall` (the MTZ rows) | 9 | 13.6 % | 2 | 6 |
| cumulative, `cumulative_time_decomp` | 8 | 12.7 % | 1 | 7 |
| cumulative, `cumulative_task_decomp` | 6 | 85.9 % | 0 | 6 |
| lex_lesseq, `fzn_lex_lesseq_int__MIP` | 6 | 36.4 % | 0 | 6 |
| value_precede_chain | 5 | 7.9 % | 0 | 5 |
| diffn | 4 | 17.0 % | 0 | 4 |

The bound comes from the model's linear constraints and from the element
and alldifferent encodings. The task decomposition of cumulative, the
lexicographic orders and diffn take most of the rows in the problems that
use them, and none of them moved the bound anywhere. The time-indexed
decomposition and circuit's MTZ rows are mostly dead weight too, but not
always. The time-indexed rows carry all of racp's gain, and the MTZ rows
carry 58 % of vrplc's and 18 % of is's.

### What CP-SAT puts in its LP

CP-SAT solves an LP relaxation inside its search, and its developers made
the same trade-off by hand
(`../software/or-tools/ortools/sat/linear_relaxation.cc`). At its default
`linearization_level` of 1, it states the linear constraints, merges
at-most-one and exactly-one constraints into cliques, adds the equality
encodings of its integer variables, and for globals adds only compact implied
rows. alldifferent gets a sum row when it is a permutation, circuit its degree
rows, cumulative and no-overlap one energy row when the energies are not all
fixed, no_overlap_2d an area row, and lin_max the lower side. Big-M rows for
enforced constraints, clauses, and the cut generators come only at level 2.
The sweep agrees with most of these choices. CP-SAT states no time-indexed
or task decomposition, no lexicographic order and no pairwise diffn, and
the sweep would leave them out too. It disagrees on the time-indexed and MTZ rows
of racp, vrplc and is, which contribute to the bound but are absent from
CP-SAT's level-1 relaxation.

### The relaxation library

`../software/minizinc/share/minizinc/lp_relax/` implements these choices for
the side compilation. With `--lp-relax-options relax`, it comes before the
linear library in the search path, so its definitions win; every other
constraint keeps the linear library's definition.

- cumulative (including optional tasks) and disjunctive get energy rows
  (`lp_relax_energy.mzn`). For a window [a, c) between a task's earliest
  start a and a task's latest end c, the tasks that must run inside it use
  at most capacity × (c − a) of energy. The windows come from the static
  bounds; past 400 windows, only the one spanning every task is kept. As in
  CP-SAT, a resource whose energies and capacity are all fixed gets no row.
  A task's energy is exact when at most one of its presence, duration and
  demand is variable, and a lower bound otherwise.
- When durations and demands are fixed, cumulative also keeps its
  time-indexed decomposition if it fits within the linear library's size
  limit. It never gets the task decomposition. Disjunctive keeps its
  pairwise disjunctions.
- The lexicographic orders and diffn get no rows, except that a lex chain
  over an orbitope keeps its set-partitioning or set-packing rows.
- circuit and the precedence constraints keep the linear library's rows.
  Dropping value_precede_chain and seq_precede_chain as well cost a fraction
  of a unit of bound in five problems, so they stay.

A row that cuts off a solution changes the solution count, so
`tests/models/energy.mzn` is a small resource problem whose solutions the
tests count with and without the LP. It covers cumulative, optional
cumulative and disjunctive on Chuffed and Gecode.

On the sweep's instances (`parts_sweep.py compare`), adding the relaxation
library leaves the root bound unchanged in every problem except racp. There
it rises from 418.6 to 435, because racp's capacity is a variable and the
energy rows bound it better than the time-indexed ones. Without the
library, perfect_square's LP had 1500 diffn rows that added no bound; with
it, the LP is empty, so no propagator is added. Where scheduling and packing
globals dominate, the LP gets much smaller:

| Problem | Rows without | Rows with |
| --- | --- | --- |
| carpet-cutting | 15309 | 175 |
| test-scheduling | 21490 | 497 |
| fjsp | 7098 | 79 |
| rcpsp | 13626 | 250 |
| mspsp | 19179 | 1082 |

Smaller LPs also fit under the size limits. The inventory found 109
problems whose LP was too large for Gecode. On one instance of each, with
the side compilation given 120 s, 11 get an LP with the relaxation library
that got none without it: accap, cargo, carpet-cutting, cyclic-rcpsp, fjsp,
largescheduling, rcpsp, rcpsp-wet, rcpsp_max, smelt and test-scheduling.
The inventory enables the library via `inventory.py run --lp-options relax`,
and the bench via the `relax` and `relaxadapt` variants.

## Results

Everything here is preliminary: local runs at 60 s on a shared, heavily
loaded machine, some on an earlier build of the compiler. These runs
determined the final grid's keys; the paper's numbers come from the final
grid on SLURM.

On the model families, the automatic LP pays for its generality. Its
propagator takes 17 to 53 ms per call compared with 0.12 to 0.22 ms for the
hand-written propagator, because the extracted LP is far larger. On planning
and scheduling, `auto` proves 1 of 8 main instances in each setting with
learning, against 6 for `hand` and 6 for `matched`; Gecode proves none with
`auto`. Because `matched` proves as many instances as `hand`, the cost lies
in the size of the LP, not in the automatic path. The relaxation library
narrows the gap: `relaxadapt` proves 4 of the 8 with Chuffed and 3 with Huub,
both with free search, and Gecode still proves none.

The challenge sweep is still running. This section will hold the
inventory's counts and each setting's problem classes.

## Layout

```
models/            annotated copies of the lp-relaxation and planning-scheduling models
bench.py           the model families: plain, root cut, hand-written and automatic LP
analysis.py        their analysis
parts.py           which parts of a model make up its LP, and what each contributes to the bound
results/           raw results of bench.py (not in git)
challenge/         corpus.py, inventory.py, bench.py, validate.py, analysis.py, compat.mzn,
                   parts_sweep.py
challenge/results/ raw results and analysis of the sweep (not in git)
tests/             compiler, model and harness tests; models/ and data/ hold their inputs
```

## Running

```sh
source ./env.sh                       # the pinned stack, from software/install.sh
uv run python lp-relaxation/instances/published.py prepare
uv run python planning-scheduling/instances/hooker.py prepare
uv run python lp-auto/bench.py --name prelim --time-limit 60 --jobs 4
uv run python lp-auto/analysis.py --name prelim
```

The final grid, after the source experiments' final grids (named `final`):

```sh
uv run python lp-auto/bench.py --final --name final-auto --slurm
uv run python lp-auto/analysis.py --name final-auto --import final --report lp-auto/report/final
```

The sweep:

```sh
uv run python lp-auto/challenge/corpus.py fetch
uv run python lp-auto/challenge/inventory.py run --name all --jobs 4
uv run python lp-auto/challenge/inventory.py summary --name all
uv run python lp-auto/challenge/bench.py --name screen --inventory all \
    --per-problem 2 --time-limit 60 --jobs 6
uv run python lp-auto/challenge/validate.py prefetch --name screen --jobs 8
uv run python lp-auto/challenge/analysis.py --name screen --inventory all
```

The parts of each problem's LP, and the relaxation library against the
linear library alone:

```sh
uv run python lp-auto/challenge/parts_sweep.py run --name parts --inventory all --jobs 2
uv run python lp-auto/challenge/parts_sweep.py run --name parts-relax --inventory all \
    --jobs 2 --options relax
uv run python lp-auto/challenge/parts_sweep.py summary --name parts
uv run python lp-auto/challenge/parts_sweep.py compare --name parts --against parts-relax
uv run python lp-auto/challenge/inventory.py run --name relax --lp-options relax --jobs 4
uv run python lp-auto/challenge/bench.py --name screen-relax --inventory relax \
    --variants relax relaxadapt --per-problem 2 --time-limit 60 --jobs 6
```

Run solvers single-threaded and under `nice` while developing; the harness
does both. Timings taken while other work shares the machine are noise, so
treat local numbers as guidance and take final ones from SLURM.
