# A ReLU network as a constraint

In Empirical Model Learning (EML; Lombardi, Milano and Bartolini, AIJ 2017),
a trained neural network becomes one constraint of a combinatorial model. In
plain MiniZinc, the network has to be decomposed neuron by neuron: a linear
sum, a ReLU and, for an integer network, a floor division per neuron. A
blackbox propagator can instead evaluate the whole network in one call. The
question is whether that beats the strongest decomposition in the same
solver, and whether the gain comes from stronger reasoning or only from
cheaper evaluation.

The problem is thermal-aware job scheduling. A processor runs one job per
control step. At each step it chooses the job, a frequency level (0 to 20)
and a fan level (0 to 10). An integer ReLU network predicts the temperature
after the step from the temperature before it, the level, the fan, the job's
activity and the ambient temperature:

```
theta[t] = net(theta[t-1], level[t], fan[t], activity[job[t]], ambient[t])
```

Every temperature must stay at or below a limit, the fans share a budget and
the level may change by at most 6 between steps. The objective is to
maximise the total level. The prediction chains over the steps, as in Lam et
al. (CP 2020), so this is an EML-style variant of the dispatching problem of
Bartolini et al. (AAAI 2012), not a reproduction of it.

This experiment is ported from the showcase study
(`blackbox-showcases/study/relu`); [Differences from the study](#differences-from-the-study)
lists what changed.

## Layout

```
models/            relu.mzn (shared), the decompositions, the blackbox variants and the search
blackboxes/        nn_core.hpp and nn_bb.cpp, the network blackbox library (built by install.sh)
nets/              the five trained integer networks
instances/         <net>/*.dzn, generate.py, neuron-stats.json, optima.csv
train/             train_nets.py, which trained the networks
bench.py           runs the run sets or the final grid (locally or on SLURM), or only the runs the study lacks
study.py           imports the study's runs and checks that they match this experiment
optimum.py         exact optima by dynamic programming, the reference for every check
validate.py        the validator the collector runs on every solution
analysis.py        builds the tables and figure from the raw results only
crosscheck.py      runs every model and solver on small instances against the dynamic program
tests/             unit tests, data checks and the incomplete-blueprint control
report/            the preliminary report (preliminary.tex) and its generated data
```

## Models

`models/relu.mzn` defines the problem, the domains and the static bounds;
each wrapper states one step's network constraint. Every model uses the same
search, `models/search-step.mzn`, which works step by step like a
controller: the job, then the highest level, then the lowest fan.

Each instance carries offline bounds that every model receives: the lowest
temperature reachable after each step and the exact range of every
pre-activation over the step's input box. That box spans temperatures from
the lower bound to the limit together with every level, fan and activity,
with the ambient temperature folded into the bias. `instances/generate.py`
finds both by enumerating every integer point of the box, up to about 2
million per step. These bounds are tighter than the interval or LP bounds of
Tjeng et al. (ICLR 2019). A neuron that is constant on the box is folded
into the next layer's bias, in the decompositions and in the blackbox
library alike. Few neurons are stable because the box spans every level and
fan. On h32x3-c6a, 17 of 576 are constant and 41 are stably active
(`instances/neuron-stats.json`).

### Decompositions

`relu-neurons.mzn` states each neuron after folding: a stably active neuron
as `h = floor(z / 2^s)` and an unstable one with one of three ReLU
encodings, all using the static bounds as domains.

- **dec-max** (`relu-dec-max.mzn`): `z` as a variable, `r = max(0, z)` and
  `h = floor(r / 2^s)`. This is how Lam et al. state ReLU in Gecode.
- **dec-qmax** (`relu-dec-qmax.mzn`): `q = floor(z / 2^s)` on the linear
  sum, then `h = max(0, q)`, which computes the same function without a
  variable as wide as `z`.
- **dec-bigm** (`relu-dec-bigm.mzn`): `q` as in dec-qmax, a phase Boolean
  `a` and the big-M formulation `h >= q`, `h <= q - lb(q)(1 - a)` and
  `h <= ub(q) a` (Fischetti and Jo, Constraints 2018).

The two inequalities of each floor division are written in different forms
on purpose. If they are written symmetrically, MiniZinc's common
subexpression elimination introduces the linear sum as a variable millions
of values wide. In Chuffed, every move of its bounds creates a new lazy
literal (583,000 Boolean variables in 10 s on h16x2-p4a). Writing them
asymmetrically reduced the literal count by a factor of about 2.5 and raised
Chuffed's node rate by a factor of about 4.

The study chose each solver's baseline on 12 instances of 2 to 4 steps at
30 s:

- **Gecode: dec-max.** dec-max and dec-qmax explore identical trees, and
  dec-max is about 25% faster. Because Gecode has no LP and the big-M
  constraints only propagate bounds, dec-bigm needs up to 25 times more
  nodes and fails to prove 4 of the 12.
- **Chuffed: dec-qmax with `--lazy false`.** With lazy literals, every
  decomposition stalls at 150 to 460 nodes/s and proves only the 2-step
  instances. With lazy literals off, dec-qmax runs 15 to 50 times faster
  (h16x2-t3a: 1.3 s instead of 19.5 s), while dec-bigm finds no solution in
  20 s.
- **Huub and CP-SAT: dec-qmax and dec-bigm.** In Huub, every encoding times
  out on 3-step instances and dec-qmax gets furthest. CP-SAT has an LP
  relaxation, so dec-bigm may be its strongest model. Both models run in
  both solvers, and the analysis takes the better one per instance set.

### Blackbox variants

`blackboxes/nn_bb.cpp` implements one propagator per step over
`[theta_next, theta, level, fan, activity]`. Each step passes its own
network text (with the ambient temperature folded in) together with the
step's static bounds, so the library folds the same neurons as the
decompositions. The models call `blackbox_bounds` directly because a
bodyless `minizinc_bounds_propagator` cannot pass per-step data.

- **bb-interval**: computes the output bounds by interval arithmetic,
  intersecting each pre-activation with its static bounds. This is the
  decompositions' forward reasoning in one call. The decompositions also
  propagate back from the temperature limit to the inputs, which
  bb-interval does not, so Gecode explores fewer nodes with them (h8x2-t3a:
  18,889 against 32,071).
- **bb-linear**: computes the output bounds by back-substitution through a
  linear relaxation of every ReLU, layer by layer (DeepPoly, Singh et al.,
  POPL 2019; CROWN, Zhang et al., NeurIPS 2018), intersected with the
  interval bounds.
- **bb-linear-back**: adds one backward pass to bb-linear. With
  `L(x) <= y <= U(x)` as the linear forms of the output bounds,
  `L(x) <= ub(y)` and `U(x) >= lb(y)` tighten each input.
- **value** (`relu-value.mzn`): a value propagator that computes the exact
  output once the four inputs are fixed.

The variants separate three effects: one call instead of many small
propagators (bb-interval, value), tighter output bounds (bb-linear) and
tightening the inputs against the output (bb-linear-back).

The relaxation of `h = floor(max(0, z) / S)` on `z` in `[l, u]` uses the
chord of `max(0, z)` divided by `S` as the upper bound, and either
`(z - S + 1) / S` or the constant `floor(max(0, l) / S)` as the lower bound,
chosen by the CROWN rule. The library computes in long double (double on
arm64) and widens every real bound by `1e-7 |x| + 1e-5` before rounding it
inward. All true values are integers, so rounding loses nothing.

The reason blueprint makes the output depend on every input bound, and in
bb-linear-back it makes each input depend on the output and every other
input. Chuffed builds each explanation from the current bounds of the
blueprint variables in variable order, so the output comes first and each
input is tightened using only bounds already returned and the given bounds
of the later variables. The unit test checks every changed bound against
that exact explanation.

### Variants tried and not kept

- A search over the levels first (`search-levels.mzn` in the study). The
  step search (the controller order) was as good or better.
- dec-max and dec-bigm in Chuffed. dec-qmax was best both with and without
  lazy literals.
- Chuffed's `--eager-limit` (0 and 100,000) and `--prop-fifo`, which made no
  difference to the decompositions, and `--learn false`, which made them
  worse. This build of Chuffed has no `--mip` or `--exclude-introduced`.
- Huub's `--int-eager-limit`, which its solver configuration cannot pass.
- Shaving (bisecting each input with the network, prototype 07). It lost
  clearly at 5,000 nodes/s.
- Restarts in Gecode. The step search uses a fixed order with branch and
  bound, so restarts without learning only repeat the same tree.

## Networks and instances

There is no released benchmark of ReLU networks in CP models, and none of
EML (see [SOURCES.md](SOURCES.md)). The networks and instances are
synthetic, generated by seeded scripts and committed.

`train/train_nets.py` trained five integer networks on a lumped thermal
model and quantised them exactly. All weights are integers and every
intermediate value stays below 2^26, so Chuffed's 32-bit integers suffice:

```
z1 = W1 x + b1             h1 = floor(max(0, z1) / 2^s1)
zk = Wk h(k-1) + bk        hk = floor(max(0, zk) / 2^sk)     k = 2..L
v  = w . hL + b            theta_next = theta + floor(v / 2^s_out)
```

| net | hidden layers | seed | integer MAE (0.1 °C) |
|-----|---------------|-----:|---------------------:|
| h8x2 | 8, 8 | 11 | 1.22 |
| h16x2 | 16, 16 | 7 | 0.77 |
| h32x2 | 32, 32 | 13 | 0.95 |
| h16x3 | 16, 16, 16 | 17 | 0.92 |
| h32x3 | 32, 32, 32 | 19 | 0.67 |

The target's standard deviation is 32.9, so each network is accurate to
about 3% of that. The networks are committed rather than retrained because
floating-point training can drift between numpy versions.

`instances/generate.py` writes one instance set per network from the same
specs, so a spec gives the same jobs, ambient profile and limits for every
network. There are two families:

- **dispatch** (`p*`): the job order is a decision.
- **control** (`c*`): job t runs in step t, and only the levels and fans are
  chosen.

The suite has 15 instances: h8x2 p3a, p4a, c5b and c6a; h16x2 p3b, p4b, c4b
and c6b; h32x2 p4a and c5a; h16x3 p3a and c4a; h32x3 p4b, c5b and c7a. They
cover every network and both families, from 3-step instances that every
configuration proves to 6- and 7-step ones that nothing proved in the
study's pilot. Difficulty grows much faster with the number of steps than
with network size: with the job order free, 5 steps were out of reach for
every configuration at 30 s. The `t*` instances exist only for the
cross-check. `generate.py --list` prints every spec.

The instances are committed, and the check regenerates them and compares
them with the committed files:

```sh
uv run python relu/instances/generate.py --check
```

## Configurations

`bench.py` has two preliminary run sets, each with one time limit, and the
final grid:

| command | run set | instances | cells | limit |
|---------|---------|-----------|-------|-------|
| `main`, `all`, `gaps` | `main` | the 15 | every cell of `CELLS` | 50 s |
| `long`, `all`, `gaps` | `long` | the study's decisive pairs | every cell of `LONG` | 300 s |
| `final` | `main` | the 15 | the locked variants of `FINAL_MODELS` | 300 s |

A configuration is a solver with the step search (`-step`) or with free
search (`-free`). Each configuration runs the following models:

| solver | configurations | models |
|--------|----------------|--------|
| Gecode | `gecode-step` | dec-max and the four blackbox variants |
| Chuffed | `chuffed-nolazy-step`, `chuffed-nolazy-free` | dec-qmax |
| Chuffed | `chuffed-step`, `chuffed-free` | the four blackbox variants |
| Huub | `huub-step`, `huub-free` | dec-qmax, dec-bigm and the four blackbox variants |
| CP-SAT | `cpsat-step`, `cpsat-free` | dec-qmax, dec-bigm and the four blackbox variants |

Gecode has no free search. `chuffed-nolazy` is Chuffed with `--lazy false`.
The blackbox models cannot run with that flag because their explanations
need lazy literals, so they run with Chuffed's default. Chuffed's pair is
therefore not quite like for like: it compares the best setting of each
side.

With the step search and a 300 s limit, the `long` run set reruns whichever
side of each pair (the best plain model against value) did not finish within
50 s in the study.

### The final grid

`bench.py final` runs each configuration with one plain and one blackbox
variant, locked from the preliminary `main` run set (50 s) by the analysis's
rule: most instances proved, ties broken by mean PAR2. Its run set is also
named `main`, so the analysis reads it unchanged. Every run has a 300 s
limit, compilation included, so `long` has no counterpart; a second pass at
300 s would repeat the same runs.

| configuration | plain | blackbox | why |
|---------------|-------|----------|-----|
| Gecode, step | dec-max | value | dec-max is the study's baseline. value and bb-interval prove 12; value has the lower PAR2 (23.6 s against 26.9 s). |
| Chuffed, step | dec-qmax, `chuffed-nolazy-step` | value, `chuffed-step` | dec-qmax without lazy literals is the study's baseline. value proves 14, bb-interval 13. |
| Chuffed, free | dec-qmax, `chuffed-nolazy-free` | bb-interval, `chuffed-free` | bb-interval and bb-linear prove 13, value 12; bb-interval has the lower PAR2 (18.0 s against 22.3 s). |
| Huub, step | dec-qmax | value | Both plain models prove 3, and dec-qmax has the lower PAR2. Every blackbox proves 12; value has the lowest PAR2 (21.9 s against 22.5 s for bb-interval). |
| Huub, free | dec-qmax | value | Both plain models prove 2, and dec-qmax has the lower PAR2. value proves 14, the others 12. |
| CP-SAT, step | dec-bigm | bb-interval | dec-bigm proves 5, dec-qmax 4. bb-interval and value prove 11; bb-interval is 0.05 s ahead on PAR2. |
| CP-SAT, free | dec-bigm | bb-linear-back | dec-bigm proves 3, dec-qmax 2. bb-linear-back proves 8, the other blackboxes 5. |

Chuffed's plain side runs with `--lazy false` and its blackbox side with
lazy literals, as in the preliminary runs, so each side gets its best
setting. The four blackboxes are alternatives rather than an ablation, so
the final grid keeps only the locked one per configuration. The Huub and
CP-SAT ties on the blackbox side are within a second of PAR2 at 50 s, and
the final runs may well order them differently.

Every run gets one thread and a 4 GB memory cap. The largest model, a
decomposition of h32x3 over seven steps, stays far below that cap.

### Runs reused from the study

The study already ran much of the `main` run set in campaign 1 (at 50 s)
and all of the `long` run set in its second pass (at 300 s). They ran on the same
machine with the stack pinned in `software/`: MiniZinc 2.11.0, Chuffed
0.14.0 and the Huub and CP-SAT proofs of concept. For Gecode, the study used
6.6.1, whereas `software/` pins 6.6.2 (none of the remaining runs use
Gecode). The two versions explore the same search trees here. In the
cross-check, every Gecode run that finishes under one finishes under the
other, with the same nodes, failures and solutions. The study's runs
are imported rather than repeated. For every file a record names, `study.py`
checks that the study's copy still has the digest recorded at run time. It
also checks that each model matches this experiment's copy (apart from
comments, layout and the line naming the blackbox library) and that each
network and instance file is identical. For the blackbox library, it checks
that the binary was built after its sources last changed, and that the
sources are, apart from comments and layout, the ones this experiment's
blackbox started from (`study.py` records their digests).

`bench.py gaps` runs the rest, all in `main`:

- Chuffed's step search with bb-linear, and its free search with bb-interval
  and bb-linear (the study ran only the extremes there);
- Huub on every instance and model the study left out (it ran dec-qmax and
  value on 10 of the 15 instances);
- CP-SAT likewise (it ran dec-qmax, dec-bigm and value on the same 10).

These runs used the same machine on 4 December 2026, four at a time, and
started once the load average had dropped below 6 (5.8 at the start).

The analysis joins the two sets, and its `source` column records where each
run came from. For runs shorter than 10 s, the study timed each run three
times and kept the median; it recorded no peak memory. Its records keep each
solution's objective but not its variable values, so the validator that ran
during the study is the only check on those solutions.

## Running

Set up the stack first (see the top-level README). `install.sh` builds the
blackbox library and writes `models/blackbox_libs.mzn`, which holds its
absolute path and is not in git.

```sh
uv run python relu/study.py                          # import the study's runs
uv run python relu/bench.py gaps --name prelim --jobs 4
uv run python relu/analysis.py --name prelim --report relu/report/data
cd relu/report && latexmk preliminary
```

The final grid runs on SLURM and is analysed without the study's runs,
which are at 50 s:

```sh
uv run python relu/bench.py final --name final --slurm
uv run python relu/analysis.py --name final --no-import
```

`study.py --from <results directory>` reads the study's records from another
location. `bench.py all` runs the whole preliminary grid, `bench.py <run set>`
runs one run set, and `--dry-run` prints what it would run. Raw results go to
`results/<name>/`, and the analysis writes its CSVs
next to them.

## Correctness

The reference for every optimum is `optimum.py`, a dynamic program that
shares no code with the models. The network's only state is the
temperature, so a partial schedule is summarised after each step by the jobs
used, the temperature, the fan used and the last level. Two partial
schedules with the same summary have the same feasible completions, so only
the one with the larger total needs keeping. The program evaluates the
network with the integer weights of `nets/<net>.json`, as `validate.py`
does, and solves each suite instance in under 2 s. Its optima are in
`instances/optima.csv`.

`make -C relu check` runs all of the following:

- `tests/test_nn.cpp` on each network: checks that the C++ forward pass
  agrees with the training code on 500 samples, folding the ambient
  temperature changes nothing, the folded network is exact on every point of
  random boxes and interval and linear bounds contain every point. Every
  bound changed by bb-interval, bb-linear or bb-linear-back is re-derived
  from its explanation alone, and every point of the explanation box is
  enumerated to confirm that no solution is cut.
- The library check: tests the installed library (the one the models load)
  against the network in value mode and in bounds mode.
- The data check: verifies that the test instances regenerate byte for byte.
- The dynamic program: verifies `optimum.py` against exhaustive enumeration
  on h8x2-t2a, and compares its optima against the study's proved optima and
  `instances/optima.csv`.
- The validator: verifies that `validate.py` accepts a known solution and
  rejects perturbed solutions as well as a solution checked against the
  wrong network.
- `crosscheck.py`: runs the `t*` instances through `bench.py` and the
  collector with every model and configuration at 20 s. Every proved optimum
  must equal the dynamic program's, every solution must pass the validator
  and every model of every t2a instance must be proved by some
  configuration.
  Gecode must explore the same number of nodes with dec-max and dec-qmax,
  and no more than with bb-interval, because the step search uses a static
  order and the decompositions' extra backward propagation can only remove
  nodes.
- The control: with a blueprint that leaves out every input bound except the
  temperature's (`tests/relu-bb-incomplete.mzn`), Chuffed, Huub and CP-SAT
  must each give a wrong answer. They do: Chuffed and CP-SAT report invalid
  solutions on all three instances, while Huub reports invalid solutions on
  two and reports the third (h8x2-t4c) unsatisfiable. All three therefore
  build their explanations from the blueprint.

`validate.py` recomputes every temperature with the unfolded network from
`nets/<net>.json` and checks the permutation, the domains, the fan budget,
the ramp, the limit and the objective. The analysis runs `validate.py` on
every solution of every run and fails if two runs prove different optima, if
a proved optimum differs from the dynamic program's or if any run finds a
schedule better than the optimum.

## Differences from the study

- The solver grid is complete: every solver runs each of its candidate
  baselines and every blackbox variant on every instance, with both
  searches. The study ran Huub and CP-SAT on 10 of the 15 instances with
  the best plain models and value only, and left out bb-linear and some
  free-search variants in Chuffed. The study's runs are reused (see
  [Runs reused from the study](#runs-reused-from-the-study)).
- Optima are checked against an independent dynamic program, not only
  against agreement between solvers.
- The blackbox library is built by CMake's Release build (`-O3 -DNDEBUG`)
  instead of the study's Makefile (`-O3`). The library has no assertions, so
  the binaries do the same work, and `study.py` checks that the sources are
  the same.
- The cross-check runs through the campaign's own path (bench.py, mzn-bench
  and the collector) instead of a separate script, and adds the
  incomplete-blueprint control.
- The study reported that Gecode explores the same number of nodes with
  the decompositions as with bb-interval. That holds for dec-max against
  dec-qmax, but bb-interval needs more nodes (see
  [Blackbox variants](#blackbox-variants)), and the cross-check tests the
  inequality instead.
- New short runs are not repeated. The study repeated runs under 10 s three
  times and found them deterministic in nodes.

## Limitations

- **The instances are easy for a dedicated algorithm.** The dynamic program
  solves every suite instance in under 2 s, the 20-step c20a in about 15 s
  and p6a in about 19 s. This works because the network's only state is
  one temperature, so the number of reachable states stays small. The
  experiment compares encodings within each CP solver, which answers our
  question, though a reader may still ask why one would use CP at all.
  Instances that keep the network and break the dynamic program (for example
  several cores coupled through their neighbours' temperatures, as in the
  EML problem on the Intel SCC) are future work.
- **Chuffed's two sides run with different lazy settings.** The best
  decomposition needs `--lazy false`, and the blackbox cannot run with it.
  Each side gets its best setting, which favours neither, though the two
  sides do not share one setting.
- **The networks are small and synthetic.** They have 8 to 32 neurons per
  layer, compared with hundreds in verification benchmarks, and were trained
  on a simulator rather than on measurements. Public ReLU networks
  (HD-MILP-Plan, ACAS Xu) are float networks for other tasks and quantising
  them would change the function they compute.
- **Difficulty comes mostly from the search over steps, not from the
  network.** Instances become hard at 5 to 7 steps regardless of network
  size, which limits how far the suite scales with the network.

## Results

Preliminary results are in `report/preliminary.tex`. With the grid complete
(616 runs, 50 s per run in `main`), the best blackbox proves 12 of the 15
instances in Gecode against 8 for the best decomposition, 14 against 5 in
Chuffed, 14 against 3 in Huub and 11 against 5 in CP-SAT. The best blackbox
is value in Gecode, Chuffed and Huub. In CP-SAT, bb-interval and value both
prove 11, and bb-interval is ahead on PAR2 by 0.05 s.

The gain comes from cheaper evaluation rather than stronger reasoning. In
Gecode, value explores about twice as many nodes as dec-max at 13 times its
node rate. The relaxations help only in CP-SAT with free search, where
bb-linear-back proves 8 instances against 5 for bb-interval and value. That
is still fewer than the 11 bb-interval proves with the step search.

These numbers are preliminary. The final runs will be on the SLURM cluster.
