include "lp_relax_energy.mzn";

/** @group lp_relax
  Strict disjunctive, relaxed: the energy rows of a resource of capacity one
  (lp_relax_energy.mzn) next to the standard decomposition's pairwise
  disjunctions, whose big-M rows carried most of the bound of a problem in the
  challenge sweep (lp-auto/README.md).
*/
predicate fzn_disjunctive_strict(array[int] of var int: start, array[int] of var int: duration) =
    lp_relax_energy(
        [true | i in index_set(start)],
        [lb(start[i]) | i in index_set(start)],
        [ub(start[i]) + ub(duration[i]) | i in index_set(start)],
        duration,
        [1 | i in index_set(start)],
        1,
    ) /\
    forall (i in index_set(duration)) (
        duration[i] >= 0
    ) /\
    forall (i, j in index_set(duration) where i < j) (
        start[i] + duration[i] <= start[j] \/ start[j] + duration[j] <= start[i]
    );
