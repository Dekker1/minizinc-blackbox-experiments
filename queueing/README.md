# Queueing control

Terekhov and Beck (JAIR 2008) solve a queueing control problem with
constraint programming. A policy moves N cross-trained workers between a
front room and a back room as the queue grows. The goal is to minimise the
expected waiting time Wq while keeping the expected back-room staffing B at
or above Bl. Wq and B are nonlinear in the policy, so Terekhov and Beck's
best model uses float variables. As their Section 8.1 notes, interval propagation does not
carry bounds on Wq and B back to the switching points. Their remedy is
shaving, a search procedure that probes each switching point at the root.

Wq and B are monotone in every switching point (Berman, Wang and Sapna 2005,
Theorem 1). A blackbox that evaluates the queue at the two corners of the
switching-point box therefore gets exact bounds on Wq and B. It can then
prune each switching point by binary search, which applies the paper's
shaving at every node and supplies an exact sparse reason blueprint. The
experiment asks two questions:

1. Can the blackbox state the problem for Chuffed, Huub and CP-SAT, which
   have no float variables and otherwise need a table of every policy?
2. Does it beat Gecode's float model in time and search effort?

The short answer comes from a local preliminary benchmark: 355 runs on the
prototype's 20 instances at 60 s each, including compilation. All numbers
here are preliminary; the final benchmark, on 50 instances at 300 s, will
run on the SLURM cluster.

- The answer to question 1 is yes. Without the blackbox, Chuffed, Huub and
  CP-SAT can only use the table, which runs on the 7 instances with at most
  10⁶ policies and proves all 7 (6 in CP-SAT). With free search, the
  blackbox proves all 20 in every solver, in at most 0.45 s (Chuffed),
  0.74 s (Huub) and 0.66 s (CP-SAT) per instance including compilation. On
  the instances both prove, the table needs fewer nodes and failures (its
  propagation is domain consistent) but takes 6 to 12 times longer, since
  it has to be built first.
- The answer to question 2 is also yes, by orders of magnitude in search
  effort. In Gecode, the blackbox proves 16 instances, the flow float model
  7 and PSums 2. On the 7 that flow proves, the blackbox needs 53 nodes in
  all against 509,928, and 3.8 times less time. Its own times, about 0.4 s,
  are almost all compilation. On q-s070-1 and q-s100-1, flow's best
  solution after 60 s is worse than the optimum the blackbox proves.
- On four instances, the search order fails rather than the propagation.
  With the paper's search, the blackbox leaves q-s040-1, q-s050-1,
  q-s060-1 and q-s080-2 unproved in Gecode, Chuffed and Huub (and two of
  them in CP-SAT). Gecode finds their optima but explores 0.7 to 1.05
  million nodes without a proof. With free search, every learning solver
  proves all four, Chuffed in at most 425 nodes.
- The exact blueprint helps Chuffed and Huub with free search. It cuts
  failures from 2,143 to 1,311 in Chuffed and from 13,615 to 7,442 in Huub
  over the 20 instances. CP-SAT with free search goes the other way, 1,144
  failures against 739, but its free search is not deterministic. With the
  paper's search the two blueprints give the same or nearly the same trees,
  and in Gecode, which ignores reasons, they always do.

## Problem

This is problem P1 of Berman, Wang and Sapna (2005), as Terekhov and Beck
state it. A front room holds at most S customers. Customers arrive at rate λ
(Poisson) and each front-room worker serves at rate μ (exponential). A
policy is a sequence of switching points k_0 < k_1 < ... < k_{N-1} < S.
With j customers present, i workers are in the front room when
k_{i-1} < j ≤ k_i. The policy defines a birth-death chain, and the problem
is to minimise its Wq subject to B ≥ Bl.

Every model works on scaled integers, wq = ceil(10⁶ Wq) and
b = floor(10⁶ B), so every formulation optimises the same objective. As Bl
is an integer, b ≥ 10⁶ Bl holds exactly when B ≥ Bl. Both values come from a
log-space version of the paper's closed forms, written as sums of
non-negative terms (`evaluate.stable`). B uses flow balance, B = N − (λ/μ)(1 − P(S)), so
its light-load plateau N − λ/μ is exact.

## Layout

```
models/            the base model, two float models, the table and the blackbox with two blueprints
blackboxes/        queue_bb.cpp, the blackbox library (built by install.sh)
instances/         generate.py, the small instances and paper.csv, the manifest of the paper-sized set
evaluate.py        the double-precision reference evaluation the models mirror
bench.py           runs the benchmark, locally or on SLURM
validate.py        the validator the collector runs on every solution, in exact arithmetic
brute.py           enumerates every policy of a small instance
analysis.py        builds the tables and the figure from the raw results only
crosscheck.py      runs every configuration on the small instances through the campaign path
tests/             unit tests, the library against brute force and the PSums optimum on q-s012-3
report/            the preliminary report (preliminary.tex) and its generated data
```

## Models

Every model includes `models/queue.mzn`, which declares the data and its
validation, the switching points with domains i .. S − N + i,
`strictly_increasing`, the objective and the paper's search
(`int_search(switching, input_order, indomain_min)`). Each formulation
defines `queue_policy(k, wq)`.

| Model | Formulation | Solvers |
| --- | --- | --- |
| `flow` (`queue-float-flow.mzn`) | float model on unnormalised probabilities, u_0 = 1 and u_{i+1} = r_i^{d_i} u_i, with segment sums by `element` on precomputed tables and B ≥ Bl through flow balance | Gecode |
| `psums` (`queue-float.mzn`) | the paper's PSums model (its Figure 2): float probabilities of the switching points and segment sums by the closed forms (14) to (17) | Gecode |
| `table` (`queue-table.mzn`) | a `table` of every policy that meets B ≥ Bl, with its wq, enumerated at flattening time | all |
| `bb` (`queue-bb.mzn`) | the blackbox with the exact reason blueprint (`queue-reason.mzn`) | all |
| `bb-dense` (`queue-bb-dense.mzn`) | the blackbox with the default dense blueprint, as an ablation | all |

`models/queue-eval.mzn` evaluates a policy at flattening time for the table
and for the bounds of `waiting`. It mirrors `evaluate.stable` and
`blackboxes/queue_bb.cpp` operation by operation, and the library is built
with `-ffp-contract=off`, so all three produce the same integers.

### Choosing the baselines

- **PSums.** This is the paper's best CP model. The pinned Gecode is built
  without MPFR and has no float power with a variable exponent, so r^d is
  implemented with `element` over precomputed powers. In the cross-check,
  it proves the nine instances with S ≤ 10 in 2 to 13 s and at most one of
  the three with S = 12 (q-s012-1, in 18 to 19 s, close to the 20 s limit).
  Whether those runs finish depends on machine load. In the preliminary
  run, it proves 2 of the 6 instances with S ≤ 30 and finds a solution on 3
  within 60 s. With stock MiniZinc 2.11.0, it also gives one wrong answer (see
  [Correctness](#correctness)). It is kept as a recorded variant and runs
  only up to S = 30.
- **Flow.** PSums closes a cycle through the normalisation Σ P = 1, around
  which interval propagation creeps in small steps. Flow drops the
  normalisation (u_0 = 1, a forward chain), states B ≥ Bl as one linear
  constraint on the unnormalised masses and takes the segment sums from
  tables. In the cross-check, it proves every small instance in at most
  1,002 nodes and 1.3 s including compilation, so it is the Gecode
  baseline. An earlier version took the segment sums from the closed forms,
  where cancellation near r = 1 made interval propagation fail at the root
  of a feasible instance.
- **Table.** This formulation is domain consistent on the switching points
  and the objective, which is the strongest plain propagation available,
  and it is the only plain way to state the problem for Chuffed, Huub and
  CP-SAT. MiniZinc builds it while flattening, and its time limit does not
  stop flattening, so the table runs only on instances with at most 10⁶
  policies. The prototype's table compiled in 23 s at 1.7 · 10⁵ policies
  and failed to finish within a minute at 2.0 · 10⁶.
- **Not built:** the paper's shaving procedures. The blackbox does the same
  shaving on Bl and Wq as propagation at every node, so a shaving baseline
  would mostly measure the search procedure.

The `relax_and_reconstruct` variant and parallel search from the usual model
checks are left out. This is a proof experiment, where large neighbourhood
search cannot prove optimality, and every run is single-threaded.

### The float printing workaround

Both float models first proved a worse policy optimal on q-s012-2 (13992,
where brute force gives 8013). The cause is MiniZinc. It writes FlatZinc
floats with 16 significant digits (`include/minizinc/values.hh` uses
`digits10 + 1`), and a double needs 17 to round-trip. MiniZinc derives a
domain for each defined float variable, for example lb(r^d · x) from a
table entry r^d = 71/70, and the printed bound can land just above what
the printed coefficients produce: 1.014285714285714 · 27.56195443738719 =
27.95569664363557 in double arithmetic, while the declared lower bound reads
27.95569664363558. Gecode's interval propagation then removes the true
solution.

`models/queue-float-common.mzn` works around this. `bounded_element` posts
the FlatZinc predicate `array_float_element` directly, with a declared
domain widened by a relative 10⁻¹². A plain `table[index]` always gets the
exact hull regardless of the declared domain, so the widening has to bypass
it. Once the index is fixed, the value is the table entry exactly. Any
MiniZinc float model whose bounds come from inexact constants is exposed to
this, and the failure is silent. Here it showed up only because the
cross-check compares every proof with brute force.

`software/minizinc` now carries the upstream fix, which prints the shortest
representation that reads back exactly (see "PSums and MiniZinc's float
printing" below). The widened domains stay, so the float models also give
the right answers with stock MiniZinc 2.11.0.

### The blackbox

`blackboxes/queue_bb.cpp` takes the switching points, wq and b, along with
the four parameters S, λ, μ and the scale as fixed variables. Let L be the
smallest policy in the box and U the largest:

```text
lb(wq) = W(L)   ub(wq) = W(U)   lb(b) = B(L)   ub(b) = B(U)
ub(k_i) = largest v with W(gmin_i(v)) <= ub(wq) and B(gmin_i(v)) <= ub(b)
lb(k_i) = smallest v with W(gmax_i(v)) >= lb(wq) and B(gmax_i(v)) >= lb(b)
```

Here gmin_i(v) fixes k_i = v and puts every other switching point at the
smallest value its bounds and the ordering allow, while gmax_i(v) puts them
at the largest. Each search is a binary search over the domain of k_i, so a call
costs O(N log S) evaluations of O(N) each. Each new bound reads a fixed
half of the input bounds, so the blueprint is exact and sparse:

```text
lb(wq), lb(b) <- lb(k_j) for all j        ub(wq), ub(b) <- ub(k_j) for all j
ub(k_i) <- ub(wq), ub(b), lb(k_j) j != i  lb(k_i) <- lb(wq), lb(b), ub(k_j) j != i
```

The exact blueprint cites at most N + 1 bounds for each new bound. The
dense default cites every bound of every variable. For Gecode, which ignores
reasons, the two differ only in subscriptions, and here every output depends
on a bound of every input either way.

## Instances

The paper's 300 instances were never published. `instances/generate.py`
redraws them with the paper's generator (Section 6.1), seeded per instance.
[SOURCES.md](SOURCES.md) has the details.

- `paper`: S in {10, 20, ..., 100}, 30 instances each, 300 in all, the size
  of the paper's set. `generate.py prepare` writes them to
  `instances/paper/` (not in git). The committed `instances/paper.csv`
  lists their parameters and policy counts, from 10 to about 2 · 10²⁷; 99
  of them have at most 10⁶ policies. The instances with indices 1 and 2
  are the prototype's 20, and those with indices 1 to 5 (50 in all) are
  the final grid's.
- `small`: S in {6, 8, 10, 12}, three each, at most 924 policies, committed
  in `instances/small/`. They are for brute force and the cross-check.

The preliminary run uses the prototype's 20 instances, with 10 to
6.8 · 10¹⁹ policies, of which 7 have at most 10⁶. They cover every capacity up to S = 100 and range from
instances every configuration proves at once (q-s010-1) to ones the float
models do not solve within the limit. With free
search, the blackbox proves all of them in under a second, so the larger
instance set of the final grid matters mostly for the float model and for
the paper's search. The final grid takes the first five instances per
capacity rather than all 300. That keeps it to one cluster run at 300 s
and still covers every capacity.

## Configurations

A configuration is a solver with either the model's search or free search.
Gecode runs only with the model's search because Gecode 6.6.2 accepts `-f`
but ignores it, so a free-search configuration would duplicate `gecode`.
In the preliminary run, every configuration runs every formulation its
solver supports:

| Configuration | Solver | Search | Formulations |
| --- | --- | --- | --- |
| `gecode` | Gecode 6.6.2 | model | flow, psums, table, bb, bb-dense |
| `chuffed`, `chuffed-free` | Chuffed 0.14.0 | model, free | table, bb, bb-dense |
| `huub`, `huub-free` | Huub with the blackbox proof of concept | model, free | table, bb, bb-dense |
| `cpsat`, `cpsat-free` | CP-SAT with the blackbox proof of concept, one worker | model, free | table, bb, bb-dense |

The table runs only on instances with at most 10⁶ policies, and PSums only
up to S = 30. Each run gets one thread and a memory cap of 8 GB on the
solver. The time limit is 300 s for the final grid and 60 s for the local
preliminary run. It includes compilation because MiniZinc's `-t` does not
stop flattening.

### The final grid

The final grid (run set `all`) locks one plain and one blackbox formulation
per configuration (`FINAL_MODELS` in `bench.py`), and keeps the dense
blueprint as the ablation that shows what the exact blueprint contributes.
Each locked formulation is the analysis's best variant in the preliminary
run: most instances proved, then lowest mean PAR2.

| Configuration | Plain | Blackbox | Ablation |
| --- | --- | --- | --- |
| `gecode` | flow | bb | bb-dense |
| `chuffed`, `chuffed-free` | table | bb | bb-dense |
| `huub`, `huub-free` | table | bb | bb-dense |
| `cpsat`, `cpsat-free` | table | bb | bb-dense |

- **Gecode, plain.** Flow and the table each prove 7 of 20 instances; flow
  is faster (811 s total against 843 s), and PSums proves 2. PSums and the
  table are dropped from the grid.
- **Chuffed, Huub and CP-SAT, plain.** The table is the only plain
  formulation they can run, and it still runs only up to 10⁶ policies.
- **Blackbox.** In every configuration the exact and dense blueprints
  prove the same instances, and the exact one has the lower total time:
  258.5 s against 258.6 s in Gecode, 7.9 s against 8.1 s in Chuffed with
  free search and 9.0 s against 11.4 s in Huub with free search. For CP-SAT
  with free search the difference (10.727 s against 10.730 s) is within the
  noise of its nondeterministic search.

## Running

Set up the stack first (see the top-level README). `install.sh` builds the
blackbox library and writes `models/blackbox_libs.mzn`, which holds its
absolute path and is not in git.

```sh
uv run python queueing/instances/generate.py prepare            # write instances/paper/; once per machine
nice -n 10 uv run python queueing/bench.py prelim --name prelim # the local preliminary run
uv run python queueing/analysis.py --name prelim --run-set prelim --report queueing/report/data
cd queueing/report && latexmk preliminary
```

The final grid runs on SLURM and is analysed from its own results:

```sh
uv run python queueing/bench.py final --name final --slurm      # add --dry-run to list the runs
uv run python queueing/analysis.py --name final --report queueing/report/final
```

`final` uses the `all` run set, at 300 s per run. Raw results go to
`results/<name>/<run set>/<configuration>/`. The analysis reads only the
run set it is given, so the final tables contain no preliminary runs.

## Analysis

`analysis.py` reads only the raw results. A run that `bench.py` does not
schedule (a table past 10⁶ policies, PSums past S = 30) counts as unsolved
at the limit, so every formulation is compared on the same instances. Only
the formulations a run set schedules are listed, so the final grid's
tables have no PSums rows. For each
configuration and formulation, it reports the instances proved and solved,
along with solve time, nodes and failures. Its outputs are:

- `summary.tex`: per solver, the best plain configuration against the best
  blackbox configuration. The best one proves the most instances, and a tie
  goes to the lower mean PAR2 (a proved run's time, twice the limit for any
  other run);
- `pairs.tex`: the like-for-like pairs (the same configuration, plain
  against blackbox), with the geometric means of the time, node and failure
  ratios over the instances both prove;
- `blueprint.tex`: the exact blueprint against the dense blueprint, per
  configuration;
- `configs.tex` and `runtime.pgf` (a scatter plot of the times per solver).

Before a ratio is taken, nodes and failures are floored at 1 and times at
0.01 s, so a proof at the root still counts.

## Results

These results are from the local preliminary run (`results/prelim/prelim/`):
the first two instances per capacity at 60 s, one run at a time under
`nice -n 10` on an Apple M1 Max shared with other work. The one-minute load
average, sampled every minute, had a median of 12.5 (4 to 252), and spot
checks showed the solver at about a full core. An orphaned solver from
another experiment also held one core for the whole run. The run also
included a `gecode-free` configuration, since dropped, which
performed the same search as `gecode`. At the limit, the paired runs
reached node counts up to a factor of 2 apart, but every run proved in both
or in neither, and no float-model proof took more than 21 s. No proof here was lost to
contention. The other 355 runs took 59 minutes. The final grid runs the same
configurations with the locked formulations and the blueprint ablation, on
50 instances at 300 s.

Best plain against best blackbox configuration per solver. Total time is
summed over all 20 instances, with the limit for an unproved or unscheduled
run. Nodes and failures are summed over the instances both prove, and the
time ratio is a geometric mean over them.

| Solver | Plain | Blackbox | Proved | Total time (s) | Time ratio | Nodes (sum) | Failures (sum) |
| --- | --- | --- | --- | --- | ---: | --- | --- |
| Gecode | flow | bb | 7 / 16 | 811 / 258 | 3.8 | 509,928 / 53 | 254,950 / 16 |
| Chuffed | table, free | bb, free | 7 / 20 | 847 / 8 | 11.5 | 53 / 69 | 0 / 11 |
| Huub | table, free | bb, free | 7 / 20 | 846 / 9 | 9.9 | n/a | 6 / 16 |
| CP-SAT | table | bb, free | 6 / 20 | 883 / 11 | 6.4 | n/a | 0 / 0 |

The like-for-like pairs (`report/data/pairs.tex`) agree. In Gecode, `bb`
proves 16 instances against 2 for `psums`; against `table`, which is domain
consistent, it explores about the same trees (node ratio 0.97) and is 9.1
times faster because it needs no table. The table compiles in 0.1 to 28 s
on the 7 instances it runs, and CP-SAT finds no solution from the table of
q-s020-1 (1.7 · 10⁵ policies) within the limit.

The blueprint ablation, with failures summed over the instances both prove:

| Solver | Search | Proved, exact / dense | Failures, exact / dense | Total time (s), exact / dense |
| --- | --- | --- | --- | --- |
| Gecode | fixed | 16 / 16 | 80,319 / 80,319 | 258.5 / 258.6 |
| Chuffed | fixed | 16 / 16 | 80,293 / 80,293 | 260.5 / 260.7 |
| Chuffed | free | 20 / 20 | 1,311 / 2,143 | 7.9 / 8.1 |
| Huub | fixed | 16 / 16 | 80,310 / 80,332 | 272.8 / 285.6 |
| Huub | free | 20 / 20 | 7,442 / 13,615 | 9.0 / 11.4 |
| CP-SAT | fixed | 18 / 18 | 63,373 / 63,373 | 138.0 / 138.4 |
| CP-SAT | free | 20 / 20 | 1,144 / 739 | 10.7 / 10.7 |

With the paper's search, most of the failures come from q-s070-2, which
takes about 79,000 in Gecode, Chuffed and Huub, and the fixed order leaves
conflict analysis little to change. With free search, the instances are
easy enough that compilation dominates the times, so the final grid has to
show whether halving the failures saves time.

Huub reports failures but no nodes. CP-SAT's failures are its conflicts
and its nodes are its branches; the preliminary runs predate the patch
that adds node reporting, so they record no nodes for CP-SAT. On the 6
instances CP-SAT proves with the table, neither the table nor the blackbox
needs a single conflict.

## Correctness

`make -C queueing check` runs all of the following:

- **The evaluation.** `evaluate.stable` reproduces the paper's worked example
  (S = 6, N = 3, λ = 15, μ = 3: optimum Wq = 0.306323 at Bl = 0.32) and
  agrees with exact rational arithmetic on random policies.
- **Monotonicity.** Wq and B, real and scaled, never decrease when one
  switching point increases. The test is exhaustive over a grid of λ, μ and
  S ≤ 12 (508,625 steps), plus random policies up to S = 200. With
  `QUEUEING_FULL=1` it covers S ≤ 16 (9,663,225 steps).
- **The library.** Built from source with CMake, it returns exactly
  `stable`'s integers, reproduces the paper's shaving example and, on 3,000
  random boxes, is sound against brute force and matches a naive restatement
  of its rule. Every new bound still follows when every bound outside its
  exact reason is relaxed, and, iterated with the ordering, it fails on
  every box without a solution. It rejects malformed input.
- **The models.** Every table row equals `stable`'s integers on every policy
  of the small instances, and every formulation outputs the switching points
  that the validator needs.
- **The data.** The instances regenerate byte for byte, and `brute.py` finds
  the same optima in model arithmetic and in exact arithmetic.
- **The analysis.** On synthetic results, it flags a rising objective,
  differing proved optima, a solution better than a proved optimum,
  an unsatisfiable claim and invalid or missing runs.
- **`crosscheck.py`.** Runs the small instances in every configuration
  with every formulation it supports, at 20 s each, through `bench.py` and
  the collector. Every proved optimum must equal
  `brute.py`'s, every instance must be proved somewhere, no solution may
  beat brute force and every solution must pass the validator. In the latest
  run on the pinned stack, every proved optimum equals brute force and
  every solution validates. The only runs without a proof are PSums, which
  reaches the limit on q-s012-2 and q-s012-3. On a busier machine, earlier
  runs also left PSums at the limit on q-s010-2 and q-s012-1.

`validate.py` checks every solution in exact rational arithmetic, straight
from the birth-death chain and the instance file, with no MiniZinc and none
of `evaluate.py`. It checks that the switching points increase within
0 .. S − 1, that B ≥ Bl exactly and that the reported objective is
ceil(10⁶ Wq). Where 10⁶ Wq lies within 10⁻⁴ of an integer n, it accepts n
and n + 1, as the models compute in double precision.

### PSums and MiniZinc's float printing

With stock MiniZinc 2.11.0, Gecode reports the PSums model unsatisfiable on
q-s012-3, where the optimal policy (0, 6, 8, 11) has waiting time 195441.
The cause is the same float-printing issue as above, in a constraint the
workaround does not reach. One linear equation of the flattened model has
the coefficient −r = −47/48 and the constant −517/48, which MiniZinc prints
as −10.77083333333333. That rounded constant alone is enough to exclude the
optimum. Gecode is sound with respect to the FlatZinc it receives. The
upstream fix (MiniZinc commit 5bd157a, PR #1129) prints floats exactly but
is not in a release yet. `software/minizinc` carries it as a backport
(`software/minizinc-float-printing/`), and with it Gecode finds 195441.

`tests/psums-q-s012-3.mzn` fixes the first three switching points of the
optimum and bounds the waiting time by 195441. With stock 2.11.0, Gecode
reports it unsatisfiable in under a second. `test_psums_finds_the_optimum`
checks that Gecode finds the optimum, so it fails if the backport is lost.
The cross-check and the analysis treat any claim of unsatisfiability as
wrong. The preliminary runs used stock 2.11.0, so their PSums proofs can
be wrong.

The rounding removes solutions; it never adds them. Every PSums solution
still passes the exact validator, but with this compiler a PSums proof of
optimality can be wrong. Exact printing does not remove the risk entirely,
since MiniZinc derives bounds with round-to-nearest arithmetic, so the
widened lookups stay. The flow model avoids the closed forms and is correct
on every cross-check and benchmark instance. That is evidence, not proof,
that it is sound.

## Differences from the prototype

The prototype is `blackbox-showcases/09-queueing-control`.

- The final grid takes the first five paper-sized instances per capacity
  (50 in all), instead of the prototype's 20 (the first two per capacity).
  The local preliminary run uses those 20.
- Runs go through mzn-bench and `common/` instead of the prototype's runner,
  with a limit of 300 s on SLURM and 60 s locally instead of 15 s.
- The validator uses exact rational arithmetic. The prototype's validator
  checked against `evaluate.stable` and a floating-point linear solve.
- The table runs up to 10⁶ policies, and PSums up to S = 30. The prototype
  ran PSums up to S = 20 and the table wherever it compiled within a minute.
- The models output the switching points as JSON, which mzn-bench records
  and the validator needs.

## Limitations

- **The preliminary run is small and the machine was shared.** It has 20
  instances at 60 s, on a machine with other work running. The cluster run
  will settle the times.
- **The final grid is a subset.** It runs 50 of the 300 paper-sized
  instances, the first five per capacity, so its proof counts are out of
  50, not 300 as in the paper.
- **Compilation dominates the blackbox's times.** With free search, every
  instance takes under a second, mostly compilation, so the time ratios
  against the table measure the table's compilation more than its search.
  The comparison with the float model rests on the 7 instances flow proves.
- **The preliminary PSums proofs can be wrong** (see
  [Correctness](#correctness)). They ran on stock MiniZinc 2.11.0. Their
  solutions are validated exactly, but their proofs of optimality rest on
  printed constants. The pinned compiler now prints floats exactly.
- **Gecode has no free search.** `-f` does nothing in Gecode 6.6.2, so the
  grid runs Gecode with the model's search only.
- **Effort statistics are incomplete.** Huub reports no nodes, and neither
  did CP-SAT in the preliminary runs. CP-SAT with free search is not
  deterministic.
- **The instances are redrawn.** They follow the paper's generator but are
  not its instances, so the counts are not comparable one-to-one with its
  238 of 300 proofs in 10 minutes.
- **Not done:** the design problem of Terekhov, Beck and Brown (AAAI 2007),
  whose back-room staffing `evaluate.back_room` computes, though it has no
  models or runs, and the paper's shaving procedures.
