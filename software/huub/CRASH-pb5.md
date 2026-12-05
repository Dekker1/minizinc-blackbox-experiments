# Huub crash after the optimum on mkp pb5

Huub 100.1.0 crashes on the multidimensional knapsack instance pb5 from
OR-Library under free search. It prints the optimal solution, total profit
2139, and dies before it prints `==========`. The crash is in CaDiCaL 2.1.3,
the SAT solver under Huub, not in Huub itself. The blackbox proof of concept
plays no part, since stock Huub 100.1.0 crashes the same way. The cause
is a gap in CaDiCaL's conflict analysis when an external propagator gives its
reasons lazily, which is Huub's default. `software/huub` carries a patched copy
of CaDiCaL (`vendor/pindakaas-cadical`) that closes the gap. Upstream Huub's
`develop` branch does not crash after its move to CaDiCaL 3.0, but no release
contains that change yet.

## Reproduction

The FlatZinc is `crates/huub-cli/corpus/mkp_pb5.fzn.json`, compiled from the
model `models/mkp.mzn` with the data `instances/mkp/pb5.dzn` in the
`13-highs-lp-propagator` showcase of the blackbox-showcases project, which is
not part of this repository. The model is a plain integer program: 20
binary variables, a linear objective and linear capacity constraints. Run the
binary directly, not through `minizinc`, which reports the crash only as
`=====ERROR=====`:

```sh
huub -f crates/huub-cli/corpus/mkp_pb5.fzn.json; echo "exit $?"
```

Before the fix, every run printed the solution and then crashed after about
0.2 seconds: exit 138 (SIGBUS) for the pinned build in `software/install` and
exit 139 (SIGSEGV) for a stock 100.1.0 build. Without `-f`, Huub follows the
search annotation alone, and it finishes normally. With `--reason-eager true`
it also finishes normally.

Greedy reduction (dropping constraints and variables, and shrinking
coefficients, while the crash remained) brought pb5 down to 20 variables and
four constraints, optimum 1771. The search annotation has to stay. Even under
`-f`, Huub starts with the annotated search and switches to its own after 1000
conflicts, and without the annotation the reduced instance solves without a
crash. The reduced instance did not shrink further, so it is not in the
corpus.

The smallest reproduction is the unit test
`lazy_reasons_lowering_the_conflict_level` in
`crates/huub/src/solver/engine.rs`. It needs no Huub propagator, only
CaDiCaL and a hand-written external propagator over four variables, and it
crashes on every run without the fix.

## Backtrace

The stock 100.1.0 release build in lldb:

```text
* thread #1, name = 'main', stop reason = EXC_BAD_ACCESS (code=1, address=0x14438de80)
  * frame #0: huub`CaDiCaL::Internal::analyze() + 928
    frame #1: huub`CaDiCaL::Internal::cdcl_loop_with_inprocessing() + 252
    frame #2: huub`CaDiCaL::Internal::solve(bool) + 724
    frame #3: huub`CaDiCaL::External::solve(bool) + 572
    frame #4: huub`CaDiCaL::Solver::call_external_solve_and_check_results(bool) + 56
    frame #5: huub`CaDiCaL::Solver::solve() + 88
    frame #6: huub`<Huub's solve loop, no symbols>
    ...
```

A debug build of `software/huub`, where CaDiCaL's assertions are on, stops
earlier and says why:

```text
Assertion failed: (i > 0), function analyze, file analyze.cpp, line 1098.
```

That assertion guards the loop in `Internal::analyze` that walks the trail
backwards to find the first UIP of a conflict.

## Cause

Huub talks to CaDiCaL through IPASIR-UP, the interface for external
propagators. Huub propagates a literal without its reason clause, and CaDiCaL
asks for the reason when it needs it. With CaDiCaL's option `exteagerreasons`
set to 1, CaDiCaL asks for the reasons of all externally propagated literals at
the start of each conflict analysis, before it looks at their levels. With 0,
the lazy mode, it asks only for the reasons the analysis reaches. Huub uses the
lazy mode by default: `reason_eager` is false, and `crates/huub/src/lower.rs`
passes it on as `exteagerreasons`.

A lazily propagated literal has no known reason when CaDiCaL assigns it, so
CaDiCaL puts it on the current decision level. Its real level, the highest
level among its reason's other literals, may be lower. CaDiCaL 2.1.3 corrects
the level in one case only, when the reason simplifies to a unit and the
literal moves to level 0. During conflict analysis, `analyze_literal` asks
for the reason of each lazily propagated literal it meets. If the reason
simplifies to a unit because its other literals are all false at the root,
CaDiCaL moves the literal to level 0 and does not count it among the
conflict's literals on the conflict level (the `open` counter).

`analyze` has already chosen the conflict level by then, from the levels the
literals had before their reasons were known. If every literal of the conflict
on that level turns out to belong to level 0, `open` ends up 0 and no literal
on the trail matches the search. The loop

```cpp
while (!uip) {
  assert (i > 0);
  const int lit = (*t)[--i];
  ...
}
```

then reads past the start of the trail. With assertions, this is the failure
above. Without them, it reads `trail[-1]` and earlier entries as literals,
and the lookups with those values reach unmapped memory, which gives the
SIGSEGV or SIGBUS.

In the debug build on the reduced instance, the state at the assertion was:
conflict level 1, `open` 0, `i` 0. All six conflict literals were at level 0,
and three of them sat at the end of the trail, where level-1 assignments
belong, so they had been moved to level 0 in place.

The crash comes after the optimum because the conflict needs root-level
reasons. When Huub finds a solution, it adds the new objective bound as a
root-level clause (`bind_using_clauses(true)` in `huub-cli`). Once the bound
excludes everything that is left, Huub's propagators derive literals at
decision level 1 whose reasons rest only on root-level facts, namely the bound
and the units derived from it. The conflict among them is the one that should
end the search with the empty clause, and it is where analysis breaks.

## Fix

`vendor/pindakaas-cadical/vendor/cadical/src/analyze.cpp` adds a check in
`analyze`, after the conflict's literals have been analysed and before the
search for the UIP. If `open` is 0, it clears the analysis state and runs
`analyze` again. All reasons in the conflict are known by then, so the second
run computes the conflict level from the corrected levels. If they are all 0,
it learns the empty clause, and the instance is proven unsatisfiable (for an
optimisation problem, the last solution is optimal). The second run cannot hit
the same case, so the restart happens at most once per conflict. CaDiCaL 3.0
has dedicated code for literals whose level turns out lower than assumed,
`lazy_external_propagator_out_of_order_clause`, and corrects trail levels in
`fix_trail_levels`.

The fix needs a source copy of the CaDiCaL crate, since pindakaas-cadical
0.2.1 is the last 0.2 release. `vendor/README.md` describes the copy and its
two other, build-only changes.

Two tests cover the fix. Both crash without it:

- `lazy_reasons_lowering_the_conflict_level` in
  `crates/huub/src/solver/engine.rs` builds the situation directly. A root
  unit `root` holds, the propagator decides `decision`, and on level 1 it
  propagates `p` and `q` with the reasons `p \/ !root` and `q \/ !root`. Then it
  reports the conflict `!p \/ !q`. Both reasons simplify to units, so no
  conflict literal stays on level 1. The test expects
  `Unsatisfiable`.
- `mkp_pb5` in `crates/huub-cli/tests/flatzinc_tests.rs` runs the pb5
  FlatZinc with `-f` and checks the optimal solution and the `==========`
  marker.

`cargo test --workspace` passes with the fix.

## Upstream status

The bug is in CaDiCaL 2.1.3, so every Huub built on pindakaas 0.2 has it
when reasons are lazy. That includes stock 100.1.0, and `software/huub`
without the vendored CaDiCaL. Apart from that copy, `software/huub` differs
from 100.1.0 only in the blackbox proof of concept and upstream's diffn fix.

Upstream Huub moved to CaDiCaL 3.0 on `develop` in commit af68305 ("feat:
update to CaDiCaL version 3.0.0", 9 June 2026), through pindakaas 0.6. Its
parent, 422108d, crashed on pb5 and the reduced instance in three runs out of
three. af68305 and the tip of `develop` at the time of writing, 78429a3, did
not crash. In lldb, af68305 never reached
`lazy_external_propagator_out_of_order_clause` on these inputs, so its search
probably takes a different path. Which of CaDiCaL 3.0's guards would catch the
case is not shown, and the unit test has not been ported to pindakaas 0.6 to
check it. No Huub release contains af68305 yet; the latest release is
100.1.0.

Nothing has been reported upstream.
