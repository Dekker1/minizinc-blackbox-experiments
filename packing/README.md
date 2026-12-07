# Square packing

The showcase prototype `02-packing-orderings` found two promising
blackboxes for square packing. The first is a placement-order blackbox, which finds the next free cell in
column-major or Chebyshev order for each square. The second is Korf's
wasted-space bound, which cut proof trees by a factor of 4.6 to 6. Both
were measured against the models of the minimizing partridge post. This
experiment tests them against the strongest plain MiniZinc model we could
write from the rectangle-packing literature, in Gecode, Chuffed, Huub and
CP-SAT, comparing each solver only with itself.

All runs here are preliminary: most are imported from the showcase study,
and new runs complete the fair-search pairs and the instance sets. The
final runs will be on the SLURM cluster. The short answer:

- The placement-order blackbox makes the post's search cheaper, not
  smarter. Against `lb-disj`, the post's model with the same search, it
  explores the same tree (within 2% of the nodes) and runs 3.8 times faster
  on sq-n13..17, and 30 times faster on sq-n17. But that search is far
  weaker than the strongest plain model: on sq-n18..23, `bb-colmajor`
  proves 1 instance, `lb-disj` none and `so-split` 4. The prototype's
  advantage came from comparing with weaker models.
- Korf's 2D wasted-space bound sees nothing during an x-first search
  because it needs squares with both coordinates fixed. On `so-split` it
  saves no nodes and makes runs 1.5 times slower. On the order search,
  where it fires, it lifts `bb-colmajor` from 1 to 4 proofs on sq-n18..23,
  but each of them takes longer than with `so-split`.
- A 1D wasted-space blackbox does carry new reasoning: the strip
  relaxation of Huang and Korf (JAIR 2013, Eq. 1), which tests columns as
  soon as the x coordinates are fixed. In Gecode, on top of the strongest
  plain model and with the same search, it proves 12 of 14 literature
  rectangles within 60 s, while the plain model proves 8. On the instances
  both prove, it is 3.2 times faster and explores 4 times fewer nodes.
- With the learning solvers, the effect of the strip blackbox depends on
  the family and the search. With fixed search, it helps on the hard
  rectangles: 2.4 times faster in Chuffed and 2.1 times faster in Huub and
  CP-SAT, with one more proof in Chuffed and in Huub. Free search is the
  best plain search on the rectangles in all three, however, and with it
  the gain shrinks to 1.1 times in Chuffed and 1.4 times in CP-SAT, while
  Huub runs at 0.83 times the speed. On the square problem, it does not
  help. There, fixed search is the best plain search in Chuffed and
  CP-SAT, and with it the blackbox runs 2.3 times slower in Chuffed and at
  0.90 times the speed in CP-SAT. Huub's best plain search is free search,
  with which the blackbox runs at 0.51 times the speed; with fixed search,
  Huub runs 4 times slower, with 36 times more failures on sq-n22. The
  blackbox's reasons cite every bound, which we take to be the cause.
- On partridge, the order blackboxes give no quality advantage over their
  plain models. Chuffed's free search finds the best packings (sides 36, 46
  and 56) with every model. Gecode's x-first models find no packing for
  N = 9 and 10, even in 300 s.

[Differences from the study](#differences-from-the-study) lists what
changed in the port.

## Layout

```
models/            the base model, the plain and blackbox wrappers and the two searches
blackboxes/        packing_bb.cpp and packing_core.hpp, the blackbox library (built by install.sh)
instances/         sq-*, rect-*, partridge-* instances, known.json and generate.py
bench.py           runs the preliminary run sets or the final grid (locally or on SLURM), or only the runs the study lacks
study.py           imports the study's runs and checks that they match this experiment
validate.py        the validator the collector runs on every solution
brute.py           an exact packer without a CP solver, for the small instances
analysis.py        builds the tables and figure from the raw results only
crosscheck.py      runs every model and solver on small instances through the campaign path
tests/             unit tests, the C++ brute-force test of the library and data checks
report/            the preliminary report (preliminary.tex) and its generated data
```

## Models

Every model includes `models/packing.mzn`, which handles both problems:

- `SmallestSquare`: pack the squares into the smallest enclosing square,
  with `side` as the objective;
- `FixedRectangle`: pack them into a fixed W × H box, with `side` fixed to
  max(W, H). This is the decision problem that the literature's optimal
  packers solve for each candidate box.

The base model has 0-based corners `x` and `y`, `diffn` (Gecode's native
`nooverlap` and Chuffed's standard decomposition) and a `cumulative` along each
axis. With distinct sizes, the 1 × 1 square is left out of the cumulatives,
as in Simonis and O'Sullivan's "notone" (CP 2008). The lower bound on
`side` is max(⌈√area⌉, s₁ + s₂). Two implied rules prune positions near an
edge:

- the empty-strip dominance rule of Simonis and O'Sullivan (2008, Table 1;
  the same table as Korf 2003, Table 1), called the "domain" rule, for
  distinct sizes;
- the partridge post's edge-placement limits, when a perfect packing is
  possible.

Symmetry breaking orders equal squares by column-major cell. With
distinct sizes, the largest square has its centre in the lower-left
quadrant and, on a square board, satisfies x₁ ≤ y₁. The domain rule and
notone help every configuration, and since they are in the base model,
every comparison includes them.

Each wrapper in `models/` adds a search order (`model_search`) and
optionally a blackbox. The solve item comes from a search file:

- `search-up.mzn` branches on `side` first, smallest value first, then on
  the model's search. The first packing is optimal, and the rest of the run
  is the proof that no smaller side works, which is how the literature's
  packers proceed. It is used on `sq`.
- `search-down.mzn` is branch and bound from the board downwards. It is used
  on `partridge`, as in the post. On `rect`, the side is fixed, so the
  two are the same and the runs use `down`.

### Plain models

| Model | Search, largest square first | Extra constraints |
| --- | --- | --- |
| `so-split` | x of all squares by bisection (`indomain_split`), then y by bisection | none |
| `so-interval` | x intervals (`x div ⌈0.3 s⌉`) of all squares, then x, then y intervals, then y | none |
| `lb-disj` | column-major position `x · H + y`, smallest value | an implied `disjunctive` over each column segment (the partridge post) |
| `cheb-shell` | shell `max(x, y)`, then x, then y, smallest value | none (the partridge post) |

`so-interval` is Simonis and O'Sullivan's interval branching. `so-split`
keeps their x-first structure, which Huang and Korf share, but bisects
instead of branching on intervals.

### Choosing the baseline

The study ran every plain model in Gecode and Chuffed. In Gecode,
`so-split` is clearly the best on both problems. On sq-n18, it needs 230k
nodes and 1.6 s, while `lb-disj` and `so-interval` do not prove the optimum
in 30 s and `cheb-shell` is weaker still. On the rectangles, `so-interval`
times out on both N = 19 boxes, which `so-split` proves in 2 s and 14 s.
Interval branching was designed for a search over candidate boxes; with a
fixed side, or with side-first search, it thrashes.

`so-split` is also the best plain model for Chuffed, with fixed or free
search. With `lb-disj` and free search, Chuffed does not prove sq-n18 in
30 s; with `so-split`, it takes 0.8 s with fixed search and 1.4 s with free search. Huub and
CP-SAT run the same model. Huub supports `diffn`, `cumulative` and the
blackbox, and CP-SAT maps `diffn` and `cumulative` to its native
`no_overlap_2d` and `cumulative`, which are strong.

On the square problem, side-first search beats branch and bound for the
x-first models, so `sq` runs side first.

### The blackbox

`blackboxes/packing_bb.cpp` is one library with four modes. All are bounds
propagators that read only input bounds:

| Mode | Variables | Rule |
| --- | --- | --- |
| `colmajor`, `chebyshev` (order) | position, x, y, side | channels position and (x, y); raises lb(position) to the first cell in the order, inside the square's box and the usable board, where the square overlaps no placed square, and lowers ub(position) in the same way |
| `waste` (2D, Korf 2004) | x, y, side | from the squares with both coordinates fixed, each empty cell gets a capacity equal to the shorter of its horizontal and vertical empty runs. For every h, the unplaced squares of size ≥ h must fit by area into the cells of capacity ≥ h. Raises lb(side) to the smallest side that passes, and fails if ub(side) does not pass |
| `strip` (1D, Huang and Korf 2013, Eq. 1) | x, y, side | from the squares with x fixed, whatever their y, each column has room equal to the extent minus its load. A column can serve sizes ≥ h only inside a run of at least h columns with room ≥ h. The same area test applies to columns, then to rows from the fixed y. It prunes during an x-first search, where `waste` sees nothing placed |

The wasted-space tests cannot reasonably be stated in plain MiniZinc: they
need the empty-run lengths of a partial packing, which change with every
placement.

The reason blueprint of the side bound cites both bounds of every x and y
coordinate and of the side. The order blueprint cites every input bound as well.

| Model | Plain model | Blackbox |
| --- | --- | --- |
| `so-split-strip` | `so-split` | strip |
| `so-split-waste` | `so-split` | 2D waste |
| `so-split-both` | `so-split` | strip and 2D waste |
| `bb-colmajor` | `lb-disj`, with the same search | column-major order, which replaces the `disjunctive` |
| `bb-chebyshev` | `cheb-shell`, with the same search | Chebyshev order, which replaces the shell channel |
| `bb-colmajor-waste` | `bb-colmajor` | 2D waste |
| `bb-chebyshev-waste` | `bb-chebyshev` | 2D waste |

The pairs answer three questions:

- the order blackbox against `lb-disj` with the same search: does the
  blackbox only make the same tree cheaper?
- the strip and waste blackboxes on top of `so-split` with the same
  search: does the blackbox add reasoning that the strongest plain model
  lacks?
- strip against waste: which relaxation helps an x-first search?

### Variants tried and not kept

The study tried these and dropped them (its `PROGRESS.md` has the
numbers):

- `so-interval` in the grid: `so-split` dominates it.
- The waste blackbox on `lb-disj` and `cheb-shell`: the order wrappers with
  waste cover the same ground.
- The strip blackbox on the order search (`bb-colmajor-strip`): 1.2M nodes
  on sq-n18, where `so-split` needs 230k, and a timeout on sq-n20.
- Both bounds together in the grid: on sq-n20, `so-split-both` took 609k
  nodes and 9.0 s, against 361k and 3.7 s for the strip bound alone. The model
  stays in the cross-check.
- Hilbert orders: the prototype found them weaker, and the 2D bound is weak
  in any placement order.
- Gecode with restarts: the square and rectangle runs are complete proofs,
  where restarts do not help, and the partridge runs only reproduce the
  post.

## Instances

`instances/generate.py` writes every instance and `instances/known.json`,
and `--check` compares the output with the committed files.

- **sq-nN**: squares 1..N in the smallest square, OEIS A005842. The board
  has the side of a next-fit-decreasing shelf packing.
- **rect-nN-WxH**: squares 1..N in a fixed W × H box. For N = 15 to 22, the
  optimal box of Huang and Korf (feasible) and three infeasible candidates
  of at most the optimal area, from the candidate rule of Simonis and
  O'Sullivan. Six small boxes with N = 5 to 8 are used for the cross-check.
- **partridge-nN**: k squares of side k for k = 1..N, minimising the side on
  the post's board of side 2 T_N. Perfect packings exist from N = 8.

[SOURCES.md](SOURCES.md) records where the answers come from, under what
terms and two misprints in the literature.

## Configurations

`bench.py` has two preliminary run sets, each with one time limit, and
the final grid (see [The final grid](#the-final-grid)):

| run set | cells | limit |
|---------|-------|-------|
| `main` | every cell of `MAIN` | 60 s |
| `long` | every cell of `LONG` | 300 s |
| `final` | every cell of `FINAL` | 300 s |

A configuration is a solver with its fixed search (the model's
annotations) or with free search: `gecode`, `chuffed`, `chuffed-free`,
`huub`, `huub-free`, `cpsat` and `cpsat-free`. Each solver gets instances
matched to its strength, since the comparison is only within a solver and
Chuffed, Huub and CP-SAT prove in a second what takes Gecode a minute.
Every blackbox model runs with the same configuration as the plain model it
extends.

The `main` cells:

| Configurations | Instances | Models |
| --- | --- | --- |
| `gecode` | sq-n18..23 | so-split, so-split-strip, so-split-waste, lb-disj, bb-colmajor, bb-colmajor-waste |
| `gecode` | the 14 rectangles with N = 18..21 | so-split, so-split-strip |
| `gecode` | sq-n13..17 | lb-disj, bb-colmajor |
| `gecode` | partridge-n8..10 | lb-disj, bb-colmajor, cheb-shell, bb-chebyshev, bb-chebyshev-waste, so-split, so-split-strip |
| `chuffed`, `chuffed-free` | partridge-n8..10 | cheb-shell, bb-chebyshev, so-split, so-split-strip |
| `chuffed`, `chuffed-free` | sq-n20..24 and the 8 rectangles with N = 19..22 that Chuffed does not prove in a second | so-split, so-split-strip |
| `huub`, `huub-free`, `cpsat`, `cpsat-free` | the same squares and rectangles as Chuffed | so-split, so-split-strip |

At 300 s, the `long` run set reruns each side of the study's decisive
pairs that did not finish within 60 s, in `gecode`, `chuffed`, `huub` and
`cpsat`. It also runs the partridge cells of `gecode`,
`chuffed` and `chuffed-free` at 300 s, where the anytime quality of the
order searches shows.

Every run gets one thread and a 4 GB memory cap.

### The final grid

`bench.py final` runs every cell at 300 s, compilation included. Each
configuration keeps the instances its x-first models ran in `main`
(`FINAL_INSTANCES`): sq-n18..23, the 14 rectangles with N = 18..21 and
partridge-n8..10 for `gecode`; sq-n20..24 and the 8 hard rectangles for
the other configurations, with partridge-n8..10 also for `chuffed` and
`chuffed-free`. Huub and CP-SAT ran no partridge instances in `main` and
run none here.

Each configuration runs one plain and one blackbox model per family
(`FINAL_MODELS`), chosen from the preliminary runs. On the squares and
rectangles, the choice follows the analysis's rule: most instances
solved, ties broken by mean PAR2. Partridge measures the quality of the
best packing found, so there the choice follows the partridge table:
fewest instances without a packing, then the smallest sum of sides over
N = 8..10, at 300 s, with ties broken at 60 s. The pair is `so-split` and
`so-split-strip` everywhere except Gecode's partridge runs:

- Gecode, squares: `so-split` proves 4 of sq-n18..23, `lb-disj` none.
  `so-split-strip` proves 5, `so-split-waste` and `bb-colmajor-waste` 4
  and `bb-colmajor` 1.
- Gecode, rectangles: `so-split-strip` proves 12 of 14, `so-split` 8.
- Gecode, partridge: `cheb-shell` and `bb-chebyshev`. At 300 s,
  `cheb-shell` and `lb-disj` end on sides 37, 47 and 57; at 60 s, `lb-disj`
  ends on 48 for N = 9. `bb-colmajor` ends on 46 for N = 9 at 300 s, one
  side better than `bb-chebyshev`. That is one run, within noise, and the
  two tie at 60 s, so we take `bb-chebyshev`, which extends `cheb-shell`
  with the same search and keeps the pair like for like. The x-first
  models find no packing for N = 9 and 10, although `so-split-strip` is
  the only model to prove N = 8.
- Chuffed, partridge, fixed search: at 300 s, `so-split` and
  `so-split-strip` end on 36 (proved), 46 and 56; `cheb-shell` on 37, 46
  and 57; and `bb-chebyshev` on 37, 47 and 57. At 60 s, the x-first models
  still end on 90 for N = 10.
- Chuffed, partridge, free search: all four models end on 36 (proved), 46
  and 56 at both limits. The analysis's rule breaks the tie: `so-split`
  has the lower PAR2 among the plain models and `so-split-strip` among
  the blackbox ones.
- Everywhere else, only `so-split` and `so-split-strip` ran. `so-split`
  is the best plain model in Gecode and Chuffed
  ([Choosing the baseline](#choosing-the-baseline)).

The final grid drops the second pass at 300 s (since every run now gets
300 s) and the models that only tried other variants: the 2D bound and the
order models outside Gecode's partridge runs, including the pair on
sq-n13..17.

The final grid is written as run set `main`, so the analysis reads it.
Without a long run set, `long.csv` stays empty. Where `so-split` did not
run, as on Gecode's partridge instances, the best-against-best summary
compares the variants on all the instances of the family.

### Runs reused from the study

The study already ran much of this grid: `main` runs in campaign 1 (at
60 s), and `long` runs in its second pass and its partridge runs (both at
300 s). They ran on the same
machine with the stack pinned in `software/`: MiniZinc 2.11.0, Chuffed
0.14.0 and the Huub and CP-SAT proofs of concept. For Gecode, the study and
the gap runs used 6.6.1, whereas `software/` pins 6.6.2. The two versions
explore the same search trees here. In the cross-check, every Gecode run
has the same nodes, failures and solutions under both. The study's runs are
imported rather than repeated. For every file a record names, `study.py`
checks that the study's copy still has the digest recorded at run time. It
also checks that each model and search file matches this experiment's copy
(apart from comments, layout, the order of includes and the line naming the
blackbox library) and that each instance file is identical. For the blackbox
library, it checks that the binary was built after its sources last changed.
Those sources must match the ones this experiment's blackbox started
from, apart from comments and layout (`study.py` records their digests). Each
record's search must be the one `bench.py` uses for its family.

`bench.py gaps` runs the rest. Those timed on 4 December 2026 at a load
average of 5.5 complete the fair-search pairs:

- Gecode's `lb-disj` on sq-n18..23, which completes the `bb-colmajor`
  pair there;
- Gecode's `so-split` and `so-split-strip` on partridge at 60 s;
- Chuffed on partridge: fixed search with `so-split` and
  `so-split-strip` at 60 s and 300 s, free search with all four models at
  60 s and free search with `cheb-shell` and `bb-chebyshev` at 300 s (the
  study ran Chuffed's fixed search only with the order models, and its
  free search only with the x-first models at 300 s);
- Huub and CP-SAT with free search on sq-n20, sq-n24, rect-n20-76x38 and
  rect-n22-98x39 (the study ran free search on the other instances only).

The others, timed on 6 December 2026 at a load average of 4.7 to 5.7,
give Huub and CP-SAT the instances Chuffed runs. To fit its time budget,
the study ran them on four of Chuffed's five squares and six of its eight
rectangles; these runs add sq-n21, rect-n21-88x38 and rect-n22-91x42 with
both models and both searches.

The analysis joins the two sets, and its `source` column records where
each run came from. The study timed each packing run once and recorded
no peak memory. Its records keep each solution's objective but not its
coordinates, so the validator that ran during the study is the only check
on those solutions.

## Running

Set up the stack first (see the top-level README). `install.sh` builds the
blackbox library and writes `models/blackbox_libs.mzn`, which holds its
absolute path and is not in git.

```sh
uv run python packing/study.py                          # import the study's runs
uv run python packing/bench.py gaps --name prelim --jobs 4
uv run python packing/analysis.py --name prelim --report packing/report/data
cd packing/report && latexmk preliminary
```

The final runs on SLURM, analysed without the study's or the preliminary
runs:

```sh
uv run python packing/bench.py final --name final --slurm
uv run python packing/analysis.py --name final --no-import
```

`study.py --from <results directory>` reads the study's records from
another location. To run the whole preliminary grid instead, use
`bench.py all --name <name>` and `analysis.py --name <name>
--no-import`. `bench.py <run set>` runs one run set, and `--dry-run` prints
what it would run. Raw results go to `results/<name>/`, and the analysis
writes its CSVs next to them.

## Correctness

`make -C packing check` runs all of the following:

- `tests/test_core.cpp`, built from source, checks the library against
  brute force on small boards. The order propagator's
  bounds are exactly the first and last free positions of each square in
  the order, on every partial placement of small square sets. The waste
  and strip tests never reject a partial packing that brute force can
  complete, accept every complete packing, agree with a naive restatement
  of their rule and never raise the side above the smallest completable
  side. The study's mutation checks show that the tests have teeth:
  weakening the strip's run length, the strip's room or the order's board
  cap makes checks fail.
- The library check: the installed library (the one the models load) fails
  on columns that overlap in x under `strip` and leaves them alone under
  `waste`, raises the side and the order bounds as expected and rejects
  bad arguments.
- The data checks: the instances regenerate byte for byte, and
  `brute.py`, an exact packer without a CP solver, reproduces A005842 for
  N = 2..8, the partridge optima for N = 2 and 3 and the answers for the
  small rectangles in `known.json`.
- The validator checks: it accepts a known optimal packing and rejects
  broken ones.
- The import and analysis checks: the study's names map to this
  experiment's, the import ignores only what it should while rejecting
  a record with the wrong search and the analysis flags disagreeing optima.
- `crosscheck.py`, through `bench.py` and the collector, at 20 s.
  Every model runs with every configuration on sq-n4..9,
  partridge-n3 and n4 and the six small rectangles. The square and
  partridge instances also run with the other search. Gecode then runs
  `so-split`, `so-split-strip` and `bb-colmajor-waste` on boxes: for
  N = 4..7, every W × H box with W ≥ H ≥ N and an area from the squares'
  total to 1.3 times it. Every solution must pass the validator. Every square
  and partridge instance must have exactly one proved optimum (equal to
  brute force's), and every run that decides a rectangle or box must agree
  with brute force. Runs that reach the limit are listed, not failed.
  Every run finishes, and every solution passes the validator.

`validate.py` checks every solution from the instance file alone: that
every square lies on the board and inside the reported side, that no two
squares overlap on a cell grid and that the objective is the side. With
`known.json`, it also checks that no solution is reported for an infeasible
box and that no side is below a known optimum. The analysis runs it on
every solution of every run and fails if two runs prove different optima,
if a proved optimum differs from `known.json` or if a run decides a box
wrongly.

### A bug the cross-check found

The study's first cross-check called two feasible boxes (5 squares in
12 × 5 and 6 in 11 × 9) infeasible in every configuration. The empty-strip
rule forbade gaps 1..g(k) to both borders of an axis. Its argument moves a
square to the nearer border and leaves the whole slack on the other side,
so it holds only when that slack exceeds g(k). For example, the 4 × 4
square in a box 5 high always leaves a gap of 1. The rule now applies per axis only under
that condition. The condition holds at compile time on every benchmark
instance, so the benchmark models did not change, and the box set includes 12 × 5.

## Differences from the study

- The grid is complete for fair search: see
  [Runs reused from the study](#runs-reused-from-the-study).
- The blackbox library is built by CMake's Release build (`-O3 -DNDEBUG`)
  instead of the study's Makefile (`-O3`). The library has no assertions,
  so the binaries do the same work, and `study.py` checks that the sources
  are the same.
- Five wrappers that the study wrote and never ran in its campaign are
  gone: `cheb-shell-waste`, `lb-disj-waste`, `bb-colmajor-strip`,
  `so-interval-strip` and `so-interval-both`.
- The cross-check runs through the campaign's own path (`bench.py`,
  mzn-bench and the collector) instead of a separate script, at 20 s with every
  configuration, including Huub and CP-SAT. The study's separate
  box test is now part of it.
- The validator also checks the reported objective.

## Limitations

- **The baseline is only as strong as we could make it in MiniZinc.**
  Huang and Korf's dedicated packer proves N = 27 in 35 minutes; here the
  square problem stops at N = 22 or 23 within 60 s. Neither their code nor
  Simonis and O'Sullivan's was run.
- **Huub's fixed search is not the same as the others'.** Huub has no
  `indomain_split` and falls back to `indomain_min` with a warning, so its
  fixed search branches on x then y, smallest value first. The plain and
  blackbox models still share it. With free search, Huub proves all four
  square instances, including sq-n24, which its fixed search does not prove
  in 60 s.
- **Propagation order is part of the effect in Gecode.** Gecode's
  `cumulative` and `nooverlap` are not idempotent, so adding a propagator
  changes the fixpoints reached. Node ratios measure the whole
  configuration, which is why `so-split-both` can explore more nodes than
  `so-split-strip`.
- **The reasons are dense.** Every explanation of the side bound cites
  every coordinate bound, so the learning solvers get long nogoods that
  generalise poorly. This experiment measures that cost; it does not avoid
  it.
- **The partridge family is weak evidence.** It has three instances, and
  only N = 8 is ever proved, so any gain from a blackbox rests on one
  instance.

## Results

Preliminary results are in `report/preliminary.tex`.
