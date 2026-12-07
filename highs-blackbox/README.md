# HiGHS with and without blackboxes

The other solvers in this repository are CP and LCG solvers, and each of them
runs a blackbox as a propagator. This directory asks the same question of a
MIP solver: does HiGHS solve the experiments' problems better with the
blackbox than with the best plain MiniZinc model it can run? HiGHS with
blackbox support is a local patch, described in the top-level README under
"HiGHS with blackbox support". As everywhere in this repository, HiGHS with
the blackbox is compared only with HiGHS without it.

A MIP solver is a different host for a blackbox. The LP relaxation gives
HiGHS a bound that no CP solver here has, and the blackbox contributes
nothing to it. It adds no rows, only bound changes during propagation and a
check of each candidate solution. Where the plain model's LP bound is what
closes the search, the blackbox can only cost time. Where the plain model
needs a large linearisation, such as a table with one binary per tuple, the
blackbox replaces it with a few integer columns.

## Layout

```text
tests/run_toys.sh    toy blackboxes through MiniZinc: HiGHS with the blackbox, HiGHS on a plain model, Gecode
tests/testbb.c       the toy library: prodle (bounds, x * y <= k) and scramble (value)
tests/test_analysis.py   unit tests of the comparison on small tables
extract.py           one experiment's HiGHS runs as a common table, through the experiment's own loader
analysis.py          the checks, the comparison and the ablation over every experiment
report/data/         summary.tex for the common report (analysis.py --report)
results/<name>/      the extracted tables and summary.md (gitignored)
```

`make highs-blackbox-check` runs the toys and the unit tests. `software/check.sh`
runs the C API test against brute force.

## How the experiments run HiGHS

HiGHS ignores search annotations, so each experiment has one HiGHS
configuration, `highs`, which runs every plain model the experiment has that
the linear library can compile, and every blackbox model. A model that suits
a CP solver need not suit a MIP solver, so `highs` runs them all and the
analysis picks HiGHS's best by the rule the experiments use: most instances
proved, then mean PAR2. Where nothing is proved, the variant that ends with
the best objective on the most instances wins.

The ablation flips the default explanations of one kind of blackbox
(`MZN_MIP_BLACKBOX_REASONS`). `highs-noreason` runs the bounds blackboxes
without explanations, and `highs-allreason` runs the value blackboxes with
them (ReLU's `value` and the wind farm). By default HiGHS explains bounds
blackboxes from their reason blueprints and does not explain value
blackboxes.

| experiment | HiGHS run sets | plain models HiGHS runs | not run under HiGHS |
| --- | --- | --- | --- |
| transitions | `highs-ari18r`, `highs-ari15`, `highs-sine` | table, pwl | |
| relu | `highs` | dec-max, dec-qmax, dec-bigm | |
| energy | `highs` | table, altopt, altvars | |
| packing | `highs`, on its own instances | so-split, lb-disj, cheb-shell, so-interval | |
| dispersion | `highs` | tuple | native, Gecode's own constraint |
| queueing | `highs` | table | flow and psums, quadratic float constraints |
| lp-relaxation | `highs` | plain, rootcut | |
| planning-scheduling | `highs` | plain, rootcut | |
| windfarm | `bench.py windfarm highs` | none | |

Packing runs HiGHS on Gecode's instances shifted to smaller sizes, since
HiGHS does not finish the root node on Gecode's larger ones. Gini and Spread
has no HiGHS run: its models leave variables unbounded, and the linear
library needs a finite bound for each big-M constraint. Running it would
need a change to the models.

Each experiment's cross-check runs HiGHS on its small instances, and the
transitions and ReLU cross-checks also run HiGHS in their controls, with a
deliberately incomplete blueprint that must make some run fail.

## The baselines

The plain models were written for CP solvers, and for most experiments the
literature has a MIP formulation that we did not try. The plain HiGHS
baseline is the best of the models in the table above, not the best MIP
formulation there is:

- ReLU's `dec-bigm` is the big-M formulation with bounds from interval
  arithmetic, as in Fischetti and Jo (2018). Anderson, Huchette, Ma,
  Tjandraatmadja and Vielma (2020) give stronger formulations, and bound
  tightening by optimisation would tighten the big-M constants.
- For p-dispersion with distance constraints, the problem here, Ploskas et
  al. (2023) give two ILP models: an extension of Kuby's big-M model and one
  based on the formulation of Sayah and Irnich. Both are far smaller than the
  tuple set, which MiniZinc linearises with one binary per tuple.
- The energy, packing, transitions and queueing models were written for CP
  solvers, and no MIP formulation from the literature was tried for them.
  For energy and the transitions, that would be a time-indexed model.
- The LP relaxation and planning and scheduling models are already linear,
  and HiGHS solves them as the MIPs they are.

A paper that reports these results has to say that the plain baseline is the
strongest model the experiment has, not the strongest MIP model.

Peak memory is the headline measure for p-dispersion, and for HiGHS it is
incomplete. The harness measures the solver process. For HiGHS, MiniZinc
linearises the tuple set while it compiles, before the solver starts, and on
the smallest published instance the compiler passed 6 GB within two minutes.
That memory is not in the results. Locally only the time limit stops such a
run; on SLURM the job's memory request does.

## Running

The preliminary HiGHS runs are each experiment's HiGHS run set:

```sh
source ./env.sh
uv run python relu/bench.py highs --name highs --jobs 2
uv run python transitions/bench.py highs-ari18r --name highs --jobs 2
(cd windfarm && uv run python bench.py windfarm highs)
uv run python highs-blackbox/analysis.py --name highs --report
```

`analysis.py` extracts every experiment's runs under that name through the
experiment's own loader and validator, so every solution is checked as in
the experiment's own analysis. It fails if a run is invalid or failed, or if
two runs prove different optima for an instance.

The HiGHS part of the final grid is `bench.py final-highs` in each
experiment of the final grid, a job set of its own after the main grid (see
the top-level README, "The final runs").

## Results

These are preliminary runs on a laptop with ten cores, each solver on one
thread under `nice -n 10`, while seven to twelve other solver processes ran.
The times are noisy and only a guide; the node counts and the objectives are
not affected. The final numbers come from the cluster. No run was invalid, and
no two runs proved different optima for an instance.

HiGHS with a blackbox proves more than plain HiGHS nowhere. Where it helps,
it finds better solutions on instances that neither proves:

- On the transitions (60 s, 20 s for the ari15 instances), no HiGHS run
  proves an instance. The plain table and piecewise-linear models each find
  a tour on one of the 22 instances, a different one, and the
  piecewise-linear blackbox on 15 with explanations and on 12 without. On
  the two instances where a plain model finds a tour, its tour is the
  shorter one.
- On ReLU (50 s, 15 networks), the best plain model, `dec-bigm`, and the
  best blackbox model, `value`, each prove three. Without explanations,
  `bb-linear-back` proves five, the most of any variant. On the larger
  networks the blackbox models end with much better incumbents: on
  `h32x2-c5a` they reach 62 to 66, against 35 for `dec-bigm`.
- On energy (60 s), no HiGHS run proves an instance. The table model with
  the blackbox finds a solution on 16 of the 17 instances and plain table on
  14. On the packing instances the blackbox gives the better or equal
  solution on all but one, and it is the only one with a solution on the
  three random instances. On the scheduling instances plain table gives the
  shorter schedule on all six, and the blackbox finds none on one.
- On the LP relaxation (60 s, the instances from cb1 and gap9 to gap12),
  plain HiGHS proves all 50 instances with a mean PAR2 of 5.6 s. The
  blackbox without its root cut proves 47, about 5.5 times slower on the
  instances both prove, with half the nodes. HiGHS's own LP is the stronger
  relaxation here, and the blackbox duplicates it at a cost.
- On planning and scheduling (180 s, 20 instances), plain HiGHS proves two
  and the LP blackbox one, both within seconds of the limit. Head to head,
  the blackbox ends with the better schedule on 13 instances and plain
  HiGHS on five, with two ties.
- On packing (60 s, 31 instances: squares up to N = 20, rectangles with
  N = 15 to 18, partridge up to N = 8), the best plain model, `so-interval`,
  and the best blackbox model, `bb-colmajor`, each prove 12: six squares,
  five rectangles (not the same five) and partridge-n5. On the 11 both
  prove they take about the same time, and the blackbox searches about 2.6
  times the nodes.
- On p-dispersion (180 s), 33 of the 50 instances had run when this was
  written. The tuple model never got past compilation, so it found nothing.
  The blackbox `bb` found a selection on 11 instances and `bbpair` on 3;
  on the two 500-site instances where it was timed, `bbpair` spent 43 and
  52 s compiling. Nothing was proved. Where the solver started, its median
  peak was 981 MB for `bb` and 465 MB for `bbpair`. The tuple model's memory went to the compiler, which
  the harness does not measure (see above).
- The wind farm (900 s, six layouts) has no plain model, so it gives only
  the ablation below. No run proves a layout.

Explanations matter for the bounds blackboxes that propagate much. In ReLU
they cut the nodes of `bb-interval` by a factor of 5.9 and of `bb-linear` by
2.6, but `bb-linear-back` is faster without them. In the transitions they
give the shorter tour on 9 of the 12 instances where both find one. In
energy, the table blackbox finds a solution on 16 of the 17 instances with
them and on 7 without. In packing, on the squares that have run without
them, the blackbox models are 1.6 to 2 times faster with them. In the LP
relaxation they make the blackbox about 1.4 times faster.

The value blackboxes go both ways. Explaining ReLU's value blackbox by all
of its input bounds made it 7.7 times slower, with 4.2 times the nodes.
Explaining the wind farm's blackbox the same way gave the better layout on
five of the six instances and one of the same value on the sixth.

## References

- Fischetti, M. and Jo, J. Deep neural networks and mixed integer linear
  optimization. Constraints 23(3), 2018.
- Anderson, R., Huchette, J., Ma, W., Tjandraatmadja, C. and Vielma, J. P.
  Strong mixed-integer programming formulations for trained neural networks.
  Mathematical Programming 183, 2020.
- Ploskas, N., Stergiou, K. and Tsouros, D. C. The p-dispersion problem with
  distance constraints. CP 2023.
