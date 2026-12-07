# liblp_relax

`liblp_relax` is the LP-relaxation blackbox for the LP that the MiniZinc
compiler extracts from a linearised model. It generalises `lp_bb`
(`lp-relaxation/blackboxes/`), which needs every LP column to be a CP
variable with finite bounds and the objective given as c·x. The extracted LP
breaks all three assumptions. Its auxiliary columns are not CP variables,
some columns are continuous or have infinite bounds, and the objective is
usually a single column defined by an equality row. `lp_bb` stays as it
is, so its results do not move.

The propagator keeps `lp_bb`'s design: HiGHS 1.16.1 solves the relaxation
over the current bounds, and every bound comes from rounded duals evaluated
in exact 128-bit integer arithmetic. Section "The blackbox" of
`lp-relaxation/README.md` gives that argument. This file covers only what
differs.

| File | Contents |
| --- | --- |
| `lp_relax_core.hpp` | parsing, presolve and the propagator (namespace `lprelax`) |
| `lp_relax.cpp` | the `fzn_*` entry points and the statistics line |
| `tests/test_lp_relax.cpp` | the unit test, also built as the mutants |
| `CMakeLists.txt` | builds `liblp_relax` (installed to `<prefix>/lib`); `-DLP_RELAX_TESTS=ON` adds the test and mutants |
| `Makefile` | `make check` |

## Arguments

`fzn_init` receives exactly fifteen strings:

| # | Argument | Format |
| ---: | --- | --- |
| 0 | format tag | `lp_relax/1`; anything else is rejected |
| 1 | options | comma-separated `rcf` or `bound`, `warm` or `cold`, `reuse` or `fresh`, `presolve`, `scale=k`, `adapt` or `adapt=k`; the defaults are `rcf,warm,reuse,scale=20` and no back-off |
| 2 | sense | `max`, `min` or `sat` (no objective, only infeasibility pruning) |
| 3 | N | number of LP columns, at least 1 |
| 4 | lower bounds | N comma-separated integers or `-inf` |
| 5 | upper bounds | N comma-separated integers or `inf` |
| 6 | kinds | N characters, `I` (integer) or `C` (continuous), no separators |
| 7 | objective | comma-separated `j:c` pairs, j a 1-based column, c an integer; empty for `sat` |
| 8 | offset | one integer; 0 for `sat` |
| 9 | row senses | M characters from `L`, `G`, `E`; empty when M = 0 |
| 10 | rhs | M integers |
| 11 | row starts | M + 1 integers, CSR, 0-based |
| 12 | row columns | nnz integers, 1-based |
| 13 | row coefficients | nnz integers |
| 14 | links | L comma-separated 1-based columns; may be empty |

The blackbox's integer variables are `[z, v_1, ..., v_L]`, as `[lb, ub]`
pairs (`common/blackbox/bounds.hpp`). z is the CP objective variable (a
dummy fixed to 0 for `sat`); v_i is the CP variable of column `links[i]`.
A linked column must be integer and is linked at most once. Every finite
number in the data must have magnitude at most 2^53, so that it is exact
as a double. A row may list a column twice; parsing adds the entries.

Malformed arguments make `fzn_init` print `lp_relax: <message>` and return
null. `fzn_blackbox` with a null instance, or with arrays of the wrong
size, copies the bounds unchanged, which is always sound.

## Presolve

`fzn_init` presolves once on the static data. Neither step loses a point of
the original problem, so whatever the propagator prunes against the
presolved LP it may prune against the original.

### Objective substitution

When the objective has a single nonzero c_k
and some `E` row r has coefficient s = ±1 on column k, then
x_k = s(b_r − Σ_{j≠k} a_rj x_j) exactly. The library substitutes this into
the objective (new c and offset) and into every other row that contains k,
then deletes row r and column k. It uses the shortest such row and repeats
while the step applies, since the new objective can again be a single
column (a chain). Each product is checked, and a step that would leave a
coefficient, right-hand side or offset above 2^53 is skipped.

A finite static bound of x_k that the bounds of the other columns do not
already imply becomes a row on Σ_{j≠k} a_rj x_j. Deleting x_k's bounds
would only relax the LP, but that relaxation can lose every bound. When the
substitution cancels an auxiliary column out of the row that bounded it,
the objective column's bound may be the only thing that keeps the LP
bounded.

If column k is linked, its link stays, but it no longer has an LP column.
Its variable is still a blackbox input that nothing reads, and it never
receives a fixing. z is unaffected, and the cap applies to it as before.

### Bound inference (FBBT)

For the columns with an infinite static bound,
interval propagation over the rows runs for at most twenty rounds, in exact
integer arithmetic. It writes only the sides that were infinite in the data.
A derived bound rounds inward for an integer column and outward for a
continuous one, so it keeps every point of the column's kind. A column
whose derived bound would exceed 2^53 keeps its infinite side. When a
derived bound crosses the opposite bound of the same column, no point
exists, and every call fails.

## Each call

A linked column's box is its static bound intersected with the current
bounds of its CP variable; an internal column's box is its static bound.
An empty intersection fails the call, since every point meets the static
bounds. A CP bound beyond 2^53 is ignored, which only relaxes the LP. The
call then proceeds as in `lp_bb` (fail on an exactly checked Farkas ray or
when the cap is below the incumbent, cap z, and with `rcf` tighten linked
columns against the incumbent), with these differences.

- The bound B = Σ_i Y_i b_i + Σ_j max(D_j lb_j, D_j ub_j)
  needs a finite bound on the side that D_j selects, and the Farkas check
  needs the finite side of each column with g_j ≠ 0. When an attempt needs
  an infinite side, the library retries once with the duals (or the
  normalised ray) reconstructed as rationals with denominators up to 10^4
  and a common denominator Q ≤ 2^40, and uses S = Q in place of 2^k. The
  weak-duality argument holds for any multipliers with the allowed signs
  and any S > 0, so the retry is as safe as the first attempt. It helps
  because the exact dual of a basic unbounded column gives it a reduced cost
  of exactly zero, which rounding to 2^-k can miss. When the retry fails as
  well, the call changes nothing and counts as a skip. On finite boxes the
  retry never runs, so on an instance that `lp_bb` can also express the two
  libraries give identical outputs.
- The cap is ⌊B / S⌋ + offset, with the offset negated for a
  minimisation, rounded as `lp_bb` rounds. The fixing slack is
  B − S·(zlo − offset).
- Reduced-cost fixing covers only linked columns that survived
  presolve. The move is bounded by the column's box in the call, and the new
  bound goes to the linked variable's output if it tightens that.
- With `sat` there is no cap and no fixing. A certified Farkas ray fails the call by
  emptying z (ub = lb − 1), as `lp_bb`'s failure does.
- Without `adapt`, the output depends only on the input bounds and the
  data, as in `lp_bb`. `warm` starts from a root basis that `fzn_init`
  computes over the presolved static bounds, with linked columns at their
  static bounds. `reuse` clears the solver state before every call.

## Adaptive back-off

An LP that never prunes still costs a solve on every call. With `adapt=k`
(`adapt` alone means k = 1024), an LP solve that neither fails the node nor
changes a bound makes the library skip the following calls: one after the
first such solve, then two, four, and so on up to k. A solve that changes
something resets the interval. A skipped call returns its input unchanged.

Skipping is sound, since the LP only ever prunes and the CP model decides
every solution. The price is that the output now depends on the call
history, not only on the input: the same bounds can be pruned on one call
and left alone on a later, skipped one. The back-off counts calls, not
time, so a single-threaded run stays deterministic. The cap matters most
for Gecode, which calls a propagator on every bound change and so many
more times per node than Chuffed.

## Diagnostics

With `LP_RELAX_STATS=1`, the library writes one line to stderr when it
unloads, summed over all instances, with the fields of `lp_bb` and the
calls the back-off skipped:
`lp_relax calls= lp_solves= iterations= failures= farkas= tightened= fixings= skips= adapt_skips= lp_s= call_s=`.
With `LP_RELAX_VERBOSE=1`, `fzn_init` writes one line that describes the
presolved LP. It gives the columns (internal and linked), rows and nonzeros, whether
and how often the objective was substituted, the columns left with an
infinite side, the sides FBBT made finite, the links left without a column,
and whether FBBT proved the data infeasible.

## Correctness

`make check` builds the library, the test and the mutants under `nice -n 10`
against the HiGHS in `HIGHS_PREFIX` (default `../install`). It then runs
the test, which must report no error, and each mutant, which must report
unsound calls. The test uses fixed seeds and has these suites.

- `brute` uses random small integer programs with linked and internal
  columns. Some internal columns have an infinite static bound, defined by
  an equality row or bounded on one side by a row, so FBBT has bounds to
  recover. The objective is either c·x or a single column defined by an
  equality row, sometimes through a chain, sometimes also in a cut row,
  sometimes linked. The senses are max, min and sat. Every integer point,
  enumerated over all columns, that satisfies the rows and static bounds,
  lies in the box and meets the incumbent bounds must survive every output
  bound. The cap must equal the presolved LP's optimum rounded down, for
  k ≥ 20. The suite reports weak bounds but does not require their absence.
- `planted` has continuous internal columns, where enumeration is
  impossible. A planted point with rational coordinates satisfies every
  row, and it must survive whenever it lies in the box and meets the
  incumbent.
- `lp_bb` uses instances that both formats express (all columns linked,
  finite bounds, direct objective, no substitution). `liblp_relax` and
  `lp_bb` must give identical outputs call by call, and the cap must equal
  the LP optimum rounded down for k ≥ 20.
- `hand` covers an objective column defined by an equality row that also
  appears in a cut row (linked and internal, max and min), a chain, a fully
  substituted LP, the kept and the implied bound rows, a substitution
  skipped on overflow, the rational retry for a dual bound and for a Farkas
  ray (exact expected outputs), and FBBT rounding. The substitution cases
  are checked against brute force on every sub-box.
- `parse` checks that malformed arguments are rejected through `fzn_init`, and
  `fzn_blackbox` copies the bounds for a null instance or wrong sizes.

The `brute` and `planted` suites also check purity. A fresh HiGHS object gives
the reused object's output, and replaying the boxes in reverse order gives
the same outputs.

The mutants are `mutant_flip_sign` (the wrong dual sign convention),
`mutant_off_by_one` (a fixing range one too large), `mutant_subst_offset`
(the substituted offset with the wrong sign) and `mutant_fbbt_inward` (FBBT
rounding continuous columns inward). Only the planted suite catches the
last one, since it alone has continuous columns.

A skip is sound but loses pruning. Most skips are infeasible LPs for which
HiGHS returns no dual ray, which `lp_bb` shares.
