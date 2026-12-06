# LP relaxation as a propagator

Cost-based filtering (Focacci, Lodi and Milano, CP 1999) uses a relaxation
of the problem to bound the objective and to remove values whose reduced
cost proves them worse than the incumbent. This experiment asks whether one
generic blackbox that solves the LP relaxation with HiGHS at every node pays
for itself in Gecode, Chuffed, Huub and CP-SAT. Each solver is compared
only with itself, against the strongest plain model I could write for it,
which includes the root LP's reduced-cost fixing as a plain linear
constraint. The problems are the multidimensional knapsack and generalised
assignment problems, on OR-Library instances.

The preliminary answer, from 1120 local runs at a 15 s limit
(the 30 Chu and Beasley instances with 100 items and 5 rows plus gap9 to
gap12), is that it depends on the solver and on the cost of compiling the
blackbox:

- On the knapsack instances, the LP decides what the learning solvers
  prove. With the models' search, Chuffed proves 28 instances with the
  blackbox against 12 with the best plain model; with free search, 26
  against 15. Huub with free search proves 25 against 2. On cb1-11, Chuffed
  takes 458007 nodes and 8.8 s with the root cut and 7072 nodes and 1.7 s
  with the LP, the same node counts as in the prototype.
- Gecode proves 28 against 27, with 48 times fewer nodes, but is slower
  on 19 of the 27 instances both prove, since the root cut already prunes
  well and each LP call costs about 68 µs.
- CP-SAT, which has its own LP relaxation, proves 27 knapsack instances
  plain and 12 with the blackbox, and all 20 GAP instances plain against 14.
- On GAP at 15 s, the blackbox models spend a median 4.3 s compiling their
  reason blueprint, against 0.15 s for the plain models. The blackbox
  still cuts nodes or failures by a factor of 4 to 15 in Gecode, Chuffed
  and Huub, and Chuffed proves 8 against 6, but every solver is slower in
  wall time. The 300 s runs will show whether this holds once compilation
  is a smaller share of the limit.
- Reduced-cost fixing is what pays. Without it, the blackbox needs two to
  three times as many nodes. The warm start cuts simplex iterations (5.5 against 8.4
  per call on the knapsack, 20 against 36 on GAP under Gecode) but changes
  no node count on the knapsack and saves only 4 to 8% of the wall time.

Every number here is preliminary. The final numbers will come from the
final grid on SLURM at 300 s.

## Layout

```
models/            mkp.mzn and gap.mzn (plain), mkp-lp.mzn and gap-lp.mzn (add the blackbox),
                   lp_bb.mzn (the generic predicate) and variants/ (switches as data files)
blackboxes/        lp_core.hpp and lp_bb.cpp, the blackbox library (built by install.sh)
instances/         published.py (download, checksums, conversion, root duals), optima.py,
                   root_duals.csv and the committed small instances
lpsolve.py         the pinned HiGHS through its C API, for the root duals and the MIP references
lpstats.py         the switch for the blackbox's call counters and the parser of their line
bench.py           runs the grid, locally or on SLURM
validate.py        the validator the collector runs on every solution
crosscheck.py      every configuration and model on the small instances, against the optima
analysis.py        builds the tables from the raw results only
tests/             the blackbox's brute-force test and mutants, data, validator and harness tests
report/            the preliminary report (preliminary.tex) and its generated data
SOURCES.md         where every instance and every published optimum comes from
```

## The blackbox

`lp_relaxation(z, x, maximise, c, row_sense, b, A, rcf, start)` in
`models/lp_bb.mzn` states nothing new. The model must already make z = c·x
and impose the rows A x (≤, ≥ or =) b. The propagator reads the current
bounds of z and of the columns x, solves the LP relaxation over those bounds
with HiGHS 1.16.1 and

- fails when the LP is infeasible, or when its bound is worse than the
  incumbent bound of z;
- caps z by the LP bound;
- with reduced-cost fixing (`rcf`), tightens each column against the
  incumbent bound of z.

Internally the library always maximises. For a minimisation it negates c
and z, so the incumbent bound it works with is zlo = −ub(z), and a cap on
the negated objective becomes a lower bound lb(z) = −cap. The failure test
is cap < zlo in both senses. For a maximisation that reads
⌊LP⌋ < lb(z); for a minimisation, ⌈LP⌉ > ub(z). The cap is rounded towards
feasibility of the integer objective: down when maximising (ub(z) ≤ ⌊LP⌋)
and up when minimising (lb(z) ≥ ⌈LP⌉).

No bound comes from floating point. HiGHS returns duals y; the library
rounds them to Y = round(y·2^k) with the sign each row allows and computes,
in exact 128-bit integers,

- the scaled reduced costs D_j = 2^k c_j − Σ_i a_ij Y_i;
- the safe bound B = Σ_i Y_i b_i + Σ_j max(D_j lb_j, D_j ub_j), so that
  2^k c·x ≤ B for every x in the box that satisfies the rows, whatever y
  was (Neumaier and Shcherbina 2004);
- the cap ⌊B / 2^k⌋;
- for each column with D_j ≠ 0, the largest move from its best bound that
  keeps the bound at least zlo, ⌊(B − 2^k zlo) / |D_j|⌋.

A poor y can only weaken these bounds. Infeasibility counts only with a
Farkas ray that the library checks exactly, trying both signs. When neither
check succeeds, the call changes nothing (`skips` in the counters).

Calls are pure: the output depends only on the input bounds. The library
keeps one HiGHS object per blackbox, clears its solver state before each
call (`reuse`) and starts either from scratch (`cold`) or from the basis of
the root LP, which `fzn_init` computes once from the declared bounds
(`warm`). The unit test checks that a reused object and a fresh one give the
same output. New bounds are only ever tightenings of the input bounds, so
every output lies within the model's domains, which are kept within 32 bits
for Chuffed.

With `LP_BB_STATS=1` in the environment, the library writes one line at
exit: `lp_bb calls= lp_solves= iterations= failures= farkas= tightened=
fixings= skips= lp_s= call_s=`. `bench.py` sets it in each generated solver
shim, and `lpstats.py` parses the line for the collector.

### The dense reason blueprint

An LP bound depends on every column, and the blueprint says so. The cap on
z cites both bounds of every column. With `rcf`, each column bound also
cites every column bound and the incumbent bound of z: about 4n² entries
for n columns. Chuffed, Huub and CP-SAT therefore explain each change by
the current bounds of all columns. Gecode wakes the propagator on any
column bound change.

The blueprint is also what limits the grid. Compiling the blackbox models
with Gecode on this laptop (wall time and MiniZinc's peak memory):

| Instance | Columns | Compile (s) | Peak memory (GB) | FlatZinc (MB) |
| --- | ---: | ---: | ---: | ---: |
| cb1-01 | 100 | 2.1 | 0.05 | 0.2 |
| cb2-01 | 250 | 8.7 | 0.18 | 2.1 |
| cb3-01 | 500 | 33.8 | 0.67 | 6.1 |
| gapa-1 | 500 | 25.7 | 0.50 | 6.1 |
| gap12-1 | 600 | 12.3 | 0.68 | 9.1 |
| gapa-3 | 1000 | 74.0 | 1.92 | 23 |

The cost grows with n², so the 2000- and 4000-column GAP instances would
need about 5 and 20 minutes to compile. `bench.py` therefore leaves out the
instances with more than 1000 columns (`MAX_COLUMNS`): gapa-4 to -6, gapb-4
to -6, gapc-4 to -6 and gapd-4 to -6, which are 10x200, 20x100 and 20x200.
It prints them on every run. The 300 s limit of the final grid includes
compilation, so at 1000 columns the blackbox models start 70 s behind.

## Models

Each problem has a plain model and an add-on. The add-on is given as a
second model file (`mkp.mzn:mkp-lp.mzn`), so the blackbox model runs the
plain model's constraints and search annotations unchanged. Switches are
optional parameters set by data files in `models/variants/`:
`rootcut.dzn` (`root_cut = true`), `bound.dzn` (`fixing = false`) and
`cold.dzn` (`basis = "cold"`).

### Multidimensional knapsack (`mkp.mzn`, `mkp-lp.mzn`)

0/1 variables `take`, one capacity row per dimension and the objective
`total_profit`, maximised. On top of that:

- dominance: if item i is no heavier than item j in every dimension and no
  less profitable (ties broken by index), taking j implies taking i;
- a cardinality bound on the number of items taken;
- the root cut (with `rootcut`): the root LP duals Y, scaled by a power of
  two S and kept in `instances/root_duals.csv`, give the implied constraint
  S·z − Σ_j D_j x_j ≤ Y·b, with D the scaled reduced costs. It holds for
  every feasible point by the argument of the safe bound. Bounds
  propagation on it is reduced-cost fixing with the root duals, done by the
  solver's own linear propagator;
- search: items in Senju and Toyoda's pseudo-utility order, largest first,
  taking each item first.

The blackbox gets the same rows, the profits as c and `take` as columns.

### Generalised assignment (`gap.mzn`, `gap-max.mzn`, `gap-min.mzn`, `gap-lp.mzn`)

`agent[j]` for each job, the 0/1 matrix `assign[i, j] = (agent[j] = i)`,
capacity rows over `assign` and the total value, maximised for gap1 to
gap12 and minimised for gapa to gapd. `gap-max.mzn` and `gap-min.mzn` add
the solve item to the shared `gap.mzn`. On top of that:

- an agent is allowed for a job only if the job fits in its capacity;
- the objective is also stated per job, as the best value of the job minus
  an `element` loss for its agent (the element objective);
- the root cut, as for the knapsack, for the problem as a maximisation;
- search: the job whose two best remaining agents differ most in value
  (`max_regret` on the losses), best agent first.

The LP has one column per `assign[i, j]`, an equality row per job and a
capacity row per agent.

### Choosing the baseline

The knapsack model is the prototype's, unchanged, so its variant study
carries over (5 s per run; `results/variants-mkp.jsonl` in the prototype):

- Search. Pseudo-utility order beat input order and `dom_w_deg` on 4 of 5
  instances; on mknap1-07, Gecode reached 16524 in 5 s against 14252 with
  input order. The exception is pb2, which input order and `dom_w_deg`
  prove while pseudo-utility order does not.
- Dominance. On weish10, Gecode needs 41383 nodes with it and 309893
  without. Kept.
- Cardinality. Identical node counts with and without. Kept, since it is
  harmless.
- Root cut. mknap1-07 under Gecode goes from no proof in 5 s (3.5 million
  nodes) to a proof in 0.13 s (94072 nodes). For CP-SAT it was neutral or
  slightly worse.

For GAP the prototype found (`results/variants-gap.jsonl`):

- Search. Regret search won under Gecode on gap1-2 (14501 nodes against
  77653 with input order) and gap5-1 (7561 against 10691), lost on gap2-1
  (151499 against 35969) and found a worse solution on gap4-1 in 5 s. A
  close call, decided by the proved instances. Chuffed gives identical
  node counts with regret and input order.
- Element objective. Without it, no run proved gap2-1 or gap5-1. Kept.
- Root cut. gap4-1 under Gecode goes from no proof to 3.3 s, and under
  Chuffed with free search from 1.3 s to 0.14 s. CP-SAT was again better
  without it.

The minimisation sets are new here, so I reran the search choice on them
with Gecode and a 10 s limit. On gapa-1, regret search with the root cut
proves the optimum 1698 in 104 nodes, regret without it in 178 and input
order in 483 and 3592; `dom_w_deg` proves nothing either way. On gapb-1, no
variant finds a solution in 10 s.

Rather than fix one baseline per solver from these short runs, the
preliminary grid ran both plain models (`plain` and `rootcut`) and both
blackbox models (`lp-noroot` and `lp`) in every configuration. The
analysis picks the best plain and the best blackbox model per solver and
family, by instances solved and then mean PAR2 (a solved run's time, twice
the limit for any other run), and also reports the like-for-like pairs.
The final grid runs only the winners (see below).

## Instances

All from J. E. Beasley's OR-Library, under its MIT licence. `SOURCES.md`
has the URLs, the papers and the sources of the optima.
`instances/published.py prepare` downloads the 28 files, checks their
SHA-256 sums and converts 409 instances. Of these, 198 have a proved
optimum.

| Family | Sets | Instances | Size | Optimum |
| --- | --- | ---: | --- | --- |
| `mknap` | mknap1, mknap2 | 55 | 6 to 105 items, 2 to 30 rows | all, from the files |
| `cb` | cb1 to cb9 | 270 | 100, 250, 500 items; 5, 10, 30 rows | cb1 and cb4 |
| `gap` | gap1 to gap12 | 60 | 5 to 10 agents, 15 to 60 jobs | all, from `gapinfo.html` |
| `gapad` | gapa to gapd | 24 | 5 to 20 agents, 100 or 200 jobs | 23 (gapd-6 is open) |

The cb7 values that a GitHub table attributes to CORAL (Mansini and
Speranza 2012) are kept as best known values only, since I could not check
them against CORAL's own table. Each `.dzn` carries `known_optimum` (0 when
there is none), `best_known` and the root duals. The 11 small instances
(mknap1-01 to -05, weing1, pb5, gap1-1, -3, -5 and gap5-2) are in git.

## Configurations

| Model key | Models | Data | Blackbox |
| --- | --- | --- | --- |
| `plain` | plain | | |
| `rootcut` | plain | `rootcut.dzn` | |
| `lp-noroot` | plain + add-on | | rcf, warm |
| `lp` | plain + add-on | `rootcut.dzn` | rcf, warm |
| `lp-bound` | plain + add-on | `rootcut.dzn`, `bound.dzn` | bound only, warm |
| `lp-cold` | plain + add-on | `rootcut.dzn`, `cold.dzn` | rcf, cold |

The configurations are `gecode`, `chuffed`, `huub` and `cpsat` with the
models' search, and `chuffed-free`, `huub-free` and `cpsat-free` with free
search. Gecode 6.6.2 accepts `-f` but ignores it, so a `gecode-free`
configuration would repeat `gecode`. `bench.py` runs two grids:

- `main`, the preliminary run set: `plain`, `rootcut`, `lp` and
  `lp-noroot` in all 7 configurations, at 180 s unless `--time-limit` says
  otherwise. The like-for-like pairs are `plain` against `lp-noroot` and
  `rootcut` against `lp`.
- `final`, the final grid: one plain and one blackbox model per problem
  in each configuration, on a subset of the instances (see below), at
  300 s. It writes its runs as the run set `main`, so the analysis reads
  them as it reads the preliminary ones.

`main` covers every instance under the column cap. Both grids run
single-threaded, with an 8 GB cap on the solver's memory. The limit
includes compilation.

`lp-bound` (reduced-cost fixing off) and `lp-cold` (no warm start) were the
preliminary ablations. The final grid does not repeat them, and no run set
includes them any more. They stay as model keys because the cross-check runs
every model key, and the analysis needs them to read the preliminary
ablation runs.

### The final grid

`FINAL_MODELS` in `bench.py` locks the variants, chosen by the analysis's
rule (instances proved, then mean PAR2) on the preliminary runs: cb1 for
the knapsack and gap9 to gap12 for GAP. The knapsack choice covers `mknap`
and `cb`; the GAP choice covers `gap` and `gapad`.

| Configuration | Knapsack | GAP |
| --- | --- | --- |
| `gecode` | `rootcut`, `lp` | `rootcut`, `lp` |
| `chuffed` | `rootcut`, `lp` | `rootcut`, `lp` |
| `chuffed-free` | `rootcut`, `lp` | `rootcut`, `lp` |
| `huub` | `rootcut`, `lp` | `rootcut`, `lp` |
| `huub-free` | `rootcut`, `lp` | `rootcut`, `lp` |
| `cpsat` | `rootcut`, `lp-noroot` | `rootcut`, `lp` |
| `cpsat-free` | `rootcut`, `lp-noroot` | `rootcut`, `lp` |

The final grid runs 68 of the 397 instances under the column cap, chosen
to cover each set's range (`in_final` in `bench.py`):

- cb1 to cb9: Chu and Beasley built each set from three tightness ratios
  (0.25 for instances 1 to 10, 0.5 for 11 to 20 and 0.75 for 21 to 30).
  The final grid takes the first instance at each ratio: -01, -11 and -21.
- gap1 to gap12: each set has five instances of the same size; the final
  grid takes the first.
- mknap2: the first and last instance of each group (sento, weing,
  weish, pb, hp). Within weing and weish, the size grows with the index.
- mknap1 and gapa to gapd: every instance. Sizes differ within these sets.

The root cut won the plain side everywhere. Without it, no configuration
except CP-SAT proved a cb1 instance; with it, Gecode proved 27, Chuffed 12
with the models' search and 15 with free search, and Huub 2. On GAP it
proved one to four more instances than `plain` in Gecode, Chuffed and
Huub. CP-SAT proved as many instances with it as without (27 on cb1, all
20 on GAP) and was slightly faster with it on mean PAR2 (7.6 s against
7.7 s; 1.10 s against 1.14 s).

On the blackbox side, `lp` proved more instances than `lp-noroot` in
Chuffed with free search (26 against 22 on cb1, 8 against 6 on GAP), in
Huub with free search (25 against 24, 6 against 5) and in CP-SAT on GAP
(14 against 12). Where the two tied, `lp` had the lower mean PAR2, though
in Gecode on GAP only by 0.01 s. The exception is CP-SAT on the knapsack,
where `lp-noroot` proved 12 against 11.

The preliminary runs left out Chuffed with the models' search on GAP, and
Huub and CP-SAT with the models' search on both problems. These take the
choice of the same solver's other search setting.

## Running

Set up the stack first (see the top-level README). `install.sh highs
lp_relaxation` builds HiGHS and the blackbox and writes
`models/blackbox_libs.mzn`, which holds the library's absolute path and is
not in git.

```sh
uv run python lp-relaxation/instances/published.py prepare   # download and convert; once per machine
uv run python lp-relaxation/bench.py final --name final --slurm
uv run python lp-relaxation/analysis.py --name final --report lp-relaxation/report/data
```

Without `--slurm`, the same commands run locally, one run at a time (or
`--jobs N`). `--sets`, `--instances` and `--settings` select a slice of
either grid; `--models` and `--time-limit` apply only to `main`, since the
final grid's models and limit are fixed. `--dry-run` prints what would
run. Raw results go to `results/<name>/<run set>/<configuration>/`, and the
final grid's to `results/<name>/main/<configuration>/`. On SLURM, each
configuration is one array job with a task per instance and model; a
cluster whose `MaxArraySize` is smaller needs `--sets` to split it.

## Analysis

`analysis.py --name A --name B` reads the raw results of one or more runs
through the collector, running `validate.py` on every solution and reading
the blackbox's counters from each run's stderr. Times are mzn-bench's wall
times, compilation included. Effort is nodes for Gecode and Chuffed and
failures for Huub and CP-SAT; both are shown where the solver reports them.
Per instance family it writes, as `.tex` and `.csv` in `report/data/`:

- `best`: the best plain model against the best blackbox model per
  configuration, chosen by instances solved and then mean PAR2, with the
  geometric means of the ratios of wall time (with compilation), solve time
  (without) and effort over the instances both solve;
- `pairs`: the two like-for-like pairs, where both models ran (in the
  final grid, `rootcut` against `lp`);
- `effort`: per model, the instances solved and the geometric means of
  time, nodes and failures over the common instances (those solved by every
  main model that solves at least one instance);
- `lpcost`: blackbox calls, microseconds and simplex iterations per call,
  fixings per call and the blackbox's share of solve time.

`summary.tex` holds them all. The analysis fails if a solution does not
validate, a run's objectives do not improve, a proved optimum differs from
the published one, two runs prove different optima or a run fails other
than by a known crash (there are none now).

## Correctness

`make -C lp-relaxation check` runs all of the following.

- `tests/test_lp.cpp`, built from source against the pinned HiGHS: 3000
  random integer programs (up to 6 columns with up to 4 values each, up to
  4 rows of mixed senses, maximised or minimised), each called on 8 random
  sub-boxes with random incumbent bounds, 24000 calls in all, cycling
  through 8 option sets (rcf or bound, warm or cold, reuse, a coarse
  scale=4, presolve). Soundness: every integer point of the box that
  satisfies the rows and lies within the bounds of z survives every output
  bound, and every failure is valid. Strength: for k ≥ 20 the cap equals
  the HiGHS LP optimum rounded down. Purity: a reused HiGHS object gives a
  fresh object's output, and repeating the 8 boxes in reverse order gives
  the same outputs. The run gives 0 errors and 0 weak bounds; 11305 of the
  11537 infeasible LPs fail with a certified Farkas ray.
- Two mutants, `mutant_flip_sign` (the wrong dual sign convention) and
  `mutant_off_by_one` (a fixing range one too large), must make the same
  test report UNSOUND calls. They give 288 and 575.
- Data: the small instances convert byte for byte from the downloads, each
  published optimum equals the optimum HiGHS finds for the instance as a
  MIP and the committed root cut holds at that optimum.
- The validator accepts the MIP optima and rejects a wrong objective, an
  exceeded capacity, an out-of-range value and an objective better than the
  proved optimum. Harness and analysis tests check the model keys, the
  counter parser and the comparisons on synthetic records. They also check
  that the analysis catches a wrong optimum and lists a known crash.
- `crosscheck.py`: every model key in every configuration on the small
  instances, at 30 s each, through `bench.py` and the collector. Every solution validates, every run's objectives improve
  and every instance has one proved optimum, equal to the published one
  and to HiGHS's MIP optimum.

`validate.py` parses the `.dzn` itself and reads no MiniZinc code. It checks
that the decisions are in range and within every capacity, that the
reported objective is their value and that no solution beats a proved
optimum.

### The Huub crash on pb5

Stock Huub 100.1.0 crashes with SIGBUS on the plain pb5 knapsack model
under free search, after it prints the optimum. The FlatZinc has no
blackbox: the bug is in CaDiCaL 2.1.3, which Huub links. `software/huub`
now builds a patched CaDiCaL (the top-level README, "Huub with blackbox
support"), and the run finishes. `bench.KNOWN_CRASHES` is for crashes like
this one: a run listed there still runs, the cross-check prints whether it
crashed again, and the analysis lists it instead of failing. It is empty
now. The preliminary run used the unpatched build, so its pb5 run under
Huub with free search is a crash.

## Differences from the prototype

The library, its unit test and the mutants are the prototype's
(`blackbox-showcases/13-highs-lp-propagator`), unchanged. What differs:

- the solvers are the pinned stack of this repository (Gecode 6.6.2), built
  by `install.sh`, and HiGHS is a subtree at 1.16.1 (`ae2dc9e`) built as a
  shared library;
- the instances add mknapcb2, 3 and 5 to 9 and GAP sets A to D
  (minimisation, which the GAP model now supports), with checksummed
  downloads, committed root duals and proved optima from the literature;
- the runs go through mzn-bench and the shared collector, with an
  independent validator on every solution;
- the preliminary runs tried both plain models and both blackbox models in
  every configuration, instead of a per-solver baseline fixed in advance,
  and the final grid runs the winners per configuration and problem.

## Limitations

- The blueprint's size rules out the largest GAP instances, and at 1000
  columns compilation takes a quarter of the 300 s limit. A sparse,
  basis-dependent reason would need a dynamic blueprint, which the blackbox
  interface does not offer.
- The LP never tightens column bounds other than by reduced cost.
- Every cell runs once, and times on a shared machine are noisy.
- The preliminary run is a small slice on a shared laptop; see below.

## Preliminary results

All numbers in this section are preliminary. The run used this laptop
(Apple silicon, macOS) while other experiments ran on it, one solver
process at a time, single-threaded, under `nice -n 10`, with a 15 s limit
and about 3 hours of solver time in all:

| Run | Instances | Configurations | Models | Runs |
| --- | --- | --- | --- | ---: |
| `prelim-cb1` main | cb1 (30) | gecode, chuffed, chuffed-free, huub-free, cpsat-free | `main` | 600 |
| `prelim-cb1` ablation | cb1 (30) | gecode, chuffed-free | `ablation` | 120 |
| `prelim-gap` main | gap9 to gap12 (20) | gecode, chuffed-free, huub-free, cpsat-free | `main` | 320 |
| `prelim-gap` ablation | gap9 to gap12 (20) | gecode, chuffed-free | `ablation` | 80 |

That is 50 of the grid's 397 instances, 5 of its 7 configurations on the
knapsack (Huub and CP-SAT with the models' search were not run) and 4 on
GAP, and 2 of the 7 configurations for the ablations, at a twelfth of the
final limit. All 1120 runs passed the analysis's checks.

```sh
uv run python lp-relaxation/bench.py main --name prelim-cb1 --sets cb1 \
    --settings gecode chuffed chuffed-free huub-free cpsat-free --time-limit 15
uv run python lp-relaxation/bench.py main --name prelim-gap --sets gap9 gap10 gap11 gap12 \
    --settings gecode chuffed-free huub-free cpsat-free --time-limit 15
uv run python lp-relaxation/analysis.py --name prelim-cb1 --name prelim-gap \
    --report lp-relaxation/report/data
```

The ablation runs came from an `ablation` run set (`lp-bound` and `lp-cold`
in the given configurations) that has since been retired, and the analysis
no longer writes their table; the table below records them.

Best plain model (A) against best blackbox model (B). Ratios are A over B,
as geometric means over the instances both prove, so above 1 the blackbox
is faster or smaller; wall time includes compilation and solve time does not.
Effort is nodes for Gecode and Chuffed and failures for Huub and CP-SAT.

| Family | Configuration | A | B | Proved A/B | Both | Wall A/B | Solve A/B | Effort A/B |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| cb1 | gecode | rootcut | lp | 27/28 | 27 | 0.83 | 0.83 | 48 |
| cb1 | chuffed | rootcut | lp | 12/28 | 12 | 2.6 | 4.0 | 34 |
| cb1 | chuffed-free | rootcut | lp | 15/26 | 15 | 2.6 | 3.3 | 18 |
| cb1 | huub-free | rootcut | lp | 2/25 | 2 | 4.7 | 7.8 | 11 |
| cb1 | cpsat-free | rootcut | lp-noroot | 27/12 | 12 | 0.55 | 0.51 | 1.7 |
| gap9-12 | gecode | rootcut | lp | 4/5 | 4 | 0.24 | 0.59 | 15 |
| gap9-12 | chuffed-free | rootcut | lp | 6/8 | 5 | 0.22 | 0.42 | 4.1 |
| gap9-12 | huub-free | rootcut | lp | 7/6 | 5 | 0.30 | 0.63 | 4.8 |
| gap9-12 | cpsat-free | rootcut | lp | 20/14 | 14 | 0.11 | 0.11 | 1.0 |

The like-for-like pairs tell the same story. Without the root cut, no
configuration except CP-SAT proves a single cb1 instance in 15 s, while
`lp-noroot` proves 22 to 28 in those configurations; the root cut is what makes the plain models
competitive at all. On the common instances, Gecode explores 1.4 million
nodes with the root cut and 29000 with the LP (geometric means, 3.1 s
against 3.7 s) and Chuffed 269000 against 7850 (6.6 s against 2.5 s).

The ablations compare `lp` (A) against `lp-bound` and `lp-cold` (B).
Ratios are A over B, so below 1 `lp` is better:

| Family | Configuration | Ablation | Proved A/B | Wall A/B | Effort A/B | Iterations per call A/B |
| --- | --- | --- | --- | ---: | ---: | --- |
| cb1 | gecode | bound only | 28/25 | 0.85 | 0.52 | 5.5/6.0 |
| cb1 | gecode | cold start | 28/28 | 0.95 | 1.00 | 5.5/8.4 |
| cb1 | chuffed-free | bound only | 26/26 | 0.70 | 0.47 | 4.5/4.6 |
| cb1 | chuffed-free | cold start | 26/28 | 0.96 | 1.00 | 4.5/8.0 |
| gap9-12 | gecode | bound only | 5/4 | 2.6 | 0.33 | 20/21 |
| gap9-12 | gecode | cold start | 5/4 | 0.92 | 1.01 | 20/36 |
| gap9-12 | chuffed-free | bound only | 8/3 | 3.3 | 0.48 | 19/22 |
| gap9-12 | chuffed-free | cold start | 8/6 | 0.93 | 1.27 | 19/55 |

Reduced-cost fixing halves or thirds the tree. On GAP its wall-time ratio
is above 1 only because `lp-bound` compiles in 0.24 s against 4.3 s (its
blueprint has about 2n entries instead of 4n²). A cold start reaches the
same bounds on the knapsack (identical node counts) with more simplex
iterations; on GAP the LP is degenerate and the two starts can return
different duals, so the trees differ. The 2-instance difference between
`lp` and `lp-cold` in Chuffed on cb1 comes from load on the machine. On
cb1-01 and cb1-05, both reach about the same node count (51713 on cb1-05
in both), but `lp`, in the main run, hit the limit, while `lp-cold`, in
the ablation run an hour later, finished in about 9 s.

Per call, the blackbox costs 62 to 79 µs on the knapsack and 146 to 280
µs on GAP (433 µs cold in Chuffed). It takes 58 to 96% of the solve time.
That share is why Gecode, whose plain search runs at hundreds of thousands
of nodes per second, gains little from a 48-fold smaller tree.
