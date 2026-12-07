/** @group lp_relax
  Orbitope, relaxed: the set-partitioning (kind 1) or set-packing (kind 2)
  rows stay; the lexicographic order of the columns, symmetry breaking whose
  linearisation added rows but no bound in the challenge sweep
  (lp-auto/README.md), is left out.
*/
predicate fzn_lex_chain_lesseq_orbitope(array[int, int] of var int: xs, int: _kind) =
    if 1 == _kind then
        forall (i in index_set_1of2(xs)) (
            1 == sum(row(xs, i))
        )
    elseif 2 == _kind then
        forall (i in index_set_1of2(xs)) (
            1 >= sum(row(xs, i))
        )
    else
        true
    endif;
