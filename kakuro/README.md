# Kakuro

The Kakuro example from the paper's introduction and its case study on
propagators written in MiniZinc. Each word of a Kakuro puzzle must take
distinct digits that sum to its clue. The plain model posts `all_different`
and a linear sum per word. With `bb_enable=true`, each word also gets a bounds
propagator, written in MiniZinc and run through the MiniZinc evaluator, that
reasons about both constraints together.

Ported from the standalone `kakuro-blackbox` project, which ran Gecode only.

## Layout

```
models/kakuro.mzn          the model (Ralph Becket, 2007), with bb_enable
blackboxes/kakuro_lb.mzn   the bounds propagator, compiled into libkakuro_bb
instances/                 six puzzles: 6x6 and 8x8, easy, hard and super
bench.py                   runs every solver on every instance, with and without the propagator
```

`blackboxes/CMakeLists.txt` reuses `gini-spread/blackboxes/mzn_bounds_propagator.cpp`
as the C++ wrapper. `./software/install.sh kakuro` builds the library and
writes `models/blackbox_libs.mzn` with its absolute path.

## Running

```
./software/install.sh kakuro     # from the repository root
source env.sh
uv run python kakuro/bench.py    # writes kakuro/results/kakuro.csv
```

One instance by hand:

```
minizinc --solver org.gecode.gecode -s kakuro/models/kakuro.mzn \
  kakuro/instances/kakuro_6_6_super.dzn -D'bb_enable=true;'
```

## Notes

- The propagator in `kakuro_lb.mzn` is the version the original project
  tested. Its upper-bound rule uses, per variable, the largest adjusted lower
  bound in its run of raised bounds. The paper's listing shows a simpler
  `kub_r` that uses one value for all variables.
- The Gecode statistics match the original project's `bb_benchmark.csv` on all
  six instances.
