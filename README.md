# MiniZinc blackbox experiments

Experiments for blackbox constraints and MiniZinc-defined propagators. Each
experiment runs locally or as a SLURM array job, and its analysis is a separate
step that reads only the raw result files.

| directory      | experiment                                                                  |
|----------------|-----------------------------------------------------------------------------|
| `windfarm/`    | Discrete wind farm layout (IEA37 Case Study 1), with a PyWake wake model as the blackbox objective. MiniZinc (Gecode, Chuffed) against generic blackbox optimisers. |
| `gini-spread/` | Fair jobshop scheduling with Gini and Spread (Ek et al., CP 2022). Four Chuffed implementations of the two constraints: decomposition, a bounds propagator written in MiniZinc, a C++ value blackbox, and Ek et al.'s native propagator. |
| `kakuro/`      | Kakuro puzzles from the paper's introduction and case study. A bounds propagator written in MiniZinc for each word (distinct digits with a fixed sum), against `all_different` and a linear sum, in Gecode, Chuffed, Huub and CP-SAT. |
| `transitions/` | Time-dependent transition times (TD-TSPTW) on the Arigliano et al. benchmarks. A blackbox that evaluates each arc's arrival function, compared with a table and a piecewise-linear encoding, in Gecode, Chuffed, Huub and CP-SAT. |
| `relu/`        | A trained integer ReLU network as the temperature model of a thermal-aware scheduling problem, in the style of Empirical Model Learning. One blackbox per network evaluation, compared with neuron-by-neuron decompositions in Gecode, Chuffed, Huub and CP-SAT. |
| `energy/`      | Tasks with fixed energy and free shape: free rectangle packing and PSPLIB projects with fixed work content. A blackbox propagator for energetic reasoning with the exact energies, compared with the strongest plain models in Gecode, Chuffed, Huub and CP-SAT. |
| `packing/`     | Consecutive squares in the smallest square, in fixed rectangles from the literature and minimizing partridge packing. Placement-order and wasted-space blackboxes, compared with the strongest plain models in Gecode, Chuffed, Huub and CP-SAT. |
| `dispersion/`  | p-dispersion with distance constraints on the published instances of Iosif et al. (CP 2026). A pairwise minimum-distance blackbox against the shared-table formulation, with peak memory as the headline, in Gecode, Chuffed, Huub and CP-SAT. |
| `queueing/`    | Queueing control (Terekhov and Beck, JAIR 2008) on instances redrawn with the paper's generator. A blackbox that bounds the expected waiting time and back-room staffing of a policy, against Gecode's float models and a table of every policy, in Gecode, Chuffed, Huub and CP-SAT. |
| `lp-relaxation/` | Multidimensional knapsack and generalised assignment on OR-Library instances. A HiGHS LP-relaxation blackbox (safe bound, Farkas infeasibility, reduced-cost fixing), compared with plain models that include a root-LP reduced-cost cut, in Gecode, Chuffed, Huub and CP-SAT. |
| `planning-scheduling/` | Hooker's minimum-cost planning and scheduling instances, where the LP covers the assignment and CP handles the cumulative scheduling. `lp-relaxation/`'s LP blackbox at every node, compared with plain models that include its root cut, in Gecode, Chuffed, Huub and CP-SAT. |
| `lp-auto/` | MiniZinc's automatic LP relaxation (`--lp-relax`), which builds the same LP propagator from any model's linearisation. It is compared with the hand-written LP on the `lp-relaxation/` and `planning-scheduling/` models, and screened on the MiniZinc Challenge archive, in Gecode, Chuffed and Huub. |
| `software/`    | The pinned solver stack, and the build script for it. |
| `common/`      | The shared harness: pinned and measured solvers, scheduling on top of mzn-bench, and the collector that turns a run set into one table. See `common/README.md`. |
| `report/`      | The LIPIcs class, preamble, stack bibliography and preliminary-report template shared by all reports. See `report/README.md`. |

## Pinned software

All solver software is in the repository as squashed git subtrees, so a
commit of this repository fixes the exact source of every binary:

| path                   | upstream                                   | version                |
|------------------------|--------------------------------------------|------------------------|
| `software/minizinc`    | github.com/MiniZinc/libminizinc, plus a float printing fix, a MIP blackbox patch and an LP-relaxation pass | 2.11.0 (`aac81d5`)     |
| `software/gecode`      | github.com/Gecode/gecode                   | 6.6.2 (`f4f0058`)      |
| `software/chuffed`     | github.com/chuffed/chuffed                 | 0.14.0 (`f698d56`)     |
| `software/chuffed-ek`  | github.com/aekh/chuffed (Ek et al.'s native Gini/Spread propagators) | `602a49f` |
| `software/huub`        | github.com/huub-solver/huub, plus three local patches | 100.1.0 (`3b8a437`)    |
| `software/or-tools`    | github.com/google/or-tools, plus local blackbox and build patches | 9.15 (`551ad10`) |
| `software/highs`       | github.com/ERGO-Code/HiGHS (MIT), plus a local blackbox patch; the LP solver of `lp-relaxation/` and `planning-scheduling/` | 1.16.1 (`ae2dc9e`) |

`software/minizinc` carries three local changes on top of 2.11.0. The MIP
blackbox patch is described under "HiGHS with blackbox support" below, and
the LP-relaxation pass under "MiniZinc with automatic LP relaxation". The
third is the float printing fix from upstream `develop` (`5bd157a`),
backported because 2.11.0 writes FlatZinc floats with 16 significant digits,
and the rounded constants make Gecode prove wrong optima on float models. See
`software/minizinc-float-printing/`. Drop the fix when the subtree moves to a
release that contains it.

The remaining components are this repository's own code, not subtrees:

- `software/mzn-eval`: the MiniZinc evaluator library. It lets C++ call a
  MiniZinc function, and it is how a propagator written in MiniZinc runs inside
  a solver. It is not part of any MiniZinc release. It is ported to 2.11 from
  Guido Tack's version on the February 2026 `feat/blackbox` branch.
- `gini-spread/blackboxes`: the Gini and Spread blackbox libraries.
- `kakuro/blackboxes`: the Kakuro bounds propagator, written in MiniZinc.
- `transitions/blackboxes`: the time-dependent transition blackbox libraries.
- `relu/blackboxes`: the ReLU network blackbox library.
- `energy/blackboxes`: the energetic-reasoning blackbox library.
- `packing/blackboxes`: the square-packing blackbox library.
- `dispersion/blackboxes`: the p-dispersion blackbox library.
- `queueing/blackboxes`: the queueing-control blackbox library.
- `lp-relaxation/blackboxes`: the LP-relaxation blackbox library, linked
  against `software/highs`. `planning-scheduling/` uses it too.
- `software/lp-relax`: the propagator for MiniZinc's automatic LP relaxation
  (below), linked against `software/highs`. It generalises the LP-relaxation
  blackbox to the LPs the compiler extracts.

### Huub with blackbox support

Stock Huub has no blackbox support. `software/huub` is upstream Huub 100.1.0
with three local changes on top. The first is a proof of concept that adds
MiniZinc's `blackbox_dll` interface: bounds and value propagators, whose
explanations are built lazily from the reason blueprint. The other two are bug
fixes, described below. The solver is installed as
`solutions.huub.blackbox-poc`, so it cannot be confused with stock Huub on the
same machine. `./software/update.sh huub <ref>` moves the upstream part; the
blackbox patch then has to be carried over by hand, and each fix can be
dropped once the new version contains it.

Limitations of the proof of concept:

- It supports `blackbox_dll` with integer variables only. `blackbox_exec` and
  float blackboxes are rejected.
- Huub passes 64-bit bounds. A variable without a declared domain reaches the
  library with the full 64-bit range, so library code such as `ub + d` can
  overflow where Gecode and Chuffed would pass 32-bit bounds. Outputs are not
  range-checked.
- A crash in the library takes Huub down with it. If a blueprint leaves out a
  bound that an output depends on, Huub produces unsound learned clauses, as in
  Chuffed.

Stock Huub 100.1.0 has a bug of its own. Its `diffn` can accept overlapping
rectangles when their sizes are variables and the search fixes a rectangle's
corner before its size. On one instance of the energy benchmark, which a later
PR brings in, it printed an intermediate solution with two overlapping
rectangles. Upstream fixed this on `develop` in commit 18dd4f4 ("fix: target
and source optimization in no_overlap for non-fixed sizes"), which is not in a
release yet, so `software/huub` carries that commit unchanged. The fix
changes only `diffn` with variable sizes. With fixed sizes, Huub posts a
separate specialisation of the propagator, which behaves as before.
`check.sh` verifies that the fix is installed by testing six rectangles that
cannot fit in their strip, where unfixed Huub reports a placement.

Huub 100.1.0 can also crash with SIGSEGV or SIGBUS right after it prints an
optimal solution. The bug is in CaDiCaL 2.1.3, the SAT solver Huub links
through the crate pindakaas-cadical 0.2.1. With lazy reasons from Huub's
propagators, which is Huub's default, conflict analysis can run past the start
of the trail. Free search on the knapsack instance pb5 hits it on every run.
`software/huub/vendor/pindakaas-cadical` is a copy of that crate with a fix in
CaDiCaL's `analyze.cpp`, and `software/huub/CRASH-pb5.md` describes the crash
and the fix. Upstream Huub's `develop` does not crash after its move to
CaDiCaL 3.0 in commit af68305, which is not in a release yet. The copy can be
dropped when `software/huub` moves to a version that contains af68305.
`check.sh` runs pb5 and checks that Huub finishes the search.

### CP-SAT with blackbox support

Stock OR-Tools has no blackbox support either. `software/or-tools` is upstream
OR-Tools 9.15 with four local commits on top. The first is a proof of concept
that adds MiniZinc's `blackbox_dll` interface to CP-SAT: a
`BlackboxConstraintProto` with bounds and value modes, whose propagator
explains every tightened bound eagerly from the reason blueprint. Each CP-SAT
worker, LNS fragment and probing model gets its own `fzn_clone` of the library
instance. The second commit pins the bzip2 dependency, which upstream fetches
from the tip of its master branch. The third makes `fzn-cp-sat` exit with an
error on an invalid model, such as one naming a blackbox library that cannot be
loaded; upstream reports an unknown result to MiniZinc. The fourth adds
CP-SAT's branch count as a `nodes` statistic (stock `fzn-cp-sat` does not
print one), so the harness records nodes for CP-SAT as it does for Gecode and
Chuffed. The solver is installed as `com.google.ortools.sat.blackbox-poc` in
its own prefix, `software/install/or-tools`. As with Huub,
`./software/update.sh or-tools <ref>` moves the upstream part; the local
commits then have to be carried over by hand.

Limitations of the proof of concept:

- It supports `blackbox_dll` with integer variables only. `blackbox_exec`,
  float blackboxes and reified blackboxes are not handled.
- Presolve, the LP relaxation and local search do not look inside the
  constraint. Library calls do not count towards CP-SAT's deterministic time.
- If a blueprint leaves out a bound that an output depends on, the
  explanations are unsound, as in Chuffed. In a test through `fzn-cp-sat`, a
  deliberately incomplete blueprint made CP-SAT report a feasible instance
  unsatisfiable.

`-p 1`, the default, runs one worker with the model's search, and `-f` runs
CP-SAT's single-thread portfolio. For `-p 2` to `-p 7`, CP-SAT raises the
worker count to 8.

### HiGHS with blackbox support

Stock HiGHS has no way to take a constraint it cannot write as rows.
`software/highs` is upstream HiGHS 1.16.1 with a local proof of concept on
top that adds user propagators to the MIP solver, and `software/minizinc`
carries the matching change to MiniZinc's MIP interface. Together they run
MiniZinc's `blackbox_dll` constraints in HiGHS. The LP relaxation never sees
a blackbox. HiGHS enforces it in three places.

- During propagation, after its own domain propagation, HiGHS calls each user
  propagator whose watched bounds changed since its last call, and repeats
  until neither changes anything. A bounds blackbox watches the bounds its
  reason blueprint names, and each bound it derives carries a reason that
  points back to the blueprint. Conflict analysis resolves through that
  reason, so HiGHS learns from blackbox propagation as Chuffed does. A value
  blackbox waits until its inputs are fixed and then fixes its outputs.
- In the solution check, every candidate solution, whether it comes from the
  LP, a heuristic or a sub-MIP, passes through
  `HighsMipSolver::solutionFeasible`. There the propagators see all of their
  columns fixed, and a rejection counts as a row violation. HiGHS never
  reports a rejected candidate as a solution, even when it has no other.
- In branching, when the LP solution at a node is integral but a propagator
  rejected it, HiGHS branches on an unfixed column of a propagator.

The C API is `Highs_addUserPropagator`, which takes the columns, the reason
blueprint as compressed rows over bound references, and a callback.
MiniZinc's linear library maps `fzn_blackbox` and `fzn_blackbox_bounds` to
the builtins `mip_blackbox` and `mip_blackbox_bounds`, and the HiGHS wrapper
passes them on. The MiniZinc side also frees the blackbox instances when the
solve ends, and prints the objective and its bound only when they are
finite. The solver is installed as `org.minizinc.mip.highs.blackbox-poc`,
through a `fzn-highs` wrapper that loads the patched `libhighs`. The
lp-relaxation blackbox links against the same library, and the patch leaves
its LP solves unchanged.

`MZN_MIP_BLACKBOX_REASONS` chooses which blackboxes are explained: `bounds`
(the default) explains bounds blackboxes from their blueprints, `all` also
explains value blackboxes by all of their input bounds, and `none` explains
nothing. Explaining value blackboxes is off by default because the reasons
are long and slowed the search in the ReLU experiment.

`./software/update.sh highs <ref>` moves the upstream part. The patch then
has to be carried over by hand. `check.sh` runs a C API test that compares
HiGHS with a user propagator against brute force on random small MIPs, and
`make highs-blackbox-check` runs toy blackboxes through MiniZinc against
plain models and Gecode.

Limitations of the proof of concept:

- It supports `blackbox_dll` with integer variables only. `blackbox_exec`
  and float blackboxes are not handled.
- Presolve and symmetry detection are off for any solve with a blackbox,
  since presolve renumbers and removes columns that the propagators refer
  to. Without presolve, HiGHS also never restarts. Sub-MIP heuristics run
  without the propagators, and their solutions are checked when they come
  back.
- Propagator calls are serialised by one mutex, since HiGHS's parallel
  workers can propagate at the same time. Every experiment here runs HiGHS
  on one thread.
- A blackbox adds no rows, so the LP bound knows nothing about it.
- If a blueprint leaves out a bound that an output depends on, the
  explanations are unsound, as in Chuffed. A bounds blackbox must also
  reject every fixed assignment that violates its constraint, as Gecode and
  Chuffed already require, since that is how candidates are checked.

### MiniZinc with automatic LP relaxation

`software/minizinc` also carries an optional compiler pass that adds an LP
relaxation to any model. With `--lp-relax`,
MiniZinc compiles the model a second time with the linear library that MIP
solvers use, extracts the LP relaxation from that compilation, and adds one
blackbox propagator over the original model's variables. The propagator,
`software/lp-relax`, solves the LP with HiGHS and keeps the safe-bound
argument of the hand-written LP blackbox in `lp-relaxation/`. `lp-auto/` is
the experiment that measures the pass, and `lp-auto/README.md` describes it
in full.

The change has three parts:

- The pass, `lib/lp_relax.cpp` and `include/minizinc/lp_relax.hh`, about
  2,200 lines of C++, with small hooks in the flattener, the compiler driver
  and the AST. The side compilation records which flat variable each
  top-level variable becomes. Only the `attribute` option requests the path of
  every row; when it is set, the side compilation records paths on the
  declarations without merging variables by path, since a compilation without
  paths never does.
- The standard library: the solve annotation `lp_relax`, the constraint
  annotations `lp_include`, `lp_exclude` and `lp_link`
  (`std/stdlib/stdlib_lp_relax.mzn`), and the propagator's declaration
  (`std/lp_relax_propagator.mzn`).
- The relaxation library, `share/minizinc/lp_relax/`. With the option
  `relax`, the side compilation searches it before the linear library. It
  relaxes cumulative and disjunctive with energy rows over time windows,
  and leaves out diffn and lexicographic orderings, whose linearisations
  added many rows but no bound in the challenge sweep.

The flags are `--lp-relax`, `--no-lp-relax`, `--lp-relax-options`,
`--lp-relax-verbose`, `--lp-relax-dump` and `--lp-relax-library`.
`lp-auto/README.md` lists the options.

Without `--lp-relax` or the `lp_relax` annotation in the model, the pass
does not run, and the compiler writes the same FlatZinc and output model,
byte for byte, as an unmodified 2.11.0 build of the same source. That was
checked on the final-grid models of every experiment, compiled for Gecode,
Chuffed, Huub and CP-SAT. `lp-auto/tests/test_compiler.py` repeats the
check on its test models when `MZN_REFERENCE` names an unmodified compiler.

Limitations:

- The LP is not added past 20,000 columns or 400,000 nonzeros. The side
  compilation stops past 30 s of wall time, or past twice those limits in
  flat items. Because of the time budget, whether an LP is added near the
  limit depends on machine load; the compiler reports the outcome as
  `lpRelaxStatus`.
- Only top-level integer and Boolean variables are linked to LP columns.
  Everything else the linear library introduces stays an internal column.
- With more than 1,000 links, the propagator bounds only the objective and
  does no reduced-cost fixing, because its reason blueprint grows with the
  square of the number of links.
- A float row is kept only when scaling by a power of two up to 2^40 makes
  its coefficients integers. Other float rows are dropped, which weakens the
  relaxation but keeps it sound.
- The propagator is a blackbox, so it runs only in solvers with blackbox
  support: Gecode, Chuffed, and the Huub and CP-SAT builds above.

### HiGHS 1.16.1

`software/highs` is at 1.16.1 because 1.16.0 with presolve on can declare a
feasible MIP infeasible. Its enumeration presolve records that two binaries
are equal and deletes the row that links them, then drops the substitution
when it fixes one of the two in the same pass. The other column is left
free, and a solution of the presolved model can violate the deleted row
once mapped back. The constrained spanning tree prototype ran into this on
one of its reference MIPs. Upstream fixed it in PR #3819 (`525f9f4`, issue
#3740), which 1.16.1 contains. Only MIP presolve was affected, so the LPs
that the lp-relaxation blackbox solves were not.
`software/highs-presolve-enumeration/README.md` describes the reproduction,
the cause and where the bug could reach in this repository. `check.sh`
solves two MIPs from that directory with presolve on. HiGHS 1.16.0 reports
both as infeasible.

The Python packages are pinned by `uv.lock`, and mzn-bench is pinned to a
commit in `pyproject.toml`.

To move a dependency to another version (one squashed commit):

```sh
./software/update.sh minizinc 2.11.1
```

## Set-up

On each machine (on a cluster, on the login node, in a checkout on shared
storage):

```sh
./software/install.sh        # build everything into software/install; takes a while
source ./env.sh              # written by install.sh: PATH, library and solver paths
uv sync                      # Python environment
make -C windfarm shim
(cd windfarm && uv run python gen_data.py windfarm)   # wind farm instances
uv run python transitions/make_instances.py           # transition instances
make check                   # software, harness and experiment checks
```

Generate the wind farm instances before `make check`. Without them, the wind
farm configuration tests skip instead of fail. The planning and scheduling
checks download and convert Hooker's archive the first time they run, so
they need network access once (`planning-scheduling/SOURCES.md`).

The build needs CMake 3.20 or later and a C++17 compiler whose standard
library has `std::to_chars` for doubles: GCC 11 or later, or on macOS a
deployment target of 13.3 or later. MiniZinc's
configure step downloads three dependencies (tree-sitter, tree-feller and
mimalloc), each pinned by a SHA-256 hash, so the build needs network access.
Huub needs Rust 1.85 or later (it uses edition 2024) and `cargo` on PATH. Its
crate dependencies come from crates.io at the versions in
`software/huub/Cargo.lock`, except pindakaas-cadical, which is built from the
patched copy in `software/huub/vendor`.
OR-Tools needs CMake 3.24 or later and a C++20 compiler (GCC 10 or later).
Its build fetches dependencies from github.com and gitlab.com at pinned
versions, and takes about 500 MB in `software/build`.

`install.sh` also writes machine-specific files that are not in git:
`env.sh`, plus `gini-spread/models/blackbox_libs.mzn`,
`transitions/models/blackbox_libs.mzn`, `relu/models/blackbox_libs.mzn`,
`energy/models/blackbox_libs.mzn`, `packing/models/blackbox_libs.mzn`,
`dispersion/models/blackbox_libs.mzn`, `queueing/models/blackbox_libs.mzn`
and `lp-relaxation/models/blackbox_libs.mzn` with the absolute paths of the
blackbox libraries. If you copy a checkout to another machine, run
`install.sh` again.

MiniZinc also finds solvers in `~/.minizinc`, in the directories listed in the
user's `Preferences.json` and in system directories such as Homebrew's. When
several configs share an id, `--solver <id>` runs the first one MiniZinc
loaded, which need not be the pinned one, and it does not warn. `env.sh`
therefore puts the pinned configs first on `MZN_SOLVER_PATH`, and each
`bench.py` loads its solvers from their config files in `software/install`
rather than by id; `software/check.sh` fails if an id resolves anywhere else.
`windfarm/FINDINGS.md` #25 has the details.

## Running

Every run command works locally as is. Add `--slurm` to submit a SLURM array
job instead, and say where it goes:

```sh
export BB_SLURM_PARTITION=<partition>        # and/or
export BB_SLURM_NODELIST=<node>[,<node>...]
```

Without either, `--slurm` refuses to start: mzn-bench would otherwise run the
whole set on the login node.

Each SLURM task runs from a copy on the node's local disk (`TMPDIR`), so the
timed run does not read the solvers, their libraries or the blackboxes from
shared storage (common/README.md). The binaries load their libraries from
the copy only if `software/install.sh` built them with a relative run path,
which it does on Linux. Rebuild a `software/install` that is older than
`common/task.py` before a timed run.

The sbatch options the harness does not set, such as an account or a QOS,
come from sbatch's own environment variables (`SBATCH_ACCOUNT`,
`SBATCH_QOS`, `SBATCH_CONSTRAINT`).

### The final runs

The commands in the sections below reproduce the preliminary runs. The runs
for the paper use each experiment's `final` grid instead, under a new name
rather than `gaps`. Every run has a limit of 300 s, compilation included,
and each configuration runs one plain model and one blackbox model, locked
from the preliminary results. The experiments that have ablations keep
them, except the LP relaxation, whose ablation is retired. `FINAL_MODELS` in each `bench.py` holds the locked
models, and each experiment's README gives the reasons.

```sh
uv run python transitions/bench.py final --name final --slurm
uv run python relu/bench.py final --name final --slurm
uv run python energy/bench.py final --name final --slurm
uv run python packing/bench.py final --name final --slurm
uv run python dispersion/bench.py final --name final --slurm
uv run python queueing/bench.py final --name final --slurm
uv run python lp-relaxation/bench.py final --name final --slurm
uv run python planning-scheduling/bench.py final --name final --slurm
uv run python lp-auto/bench.py --final --name final-auto --slurm
```

Each experiment needs its instances prepared first, as in its section below.
The analyses leave out the runs imported from the showcase study, so that a
cell that failed on the cluster is not filled in with a run from the laptop.
They write their tables to `report/final`, which keeps the preliminary
tables in `report/data` intact:

```sh
uv run python transitions/analysis.py --name final --no-import --report transitions/report/final
uv run python relu/analysis.py --name final --no-import --report relu/report/final
uv run python energy/analysis.py --name final --no-import --report energy/report/final
uv run python packing/analysis.py --name final --no-import --report packing/report/final
uv run python dispersion/analysis.py --name final --no-import --report dispersion/report/final
uv run python queueing/analysis.py --name final --report queueing/report/final
uv run python lp-relaxation/analysis.py --name final --report lp-relaxation/report/final
uv run python planning-scheduling/analysis.py --name final --report planning-scheduling/report/final
uv run python lp-auto/analysis.py --name final-auto --import final --report lp-auto/report/final
```

Queueing, the LP relaxation, and planning and scheduling import no study
runs, so their analyses do not take `--no-import`. The automatic LP
relaxation runs only its automatic models, and its analysis imports the plain
and hand-written runs from the final grids of the LP relaxation and of
planning and scheduling, so those must run first.

HiGHS is a job set of its own, launched after the main grid so that it can
be dropped without touching it. In each experiment, `final-highs` runs the
best plain HiGHS model against the best blackbox model with explanations on,
both locked from the preliminary HiGHS runs, on a subset of the final
instances that spans easy to out of reach. ReLU, energy and the transitions
also run the blackbox without explanations, the experiments where
explanations changed the preliminary result. `HIGHS_FINAL` and `HIGHS_FINAL_INSTANCES` in
each `bench.py` hold the choices and their evidence, and
`highs-blackbox/README.md` describes the comparison:

```sh
uv run python transitions/bench.py final-highs --name final-highs --slurm
uv run python relu/bench.py final-highs --name final-highs --slurm
uv run python energy/bench.py final-highs --name final-highs --slurm
uv run python packing/bench.py final-highs --name final-highs --slurm
uv run python dispersion/bench.py final-highs --name final-highs --slurm
uv run python queueing/bench.py final-highs --name final-highs --slurm
uv run python lp-relaxation/bench.py final-highs --name final-highs --slurm
uv run python planning-scheduling/bench.py final-highs --name final-highs --slurm
uv run python highs-blackbox/analysis.py --name final-highs --report highs-blackbox/report/final
```

### Wind farm

```sh
cd windfarm
make shim
uv run python gen_data.py windfarm                          # instances; once per machine
uv run python bench.py windfarm mzn --slurm --timeout 300
uv run python bench.py windfarm baselines --slurm --timeout 300
make analyse                                                # after all jobs finish
```

Read `windfarm/README.md` and `windfarm/FINDINGS.md` before changing the
MiniZinc side: several failure modes of the interface are silent.

### Gini and Spread

```sh
cd gini-spread
uv run python bench.py MinDis --slurm       # 4 array jobs, one per configuration: 320 instances, 5 min each
uv run python bench.py MaxEff --slurm
uv run python analysis.py                   # after all jobs finish
```

The instance lists (`instances/*.csv`) and bound files are in git.
`make_instances.py` regenerates them.

### Time-dependent transitions

```sh
uv run python transitions/make_instances.py                  # once per machine
uv run python transitions/study.py                           # import the study's runs
uv run python transitions/bench.py gaps --name prelim --jobs 4
uv run python transitions/analysis.py --name prelim --report transitions/report/data
```

The showcase study already ran half of this experiment's grid on the same
software; `study.py` imports those runs and `bench.py gaps` runs the rest.
`bench.py all` runs the whole preliminary grid instead. The generated instances
are not in git; `make_instances.py --check` compares them with
`transitions/instances/MANIFEST.sha256`.

### ReLU network

```sh
uv run python relu/study.py                           # import the study's runs
uv run python relu/bench.py gaps --name prelim --jobs 4
uv run python relu/analysis.py --name prelim --report relu/report/data
```

The showcase study already ran half of this experiment's grid on the same
software. `study.py` imports those runs and `bench.py gaps` runs the rest;
`bench.py all` runs the whole preliminary grid instead. The networks and
instances are in git. `relu/instances/generate.py --check` regenerates the
instances and compares them with the committed files.

### Fixed-energy tasks

```sh
uv run python energy/study.py                              # import the showcase study's runs
uv run python energy/bench.py gaps --name prelim --jobs 4  # run only what the study lacks
uv run python energy/analysis.py --name prelim --report energy/report/data
```

`energy/README.md` describes the models, the runs reused from the showcase

### Square packing

```sh
uv run python packing/study.py                              # import the showcase study's runs
uv run python packing/bench.py gaps --name prelim --jobs 4  # run only what the study lacks
uv run python packing/analysis.py --name prelim --report packing/report/data
```

`packing/README.md` describes the models, the runs reused from the showcase
study and the checks.

### p-dispersion

```sh
uv run python dispersion/instances/published.py prepare        # download and convert; once per machine
uv run python dispersion/study.py                              # import the showcase study's runs
uv run python dispersion/bench.py gaps --name prelim --jobs 4  # run only what the study lacks
uv run python dispersion/analysis.py --name prelim --report dispersion/report/data
```

`dispersion/README.md` describes the formulations, the instances, the runs
reused from the showcase study and the checks.

### Queueing control

```sh
uv run python queueing/instances/generate.py prepare               # write the paper-sized instances; once per machine
nice -n 10 uv run python queueing/bench.py prelim --name prelim    # the local preliminary run
uv run python queueing/analysis.py --name prelim --run-set prelim --report queueing/report/data
```

`queueing/README.md` describes the formulations, the float printing
workaround, the instances and the checks.

### LP relaxation

```sh
uv run python lp-relaxation/instances/published.py prepare     # download and convert; once per machine
```

`lp-relaxation/README.md` describes the models, the blackbox, the instances,
the preliminary local run with its commands, and the checks.

### Planning and scheduling

```sh
uv run python planning-scheduling/instances/hooker.py prepare    # download and convert; once per machine
uv run python planning-scheduling/reference.py --sets main e35j7 e40j8 e45j9 crosscheck
```

The models include `lp-relaxation/`'s blackbox, so `install.sh` must have
built it. `planning-scheduling/README.md` describes the models, the
instances, the prototype's preliminary results and the checks.

### Automatic LP relaxation

```sh
uv run python lp-relaxation/instances/published.py prepare
uv run python planning-scheduling/instances/hooker.py prepare
uv run python lp-auto/challenge/corpus.py fetch                 # the MiniZinc Challenge archive; once per machine
```

`lp-auto/README.md` describes the compiler pass, the model families, the
challenge screen, the preliminary runs with their commands, and the checks.

## Results

Raw results go to `<experiment>/results/`, one YAML file per run, and are not
in git. The analysis step writes the aggregated CSVs, tables and figures next
to them (wind farm: `windfarm/paper/`). Nothing in a run command aggregates, so
you can redraw a figure without running the experiment again.

Figures are written as PGF only, for the paper to `\input`. Matplotlib's PGF
backend measures text with LaTeX, so the analysis step needs pdflatex, xelatex
or lualatex on PATH. Without one, the figure step stops with an error.
