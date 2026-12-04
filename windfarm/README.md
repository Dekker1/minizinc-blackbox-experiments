# Wind farm layout: CP plus a blackbox objective

Discrete wind farm layout on IEA Wind Task 37 Case Study 1: choose exactly M
turbine sites from a candidate set, no two closer than two rotor diameters, to
maximise annual energy production. CP owns feasibility (a cardinality-constrained
independent set). PyWake's IEA37 wake model owns the objective, as a blackbox.
The question is whether that combination beats giving the whole problem to a
blackbox optimiser. It does (FINDINGS.md #14).

This directory was the `experiments/` folder of the paper repository. That
folder also held two other benchmarks (FJSSP-W and restaurant table
allocation). They are not carried over. FINDINGS.md still describes all three,
because several findings about the interface came from them.

Read [FINDINGS.md](FINDINGS.md) first if you are touching the MiniZinc side --
several of the interface's failure modes are silent.

## Layout

```
bb/            the oracle. It runs two ways: as the blackbox subprocess MiniZinc
               talks to, and as a Problem object the baselines call. One
               implementation, so the two cannot disagree.
bb/bbshim.c    blackbox_dll shim that keeps one subprocess alive (FINDINGS.md #2)
models/        the MiniZinc model, generated .dzn/.json instances, instances.csv
baselines/     generic searchers over the same oracle
analysis/      turns raw results into tables and figures
smoketest/     interface conformance checks; run before trusting a result
```

## Running

Set up the software first (top-level README). Then, from this directory:

```sh
make shim
uv run python gen_data.py windfarm            # instances, once per machine
make check                                    # interface + unit checks

uv run python bench.py windfarm mzn                   # MiniZinc, locally
uv run python bench.py windfarm baselines             # baselines, locally
uv run python bench.py windfarm mzn --slurm --timeout 900
uv run python bench.py windfarm baselines --slurm --timeout 900
```

`--instances subset.csv`, `--timeout` and `--seeds` cut a run down for testing.
`mzn` and `baselines` are separate commands because `mzn_bench.schedule` replaces
the process with `sbatch`.

`gen_data.py` must run again on every machine. The `.dzn` files carry
*absolute* paths to the shim and the blackbox program, because the annotation's
arguments reach the solver verbatim (FINDINGS.md #16). `bench.py` refuses to
start when a `.dzn` names a path that does not exist here. It also stages the
instance list it was given, with absolute paths, into
`results/windfarm/instances-submitted.csv`, which is the record of what a set
of results was run on.

## Collecting

Raw results are per-run YAML in `results/<benchmark>/`. Nothing above aggregates;
that is a separate step so the expensive part is never repeated to redraw a plot.

```sh
make analyse                         # collect -> validate -> tables + figure
```

which runs `mzn-bench collect-statistics` and `collect-objectives`,
`analysis/collect_bb.py` to recover the blackbox evaluation counts,
`validate.py`, and `analysis/tables.py` / `analysis/plots.py`. Results land in
`paper/`.

Baseline runs write mzn-bench's own file format, so every step reads MiniZinc and
baseline results together.

`validate.py` is not optional. It checks each reported solution against the
benchmark's own feasibility test, which also cross-checks the MiniZinc model
against the Python `Problem`, and re-scores it independently of the search.

(`mzn-bench check-solutions` is not used: its pytest plugin declares the `path`
argument pytest 8 removed, so it cannot load. `validate.py` covers it.)

## What gets reported

Objective, wall-clock, and blackbox evaluation count -- the last because
wall-clock comparisons across host languages invite the objection that we are
timing Python rather than search. Cached and distinct evaluations are reported
separately; the distinct count is the real cost.
