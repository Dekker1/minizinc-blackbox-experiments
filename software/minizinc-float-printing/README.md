# MiniZinc float printing fix

MiniZinc 2.11.0 writes floats with 16 significant digits, but a double needs
17 to read back as the same value. In FlatZinc, a bound that the compiler
derives from the exact doubles can then disagree with the printed
coefficients, and Gecode removes valid solutions. The queueing control
prototype (`blackbox-showcases/09-queueing-control`) ran into this. Its README
reports that both float models proved a worse policy optimal on q-s012-2, and
the PSums model reported q-s012-3 unsatisfiable. In the reruns below, the flow
model still proves the worse policy on q-s012-2 and PSums still reports
q-s012-3 unsatisfiable, but PSums finds the right optimum on q-s012-2.

Upstream `develop` fixed this on 1 December 2026, in 5bd157a ("Support ranges
in set literals and print floats exactly", PR #1129). No release has it yet.
`software/minizinc` carries the float part of that commit unchanged: two
includes and the body of `operator<<` for `FloatVal` in
`include/minizinc/values.hh`, plus upstream's test
`tests/spec/unit/output/show_float_roundtrip.mzn`. The patched compiler prints
the shortest representation that reads back exactly (`std::to_chars`). Drop
the change when the subtree moves to a release that contains the fix.

Files:

- `repro.mzn`: the smallest reproduction.
- `0001-Print-floats-with-the-shortest-representation-that-r.patch`: the same
  change as a patch against libminizinc 2.11.0, with Guido Tack as author.
- `issue.md`: draft of an upstream issue asking for the fix in a 2.11.x release.

## The reproduction

```minizinc
var 3..10: k;
var float: z = 4.0 / 3.0 * k;
solve minimize z;
```

The compiler computes `lb(z)` as `fl(fl(4/3) * 3) = 4.0`. Version 2.11.0 then
writes the coefficient `fl(4/3)` as `1.333333333333333`:

| value | as printed | exact double |
| --- | --- | --- |
| coefficient, 2.11.0 | `1.333333333333333` | 1.33333333333333303727… |
| coefficient, patched | `1.3333333333333333` | 1.33333333333333325931… |
| lower bound of `z` | `4.0` | 4.0 |

With the 2.11.0 coefficient, `k = 3` gives `z = 3.999999999999999`, below the
declared bound, and Gecode 6.6.2 proves `k = 4` optimal. The patched compiler
writes `1.3333333333333333`, and Gecode returns `k = 3`.

The same rounding reaches users without any solver involved: for
`constraint x = 0.1 + 0.2`, 2.11.0 prints the solution as `x = 0.3`, in both
dzn and JSON output, while the value is `0.30000000000000004`.

## Checks

The queueing runs used the prototype's float models on Gecode 6.6.2, with
two variants of `queue-float-common.mzn`. "Plain" uses `table[index]`, and
"workaround" is the prototype's `bounded_element`, which widens table lookups
by a relative 10⁻¹². Brute force gives the optima 8013 (q-s012-2) and 195441
(q-s012-3).

| compiler | lookups | flow, q-s012-2 | PSums, q-s012-2 | PSums, q-s012-3 |
| --- | --- | --- | --- | --- |
| 2.11.0 | plain | 13992 (wrong) | 8013 | UNSAT (wrong) |
| 2.11.0 | workaround | 8013 | 8013 | UNSAT (wrong) |
| patched | plain | 8013 | 8013 | 195441, policy (0, 6, 8, 11) |
| patched | workaround | 8013 | 8013 | 195441, policy (0, 6, 8, 11) |

Every answer is a proof of optimality or unsatisfiability within the time
limit (120 s for q-s012-2, 300 s for q-s012-3). With the patched compiler, these
instances no longer need the prototype's workaround (but see the residual risk
below).

MiniZinc's spec tests for Gecode give 18 failures with the patched build and
19 with the stock one, out of 1194 tests that run. The difference is upstream's
new test `show_float_roundtrip.mzn`, which the stock binary fails. The other 18
(checker, regex, parameter-file and JSON harness tests) fail on both builds.
Both drivers ran from the same install layout. A driver installed elsewhere
resolves the Gecode solver configuration to a different `mznlib`, which makes
four FlatZinc comparison tests fail for reasons unrelated to the fix.

## The PSums answer on q-s012-3

The prototype left open whether the false UNSAT came from the printing or from
unsound float propagation in Gecode. It comes from the printing. The FlatZinc
files that 2.11.0 and the patched compiler write for this instance have the
same structure, line for line, and differ only in 49 float literals. Hybrids of
the two files show that the constants inside `constraint` items decide the
answer, not the variable domains. Among those constants, one literal is enough:
the right-hand side of

```
constraint float_lin_eq([-0.9791666666666666,-1.0],[x,z],-10.77083333333333)
```

where `x = int2float(k_3)` and `z` is declared `0.0..7.833333333333332`. The
constraint says `z = c − fl(47/48) · x`, with `c = fl(11 · fl(47/48))`. The
compiler's double for `−c` is `-10.770833333333332`. Restoring only that
literal makes Gecode find the optimum; restoring every other literal leaves
the instance UNSAT.

At the optimal policy, `x = 11`, and `z` in exact arithmetic is

- −7.8 · 10⁻¹⁶ with the full-precision `c`, and
- −2.6 · 10⁻¹⁵ with the printed `c`.

Both are below the declared lower bound 0.0, which the compiler computed in
round-to-nearest double arithmetic. Gecode's outward-rounded propagation
absorbs the first difference but not the second. So Gecode is sound with
respect to the FlatZinc it receives, and the 16-digit constant pushes the
error past what its rounding covers.

That leaves a residual risk that the fix does not remove. MiniZinc derives
bounds with round-to-nearest arithmetic, so even an exactly printed FlatZinc
can declare a bound one rounding step tighter than the real value. In the
reproduction, `fl(4/3) · 3` is 3.99999999999999977796… in exact arithmetic,
below the declared 4.0. Gecode accepts both cases after the fix, but a model
whose derived bounds accumulate several rounding steps could still lose
solutions. The prototype's widened lookups guard against that and are worth
keeping in float models where the answer matters.

## Build requirement

`std::to_chars` for doubles needs GCC 11 or later (libstdc++), or libc++ with
a macOS deployment target of 13.3 or later. Upstream raised its macOS release
target to 13.3 for this. A cluster with an older GCC cannot build the patched
subtree.
