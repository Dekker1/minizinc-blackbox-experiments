# An LP relaxation inside a scheduling model

`lp-relaxation/` puts an LP relaxation into CP solvers as a blackbox
propagator and tests it on the multidimensional knapsack and generalised
assignment problems. Those are pure MIPs, and HiGHS alone solves most of
them quickly, so they show the mechanism but not a reason to use it. This
experiment tests the same blackbox where the LP is only part of the model:
Hooker's minimum-cost planning and scheduling problem. Each job goes to one
facility, at a facility-dependent cost, duration and resource use, and each
facility must schedule its jobs within their release times and deadlines
under a cumulative capacity. The assignment has a good linear relaxation.
The scheduling has none, and it is what CP propagates well.

The question is whether solving the LP at every node pays off once the
plain model already carries the LP's information as a root cut. Each
solver is compared only with itself.

The prototype's answer, from short local runs on a loaded laptop
(`blackbox-showcases/14-planning-scheduling`; see "Preliminary results"
below), is that it does on part of the benchmark:

- On the c, de and df classes, the root cut already gives Chuffed and Huub
  most of what the LP has to offer. The blackbox shrinks their trees by a
  third or more, but rarely makes them faster.
- On the e class with 7 to 10 facilities, the root cut is not enough.
  Across all five instances of e35j7, e40j8 and e45j9, Chuffed and Huub
  with the root cut prove none of the 60 runs in 20 s. With the blackbox,
  they prove 21, across six of the 15 instances, and end with a lower cost
  or a proof in 57 of the 60 runs. HiGHS on a time-indexed MIP solves none
  of e35j7m1, e40j8m1, e45j9m1 or e50j10m1 in 60 s, so there the hybrid
  beats both CP alone and a MIP solver alone.
- CP-SAT, which has its own LP relaxation, gains nothing. Gecode proves
  nothing on the main instances, with or without the blackbox.

Every number here is preliminary. The final numbers will come from the grid
on SLURM.

## Layout

```
models/            ps-base.mzn (shared formulation), ps.mzn (plain), ps-lp.mzn (adds the
                   blackbox), root-cut.mzn (the root cut), variants/ and search/ (data switches)
instances/         hooker.py (download, checksum, conversion, root duals) and root_duals.csv
lpsolve.py         lp-relaxation's HiGHS wrapper, loaded from there
lpstats.py         lp-relaxation's parser of the blackbox's call counters, loaded from there
reference.py       the time-indexed MIP, solved by HiGHS, as the reference answer
bench.py           runs the grid, locally or on SLURM
validate.py        the validator the collector runs on every solution
crosscheck.py      every configuration and model on the small instances, against the MIP
analysis.py        builds the tables from the raw results only
tests/             instance, validator, reference, root-cut, model and harness tests
SOURCES.md         where the instances come from, and why none of them is in git
```

The blackbox is lp-relaxation's library (`lp-relaxation/blackboxes`, built
by `software/install.sh lp_relaxation`) and its predicate
`lp_relaxation` in `lp-relaxation/models/lp_bb.mzn`, both unchanged.
`lp-relaxation/README.md` describes how the blackbox bounds the objective
and fixes columns by reduced cost with exact integer arithmetic. Its unit
test and mutants run in lp-relaxation's checks.

## Problem and instances

The instances are Hooker's 335 planning and scheduling instances (CP 2004;
Operations Research 55, 2007), converted from the published OPL files. They
have 10 to 50 jobs on 2 to 10 facilities, each facility with capacity 10.
In classes c and e all jobs share a release time and a deadline; in de the
deadlines differ; in df the release times differ too. The archive states no
licence, so it is downloaded and converted on each machine and none of it
is in git. `SOURCES.md` has the URL, the checksum and the classes.

## Models

`models/ps-base.mzn` holds the formulation every variant shares:

- `assign[m, j]` is 1 when job j runs on facility m, channelled to
  `machine[j]`; `start_time[j]` is the job's start time.
- Each job runs within its window on its facility.
- Each facility's capacity is a `cumulative` constraint. Three formulations
  are selectable: one start time per job, with the demand on facility m
  written as `demand * assign[m, j]` (`shared`, the default); optional
  tasks per facility and job (`optional`); or one `cumulatives` constraint
  over all facilities, with the facility as a variable (`cumulatives`).
- Hooker's relaxation of the scheduling subproblem is stated as implied
  linear constraints. For each facility m and each window [a, b] from a
  release time to a later deadline, the jobs on m whose windows lie inside
  [a, b] use at most `capacity[m] * (b - a)` energy. Only rows that can bind
  are kept.
- The objective is the total assignment cost.
- Two searches are selectable: every assignment cheapest first, then the
  schedule (`assign`, the default); or job by job in deadline order,
  cheapest facility first and then the earliest start (`jobs`).

On top of it:

- `ps.mzn` is the plain model.
- `root-cut.mzn`, added as a second model file with the instance's
  `instances/published/rootcut/<name>.dzn`, is the root cut. It is the
  strongest plain way I know to give a CP solver the LP's information, and
  lp-relaxation found it hard to beat. The root LP (assignment rows and
  energy rows) is solved once by HiGHS, and its duals are rounded to
  integers Y, with the right sign on the energy rows. The model computes the
  exact reduced costs D and adds `S * total_cost >= Y.b + sum D[m, j] *
  assign[m, j]`. Weak duality makes this valid for any such Y, so a poor LP
  solve can only make it weaker. Bounds propagation on it caps the cost at
  the root LP bound and fixes columns by reduced cost with the root duals.
- `ps-lp.mzn` is the plain model plus `lp_relaxation` over the same rows:
  one equality per job and the energy rows. At every node it solves the LP
  over the current bounds of `assign`, caps the cost with a safe dual bound
  and fixes columns by reduced cost against the incumbent.
  `variants/bound.dzn` (`fixing = false`) keeps the bound only, and
  `variants/cold.dzn` (`basis = "cold"`) solves every LP from scratch
  instead of from the root basis.

The blackbox model and the plain model use the same search annotation.

### Choosing the baseline

These are the prototype's variant runs at a 10 s limit, kept here as a
record. Every variant stays selectable with `-D`.

- The root cut is what makes the plain model competitive. Chuffed with
  fixed search goes from 3.3 s to 0.04 s on c16j3m1, and from no proof in
  10 s to a proof in under 0.2 s on de20j3m1, de24j3m1, df18j3m1, df22j3m1,
  df26j3m1, e20j4m1 and e30j6m1. For CP-SAT with free search, the effect is
  mixed: slightly faster proofs on df26j3m1 and e30j6m1 and a better
  solution on e45j9m1 (1025 against 1047), but worse ones on e40j8m1 (911
  against 885) and e50j10m1 (1265 against 1177).
- Comparing the formulations on c24j3m1, df26j3m1 and e30j6m1 (Chuffed with
  the root cut), `shared` with the `assign` search proves all three (8.5 s,
  0.02 s and 0.15 s); `optional` proves two, more slowly; `cumulatives`
  proves two, in 0.44 s and 4.7 s. The `jobs` search proves only df26j3m1
  under any formulation.
- Gecode proves nothing in 10 s on c16j3m1, de20j3m1, df22j3m1 or e20j4m1
  under any of the six formulation and search combinations. With the
  `assign` search, it mostly finds no solution at all. The `jobs` search
  finds solutions, though far from optimal (552 against 378 on c16j3m1).
  Without learning, Gecode seems to thrash over the start times of late
  jobs. Its configuration therefore uses the `jobs` search
  (`search/jobs.dzn`) for every model.
- The energy rows are part of every model. Dropping them
  (`-D energy_rows=false`) was only part of the prototype's cross-check.

The preliminary grid runs the plain model with and without the root cut,
and the blackbox model with and without it, in every configuration. The
analysis picks the best plain and the best blackbox model per solver after
the fact, by instances proved and then mean PAR2 (a proved run's time,
twice the limit for any other run), and also reports the like-for-like
pairs. The final grid locks one of each per configuration instead (see
"Final grid" below).

## Configurations

| Model key | Models | Data |
| --- | --- | --- |
| `plain` | `ps.mzn` | |
| `rootcut` | `ps.mzn`, `root-cut.mzn` | root duals |
| `lp` | `ps-lp.mzn` | |
| `lp-rootcut` | `ps-lp.mzn`, `root-cut.mzn` | root duals |
| `lp-bound` | `ps-lp.mzn` | `variants/bound.dzn` |
| `lp-cold` | `ps-lp.mzn` | `variants/cold.dzn` |

In the grid, `gecode` uses the `jobs` search, while `chuffed`, `huub` and
`cpsat` use the models' search. Their free-search counterparts are
`chuffed-free`, `huub-free` and `cpsat-free`. Gecode 6.6.2 accepts `-f`
but ignores it, so a `gecode-free` configuration would repeat `gecode`.
`gecode-assign` (Gecode with the default search) runs only in the
cross-check. Every configuration gets the random seed 1 (`-r 1`).
Chuffed's free search otherwise draws a new seed on every run, which made
each of the prototype's free-search results a single sample.

There are two preliminary run sets:

- `main`: `plain`, `rootcut`, `lp` and `lp-rootcut`. The like-for-like
  pairs are `plain` against `lp` and `rootcut` against `lp-rootcut`.
- `ablation`: `lp-bound` (no reduced-cost fixing) and `lp-cold` (no warm
  start), each against `lp`.

The instance sets are the prototype's: `main` (c24j3m1, de24j3m1,
df26j3m1, e30j6m1, e35j7m1, e40j8m1, e45j9m1 and e50j10m1), `e35j7`,
`e40j8` and `e45j9` (all five instances of each size) and `crosscheck` (the
10 small instances below), plus `all` (every instance). The default is
`main` and the three e sets. Each run is single-threaded with a 180 s limit
(compilation included) and an 8 GB cap on the solver's memory.

### Final grid

`bench.py final` runs the final grid on the default instance sets, at 300 s
per run, compilation included. It writes the same two run sets, `main` and
`ablation`, so the analysis reads it unchanged:

- `main`: one plain and one blackbox model per configuration, locked in
  `FINAL_MODELS` in `bench.py`;
- `ablation`: `lp-bound` and `lp-cold`, in every configuration whose
  locked blackbox is `lp`.

With one plain and one blackbox model per configuration, the analysis's
`best` table is the comparison, and `pairs` has no rows.

The locked models are `rootcut` against `lp` in every configuration of the
grid. `gecode-assign` stays in the cross-check only. The choices come from
the evidence above, by the analysis's rule:

- `lp` is the only blackbox model with evidence. The prototype never ran
  `lp-rootcut`, and the ablations are variants of `lp`.
- `chuffed`: the root cut proves de20j3m1, de24j3m1, df18j3m1, df22j3m1,
  df26j3m1, e20j4m1 and e30j6m1 in under 0.2 s, which the plain model does
  not prove in 10 s.
- `cpsat-free`: the root cut proves df26j3m1 and e30j6m1 faster, and no
  instance was proved by one variant only. It ends with a worse cost on
  e40j8m1 and e50j10m1, which the rule does not count.
- `chuffed-free` and `cpsat` have no evidence of their own and take the
  choice of the same solver's other search.
- `huub`, `huub-free` and `gecode` have no evidence on the root cut at
  all. They take it as Chuffed does, matching the prototype. Gecode proves
  nothing in 10 s under any variant.

## Running

Set up the stack first (see the top-level README). `install.sh highs
lp_relaxation` builds HiGHS and the blackbox and writes
`lp-relaxation/models/blackbox_libs.mzn`, which holds the library's
absolute path and is not in git. `ps-lp.mzn` includes lp-relaxation's
predicate, which finds that file.

```sh
uv run python planning-scheduling/instances/hooker.py prepare    # download and convert; once per machine
uv run python planning-scheduling/reference.py --sets main e35j7 e40j8 e45j9 crosscheck
uv run python planning-scheduling/bench.py final --name final --slurm
uv run python planning-scheduling/analysis.py --name final --report planning-scheduling/report/data
```

`bench.py main` and `bench.py ablation` run the preliminary run sets at
180 s. Without `--slurm`, the same commands run locally, one run at a time
(or `--jobs N`). `--sets`, `--instances` and `--settings` select a slice,
and for the preliminary run sets so do `--models` and `--time-limit`.
`--dry-run` prints what would run. Raw results go to
`results/<name>/<run set>/<configuration>/`.

`reference.py` runs HiGHS single-threaded with a 60 s limit per instance
(`--time-limit` for more) and writes `results/reference.csv`. A rerun skips
the instances it has answered and retries the others only when given a
longer limit. In the prototype, it proved e30j6m1 in 38 s, de24j3m1 in 12 s and
df26j3m1 in 2.2 s, but none of c24j3m1, e35j7m1, e40j8m1, e45j9m1 or
e50j10m1 in 60 s. For those, agreement between configurations is the only
check on a proved optimum.

## Analysis

`analysis.py --name A --name B` reads the raw results of one or more runs
through the collector, which runs `validate.py` on every solution and reads
the blackbox's counters from each run's stderr. The reference answers come
from `results/reference.csv`. Instances are grouped by size (e35j7m1 to e35j7m5
form `e35j7`). `analysis.py` writes these `.csv` files in the report
directory:

- `best`: the best plain model against the best blackbox model per
  configuration, chosen by instances proved and then mean PAR2;
- `pairs`: the two like-for-like pairs;
- `ablation`: `lp` against `lp-bound` and `lp-cold`, with simplex
  iterations and fixings per call.

Each of these gives the instances proved by A, by B and by both; the
geometric means, over the instances both prove, of the ratios A/B of wall time
(compilation included), solve time, nodes and failures; the median
flattening time of each model, since the blackbox model flattens more
slowly and the time limit counts it; and how often each model ends better
over all instances, meaning a lower final cost (the cost at timeout), or
the same cost with a proof.

It also writes:

- `effort`: per model, the instances proved and the geometric means of
  wall, solve and flattening time, nodes and failures over the common
  instances (those proved by every main model that proves anything);
- `instances`: per instance and configuration, each model's final cost
  (`*` when proved), solve time, nodes, failures and flattening time, as in
  the prototype's table;
- `lpcost`: blackbox calls, microseconds and simplex iterations per call,
  fixings per call and the blackbox's share of solve time.

The analysis fails on any of these:

- a solution that does not validate;
- a run whose costs do not decrease;
- a proved optimum that differs from the reference MIP's;
- an instance reported unsatisfiable that the reference does not find
  infeasible, or has no answer for;
- two runs that prove different answers;
- a run that fails other than by a known crash (there are none so far).

## Correctness

`make -C planning-scheduling check` runs all of the following. It first
runs `instances/hooker.py prepare`, which downloads the archive the first
time.

- The blackbox's brute-force test and two unsound mutants belong to
  lp-relaxation and run in its checks.
- `validate.py` checks every solution of every run: facility, window,
  capacity per facility (a sweep over start and end events), the cost and
  that the cost is not below a reference optimum. It parses the `.dzn`
  itself and shares no code with the models. The tests check that it
  accepts df14j3m1's optimal schedule and rejects a wrong cost, a start
  before the release time, an end after the deadline, an unknown facility,
  a wrong length and an overloaded facility made from that schedule. On
  2000 random schedules of df14j3m1, its sweep agrees with a direct count
  at every time point.
- `reference.py` solves an instance as a time-indexed MIP with HiGHS
  (`x[m, j, t] = 1` when job j starts on facility m at time t), an exact
  formulation for integer data that shares nothing with the CP models. Its
  schedules must pass the validator. The tests check that it proves
  df14j3m1's optimum of 366 and finds de10j3m2 infeasible.
- Root cut: on each cross-check instance, the bounds of the committed
  duals' cut and of a fresh root LP are at most the MIP optimum, the window
  duals are non-positive and the committed cut holds at df14j3m1's optimum.
  On the infeasible de10j3m2, the root LP is infeasible too.
- Every model key compiles for every configuration's solver on e10j2m1,
  and only the blackbox models' FlatZinc names the library. Chuffed's own
  output on df14j3m1, with and without the blackbox, passes the collector's
  validator, and a reversed schedule fails it. The harness tests check the
  model keys, the seeds and the counter parser. The analysis tests check
  the comparisons on synthetic records and that the analysis catches a
  wrong optimum and an unsatisfiable answer without an infeasible
  reference.
- `crosscheck.py`: every model key in every configuration on the small
  instances (c10j2m1, c10j2m2, c10j3m1, c10j4m1, de10j3m1, de10j3m2,
  df14j3m1, df14j3m2, e10j2m1 and e10j2m2), at 30 s each, through
  `bench.py` and the collector. Every solution validates, every
  run's costs decrease, every instance has one proved answer equal to the
  MIP's (de10j3m2 is infeasible) and every configuration but `gecode`
  proves it with at least one model.

The cross-check passed both times it ran on this laptop under heavy load.
Every run that reached the limit was Gecode's. With the `jobs` search,
Gecode proved about half of its runs, and none of c10j2m1,
c10j3m1, e10j2m1 or e10j2m2 with any model, so it is exempt from proving
every answer (`NO_PROOF_NEEDED` in `crosscheck.py`). Its solutions still
have to validate, and every answer it proved agreed with the MIP. With the
default search, Gecode's one miss was e10j2m2 with the root cut, in the
first run; the other models proved it in 15 s to 28 s. Every blackbox run
reported the library's counters.

## Differences from the prototype

The models are the prototype's (`blackbox-showcases/14-planning-scheduling`),
unchanged apart from comments, formatting (`zincite fmt`) and the path of
`lp_bb.mzn`. What differs:

- The blackbox is lp-relaxation's library and predicate, built by
  `install.sh` against HiGHS 1.16.1 from the subtree, instead of the
  prototype's copy of them.
- The runs go through mzn-bench and the shared collector, so the time limit
  includes compilation (the prototype's 20 s limit did not). The limit is
  180 s in the preliminary run sets and 300 s in the final grid.
- Every configuration is seeded (`-r 1`).
- The preliminary grid runs both plain models and both blackbox models
  (with and without the root cut) in every configuration, and the analysis
  picks the best of each per solver. The prototype's main runs had only
  the root-cut model (for CP-SAT, the plain model without it) and the
  blackbox model without it. The final grid locks the root-cut model and
  the blackbox model without it for every solver, CP-SAT included.
- The root duals are committed (`instances/root_duals.csv`) rather than
  recomputed on each machine (with the pinned HiGHS, the root-cut data for
  all 335 instances is identical to the prototype's), and the reference
  answers are a raw result of `reference.py` rather than a file in the
  prototype's results.
- The cross-check runs the grid's model keys in all of its
  configurations. The prototype's cross-check also ran the `optional` and
  `cumulatives` formulations, the model without energy rows and the `jobs`
  search for every solver; those stay selectable with `-D` but are not
  part of the grid or the cross-check.
- The validator also rejects a cost below the reference optimum.

## Limitations

- The reference MIP proves few of the larger instances, so most proved
  optima there are checked only by agreement between configurations.
- The blackbox model flattens in up to 6.5 s on e50j10m1 against 0.2 s for
  the plain model (prototype measurements). The dense reason blueprint is
  the likely cost, as in lp-relaxation; it has not been profiled.
- Every cell runs once.
- Gecode with the default search needs 15 s to 33 s on e10j2m2, close to
  the cross-check's 30 s limit. On a slower or busier machine, it could
  miss e10j2m2 with every model and fail the cross-check without anything
  being wrong.

## Preliminary results

All numbers in this section are the prototype's, from runs on this laptop
(Apple silicon, macOS) while other experiments ran on it. Each run was one
solver process at a time, single-threaded, under `nice -n 10`, with a 20 s
limit on solving that did not cover flattening. Times are noisy, and on the
e-class runs very noisy: the load average reached about 470, and
flattening the blackbox model for an e45 instance took anywhere from 3.9 s
to 35 s. Both variants ran alternately under the same load, so proof and
node counts are a fairer comparison than times. Chuffed's free search was
not seeded, so each free-search result is a single sample. The final
numbers will come from this harness on SLURM.

### Main instances

Each cell gives the best cost (`*` when proved), the solve time when proved
and the search effort (nodes, or failures for Huub, which reports no
nodes). The last column is the flattening time of the blackbox model; the
plain model flattens in 0.1 to 0.2 s. For CP-SAT, the plain model is the
one without the root cut.

| Instance | Solver | Plain + root cut | LP blackbox | LP flattening (s) |
| --- | --- | --- | --- | ---: |
| c24j3m1 | chuffed | 568* 8.48 s, 694k | 568* 8.66 s, 541k | 0.2 |
| c24j3m1 | chuffed-free | 568* 1.97 s, 122k | 568* 2.87 s, 82k | 0.2 |
| c24j3m1 | huub | 568* 6.45 s, 205k | 568* 4.56 s, 134k | 0.2 |
| c24j3m1 | huub-free | 568* 2.14 s, 57k | 568* 2.51 s, 39k | 0.2 |
| c24j3m1 | cpsat-free | 568 limit, 49k | 568 limit, 33k | 0.2 |
| de24j3m1 | chuffed | 546* 0.07 s, 7k | 546* 0.14 s, 5k | 0.3 |
| de24j3m1 | chuffed-free | 546* 0.06 s, 5k | 546* 0.15 s, 4k | 0.3 |
| de24j3m1 | huub | 546* 0.10 s, 3k | 546* 0.07 s, 1k | 0.3 |
| de24j3m1 | huub-free | 546* 0.08 s, 2k | 546* 0.17 s, 2k | 0.3 |
| de24j3m1 | cpsat-free | 546* 0.22 s, 2k | 546* 0.61 s, 1k | 0.3 |
| df26j3m1 | chuffed | 626* 0.02 s, 2k | 626* 0.10 s, 1k | 0.3 |
| df26j3m1 | chuffed-free | 626* 0.02 s, 2k | 626* 0.13 s, 2k | 0.3 |
| df26j3m1 | huub | 626* 0.04 s, 966 | 626* 0.09 s, 501 | 0.3 |
| df26j3m1 | huub-free | 626* 0.05 s, 971 | 626* 0.14 s, 512 | 0.3 |
| df26j3m1 | cpsat-free | 626* 0.19 s, 490 | 626* 1.10 s, 762 | 0.3 |
| e30j6m1 | chuffed | 627* 0.16 s, 15k | 627* 0.19 s, 9k | 0.8 |
| e30j6m1 | chuffed-free | 627* 0.11 s, 8k | 627* 0.18 s, 4k | 0.8 |
| e30j6m1 | huub | 627* 0.27 s, 6k | 627* 0.13 s, 2k | 0.8 |
| e30j6m1 | huub-free | 627* 0.16 s, 3k | 627* 0.26 s, 2k | 0.8 |
| e30j6m1 | cpsat-free | 627* 4.07 s, 55k | 627* 4.28 s, 15k | 0.8 |
| e35j7m1 | chuffed | 741 limit, 825k | 741* 1.44 s, 17k | 1.4 |
| e35j7m1 | chuffed-free | 741 limit, 987k | 741* 1.33 s, 6k | 1.4 |
| e35j7m1 | huub | 741 limit, 302k | 741* 1.96 s, 5k | 1.4 |
| e35j7m1 | huub-free | 741 limit, 234k | 741* 2.95 s, 6k | 1.4 |
| e35j7m1 | cpsat-free | 741 limit, 77k | 741 limit, 31k | 1.4 |
| e40j8m1 | chuffed | 913 limit, 808k | 883* 3.34 s, 48k | 2.4 |
| e40j8m1 | chuffed-free | 890 limit, 884k | 883* 11.24 s, 62k | 2.4 |
| e40j8m1 | huub | 913 limit, 339k | 883* 4.12 s, 10k | 2.6 |
| e40j8m1 | huub-free | 919 limit, 195k | 883* 4.39 s, 7k | 2.4 |
| e40j8m1 | cpsat-free | 885 limit, 20k | 897 limit, 23k | 2.5 |
| e45j9m1 | chuffed | 1079 limit, 837k | 1013 limit, 74k | 3.9 |
| e45j9m1 | chuffed-free | 1080 limit, 958k | 1026 limit, 77k | 3.9 |
| e45j9m1 | huub | 1079 limit, 247k | 1015 limit, 21k | 3.9 |
| e45j9m1 | huub-free | 1089 limit, 136k | 1048 limit, 20k | 3.9 |
| e45j9m1 | cpsat-free | 1047 limit, 28k | none limit, 21k | 3.9 |
| e50j10m1 | chuffed | 1165 limit, 763k | 1154 limit, 55k | 6.2 |
| e50j10m1 | chuffed-free | 1165 limit, 797k | 1164 limit, 90k | 6.2 |
| e50j10m1 | huub | 1165 limit, 236k | 1155 limit, 16k | 6.5 |
| e50j10m1 | huub-free | 1331 limit, 160k | 1117 limit, 18k | 6.1 |
| e50j10m1 | cpsat-free | 1177 limit, 35k | none limit, 20k | 6.4 |

CP-SAT with fixed search proved only df26j3m1 under any variant and found
no solution on the others, so it is left out of the table.

- On c24j3m1, de24j3m1 and df26j3m1, the blackbox cuts nodes or failures
  by a third or more, but makes no solver faster except Huub with fixed
  search on c24j3m1 (6.45 s to 4.56 s) and de24j3m1 (0.10 s to 0.07 s).
- On e35j7m1 and e40j8m1, the root cut leaves Chuffed without a proof
  after 800,000 to 990,000 nodes and Huub after 195,000 to 340,000
  failures. The blackbox proves both with 6,000 to 62,000 nodes (Chuffed)
  or 4,600 to 10,000 failures (Huub). Counting flattening, Chuffed proves
  e40j8m1 in 5.8 s.
- On e45j9m1 and e50j10m1, no solver proves optimality. The blackbox's best
  cost is lower in all eight Chuffed and Huub runs, by 1 to 214 (1013
  against 1079 on e45j9m1 for Chuffed with fixed search).
- CP-SAT with free search is not helped. With the blackbox, it finds no
  solution at all on e45j9m1 and e50j10m1 in 20 s, against 1047 and 1177
  without. CP-SAT already runs its own LP.
- With the blackbox, Gecode (`jobs` search) visits 57% of the plain
  model's nodes on c24j3m1 and 12% to 14% on e30j6m1 and e40j8m1. It finds
  the same costs (650, 664 and 1002), with no proofs either way.

### All five instances of e35j7, e40j8 and e45j9

To see whether the e-class effect is more than a lucky first instance, the
prototype ran the other four instances of each size with the four Chuffed
and Huub configurations, root cut against blackbox, under the same 20 s
limit. Every solution passed the validator. "Better" means a lower final
cost, or the same cost with a proof.

| Size | Proved with root cut | Proved with blackbox | Blackbox better |
| --- | ---: | ---: | ---: |
| e35j7 | 0 of 20 | 14 of 20 | 19 of 20 |
| e40j8 | 0 of 20 | 7 of 20 | 20 of 20 |
| e45j9 | 0 of 20 | 0 of 20 | 18 of 20 |

- The blackbox proves e35j7m1, e35j7m2 and e40j8m1 in all four
  configurations, and e35j7m3, e35j7m5 and e40j8m4 in three of four. All
  proofs for the same instance agree (741, 767, 728, 748, 883 and 838).
  There is no MIP reference for these instances, so agreement between
  configurations is the only check on them.
- The root-cut runs reach 240,000 to 1.2 million nodes (Chuffed) and
  28,000 to 450,000 failures (Huub) without a proof. The blackbox runs use
  6,000 to 162,000 nodes and 3,700 to 47,000 failures.
- On e40j8, the blackbox ends 7 to 85 lower in every run it does not prove.
- Three runs go the other way, all with free search. On e35j7m3, Chuffed
  ends at 730 with the blackbox against 728 without, neither proved. On
  e45j9m5, Huub ends at 1107 against 1056. The third, Chuffed on e45j9m5,
  is an artefact of machine load: the blackbox model took 22 s to flatten,
  MiniZinc stopped the solver after one solution (1541) and the run
  reported no statistics. A rerun of the same configuration reached 1379.

### Ablation: bound against reduced-cost fixing

With `fixing = false`, the blackbox only caps the cost:

| Instance | Solver | Root cut | LP bound only | LP bound and fixing |
| --- | --- | --- | --- | --- |
| e30j6m1 | chuffed | 0.16 s, 15k nodes | 0.43 s, 11k | 0.19 s, 9k |
| e35j7m1 | chuffed | limit, 825k | 7.66 s, 44k | 1.44 s, 17k |
| e40j8m1 | chuffed | limit, 808k | 19.33 s, 106k | 3.34 s, 48k |
| e35j7m1 | huub | limit, 302k failures | 8.04 s, 29k failures | 1.96 s, 5k failures |
| e40j8m1 | huub | limit, 339k failures | limit, 60k failures | 4.12 s, 10k failures |

The LP bound at every node is enough to prove e35j7m1, and reduced-cost
fixing makes it four to six times faster. Both parts count.

### Why the e class

The root gap is not the difference. The root-cut bound is 1.3% to 4.9%
below the optimum on the six main instances with a known optimum, and it
is smallest in class e (540 against 568 on c24j3m1; 868 against 883 on
e40j8m1). What differs is structure. In class e, every job has release
time 0 and deadline 33, so each facility has a single energy row, and the
LP is the relaxation of a generalised assignment problem over 6 to 10
facilities whose speeds differ by at most a factor of 1.5. Many
assignments then cost almost the same, and fixing a few columns moves the
LP optimum far from where the root duals put it. The root cut keeps the
root duals and cannot follow; the LP at every node can. In class c,
scheduling is the hard part. Facility speeds differ by up to a factor of
3, and the search spends its time on infeasible schedules, which no linear
relaxation sees. This is a hypothesis from six instances, not a measured
cause.

### HiGHS alone

The time-indexed MIP, single-threaded with a 60 s limit, proves e30j6m1 in
38 s, de24j3m1 in 12 s and df26j3m1 in 2.2 s, but none of c24j3m1,
e35j7m1, e40j8m1, e45j9m1 or e50j10m1. Unlike lp-relaxation's knapsack and
assignment instances, these do not fall to a MIP solver alone. The
time-indexed MIP is a simple formulation, though. These instances were
made for Hooker's logic-based Benders decomposition, and nothing here is a
claim about the best method for the problem.

## Open questions

- The e-class effect holds across all five instances of each size, but
  the cause proposed above is still a hypothesis. Generated e-class
  instances with facility speeds as far apart as in class c would test
  it.
- CP-SAT finds nothing with the blackbox on the largest instances. Whether
  that comes from the dense explanations or from the call cost was not
  measured.
- The 300 s runs of the final grid will show whether the c, de and df
  results change once flattening is a small share of the limit, and
  whether Gecode proves anything at all.