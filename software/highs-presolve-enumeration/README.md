# HiGHS enumeration presolve bug

When solving the reference MIP of the constrained spanning tree prototype
(`blackbox-showcases/15-constrained-spanning-tree/reference.py`), HiGHS
1.16.0 with presolve on reported the instance g12m24-d4-s1 infeasible. The
instance has a tree of cost 293, which 35 CP solver configurations prove
optimal and which HiGHS also finds with presolve off. The fault was only in
MIP presolve, in the bookkeeping after the enumeration rule.

Upstream issue #3740, reported on 19 November 2026 against 1.15.1, 1.16.0
and `latest`, shows the same symptoms on other pure 0-1 models. PR #3819
fixed the bug on `latest` in 525f9f4 on 27 November, and 1.16.1
(2 December) includes the fix. `software/highs` is at 1.16.1, and
`check.sh` keeps the two models here as a regression test.

Files:

- `repro.mps`: the minimal reproduction, 22 rows and 29 binary columns.
- `g12m24-d4-s1.mps`: the full MIP of the instance, 109 rows and 108
  binary columns.

## The reproduction

`g12m24-d4-s1.mps` is the hop-indexed formulation that `reference.py`
builds, with readable names. `r_v` is 1 when node v is the centre, and
`z_u_v_h` is 1 when v hangs from u at level h. Every coefficient is ±1 and
every right-hand side is 0 or 1. The `highs` binary, run single-threaded,
gives:

| model | 1.16.0, presolve on | 1.16.0, presolve off | 1.16.1, presolve on |
| --- | --- | --- | --- |
| `g12m24-d4-s1.mps` | Infeasible | Optimal, 293 | Optimal, 293 |
| `repro.mps` | Infeasible | Optimal, 10 | Optimal, 10 |

This is not a tolerance or modelling problem on our side. Both the tree
that HiGHS returns with presolve off and a tree of cost 357 built without
any solver (rooted at node 2, which reaches every node in two hops)
satisfy every row exactly in integer arithmetic and pass the prototype's
validator.

Of the 24 presolve rules that `presolve_rule_off` can disable, enumeration
(bit 16, `presolve_rule_off=65536`) is the only one that gives the right
answer in 1.16.0 when switched off. With every other switchable rule off,
enumeration alone still makes HiGHS declare the instance infeasible. Delta
debugging under that criterion (presolve on infeasible, presolve off
optimal, enumeration off optimal) gave `repro.mps`. Brute-force enumeration
finds 27 feasible points and the optimum 10. HiGHS 1.16.0 calls `repro.mps`
infeasible for every random seed from 0 to 9.

## What goes wrong in 1.16.0

The enumeration rule takes rows with at most eight unfixed binaries, lists
all their solutions under domain propagation and draws conclusions from the
list. It derives fixings, cliques and pairs of columns that are equal or
complementary in every solution. A pair becomes a clique-table
substitution. Clique merging later deletes rows that the clique table
covers, and that deletion relies on every substitution and fixing being
applied afterwards. On `repro.mps`, a single presolve pass does this:

1. In row `arc_6_2_1` (`z_6_2_1 - r_6 <= 0`), the only solutions are 00
   and 11, so presolve records the substitution `z_6_2_1 := r_6`. Clique
   merging deletes the row.
2. In row `node_6` (`r_6 + z_9_6_2 + z_11_6_1 + z_11_6_2 = 1`), `r_6` is 0
   in every solution, so presolve fixes `r_6 = 0`.
3. `finaliseProbing` removes the fixed columns first and applies the
   substitutions afterwards. `r_6` is gone by then, so it skips the
   substitution. `z_6_2_1` stays free, and the row that tied it to `r_6`
   is already deleted.

Steps 1 and 2 are both correct, since `r_6` and `z_6_2_1` are 0 in all 27
feasible points. Step 3 turns the presolved model into a relaxation of the
original. A solution of the presolved model can set `z_6_2_1 = 1`, and
postsolve maps it to a point with `r_6 = 0` that violates `arc_6_2_1`.
HiGHS checks every postsolved point against the original model, logs
"Solution with objective ... has untransformed violations" and rejects it.
It then prunes the node anyway, so the search runs out of nodes and reports
Infeasible. On the full instance with default options, the log shows
rejected solutions with objectives from 237 to 369.

Pruning a node whose integral solution was rejected is a second, separate
fault. Upstream issue #3694 describes it, and PR #3734, also in 1.16.1,
makes the search keep branching below such a node.

## The fix

PR #3819 adds `HighsCliqueTable::fixSubstitutedCols`, which fixes the other
column of every substitution that has a fixed column (repeating for chains
of substitutions), and moves `applyConflictGraphSubstitutions` in
`finaliseProbing` before the removal of fixed columns. A substitution with
fixed columns is then skipped only when both its columns are fixed
consistently. The PR also adds two unit tests to
`check/TestPresolveRules.cpp`.

Checks:

- HiGHS 1.16.1 solves both models to their optima with presolve on.
- 1.16.0 with only the library part of PR #3819 applied also solves both,
  for random seeds 0 to 9 on `repro.mps`, and passes the PR's unit tests
  together with the rest of `[highs_test_presolve_rules]` (25 test cases,
  250 assertions). So this PR alone fixes the bug.
- That patched 1.16.0 and stock 1.16.0 solved 85 MIPs with presolve on,
  one thread and a 60-second limit. These were 54 reference MIPs of the
  constrained spanning tree prototype, the 20 reference MIPs of the
  planning and scheduling prototype that did not hit its time limit and
  the 11 small lp-relaxation instances. Every optimum that either build
  proved agrees with the recorded answer (the prototype's reference or the
  published optimum), and both builds found the two infeasible instances
  infeasible. Stock 1.16.0 is wrong only on g12m24-d4-s1.
- `check.sh` solves both MPS files through the installed `libhighs` with
  presolve on (`software/probe/highs_mip_presolve.py`) and fails if either
  is not solved to its optimum. Against 1.16.0 it reports both as
  infeasible.

## Where the bug could reach

The enumeration rule runs only when HiGHS presolves a MIP. LPs, including
LPs with presolve on, never reach it.

- The lp-relaxation blackbox (`lp-relaxation/blackboxes/lp_core.hpp`)
  passes a `HighsLp` without integrality, so HiGHS solves an LP. Presolve
  is off unless the `presolve` option enables it, and even then only LP
  presolve runs. The blackbox's bounds and Farkas infeasibility proofs
  were not affected.
- `lp-relaxation/instances/published.py` solves the root LP for the
  reduced-cost cut, so it was not affected.
- `lp-relaxation/crosscheck.py` (`mip_optimum`) and the test helper
  `mip_solution` in `lp-relaxation/tests/test_lp_relaxation.py` solve MIPs
  with presolve on, so they were exposed under 1.16.0. A false
  infeasibility makes both raise, and a wrong optimum would disagree with
  the published optima, which the cross-check compares against.
- In the planning and scheduling prototype, `reference.py` solves MIPs with
  presolve on and was exposed. `rootcut.py` solves an LP and was not.
- The constrained spanning tree prototype's `reference.py` has run with
  presolve off since it hit this bug, and it checks every answer against an
  exact feasibility test.

The prototypes load `libhighs` from the report checkout's
`software/install`, which stays on 1.16.0 until it is rebuilt from a commit
with `software/highs` at 1.16.1.
