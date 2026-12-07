include "lp_relax_energy.mzn";

/** @group lp_relax
  Disjunctive, relaxed: the energy rows of a resource of capacity one
  (lp_relax_energy.mzn) next to the standard decomposition's pairwise
  disjunctions (see fzn_disjunctive_strict.mzn).
*/
predicate fzn_disjunctive(array[int] of var int: start, array[int] of var int: duration) =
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
        duration[i] = 0 \/ duration[j] = 0 \/ start[i] + duration[i] <= start[j] \/
            start[j] + duration[j] <= start[i]
    );
