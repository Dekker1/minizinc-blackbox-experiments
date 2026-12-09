# Gini and Spread in fair jobshop scheduling

Jobshop scheduling with a fairness measure over agents' utilisation, from Ek,
Schutt, Stuckey and Tack, *Explaining Propagation for Gini and Spread with
Variable Mean* (CP 2022). The models, instances and reference bounds come from
github.com/Dekker1/CP22-Extras, branch `feat/bb` (licence in
`LICENCE-CP22-Extras`).

Two objectives, each with Spread (variance) and Gini as the dispersion measure:

- `MinDis`: minimise dispersion, with efficiency at least 80% of the best known
- `MaxEff`: maximise efficiency, with dispersion under a bound

Four Chuffed configurations, all with free search (`bench.py`):

| configuration    | `mode` | Spread / Gini is                                       |
|------------------|-------:|--------------------------------------------------------|
| `chuffed-dcmp`   |     -2 | a MiniZinc decomposition                               |
| `chuffed-bb`     |    666 | a bounds propagator written in MiniZinc (`blackboxes/*_lb.mzn`) |
| `chuffed-bbval`  |    333 | a C++ value blackbox, run once X is fixed              |
| `chuffed-native` |      9 | Ek et al.'s native propagator (`software/chuffed-ek`)  |

## Layout

```
models/            jobshop_spread.mzn, jobshop_gini.mzn, blackbox_impl.mzn
blackboxes/        the four blackbox libraries; *_lb.mzn are the MiniZinc propagators
instances/dzn/     480 jobshop instances (160 with *_alloc1 are used)
instances/bounds/  per-instance horizon and bound, written by make_instances.py
instances/*.csv    the instance lists for MinDis and MaxEff
bench.py           runs one objective, locally or on SLURM
analysis.py        summary table and objective figure (primal_all.pgf) from the raw results
```

## Running

See the top-level README for set-up. Then:

```sh
uv run python bench.py MinDis --slurm
uv run python bench.py MaxEff --slurm
uv run python analysis.py
```

`--instances`, `--configurations` and `--timeout` cut a run down for testing.

## Differences from the February 2026 runs

The results in the CP 2026 draft came from CP22-Extras on MiniZinc's private
February `feat/blackbox` branch. This version runs on MiniZinc 2.11.0. These
are the differences:

- The blackbox API changed in 2.11: reasons are `(index, lb literals, ub
  literals)` tuples over `PropBnd`, and a DLL receives an instance pointer and
  64-bit integers. `blackbox_impl.mzn` and the libraries follow the new API.
- The reason for Spread's bounds propagator now includes the bounds of S (the
  sum of X). The old reason listed only X, but the propagator also reads S, so
  the old explanation could be unsound if S had bounds tighter than X implies.
- The MiniZinc propagators are compiled into the libraries from
  `blackboxes/*_lb.mzn`. Before, they were strings inside C++ files in the
  MiniZinc source tree.
- The configurations have new names (`Chuffed Dcmp` is now `chuffed-dcmp`,
  `Chuffed BB` is `chuffed-bb`, `Chuffed BBval` is `chuffed-bbval`, `Chuffed
  Prop` is `chuffed-native`).
- `analysis.py` is new. The script that drew `primal_all.pgf` for the draft
  did not survive.

On `ta47_3a_alloc1` (MinDis), all four configurations reach the same optima as
in February, for both Spread (104) and Gini (20).
