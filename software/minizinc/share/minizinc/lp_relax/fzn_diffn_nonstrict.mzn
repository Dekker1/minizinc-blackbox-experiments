/** @group lp_relax
  Left out of the LP relaxation: the pairwise big-M disjunctions of the decomposition added rows but no bound in the challenge sweep (lp-auto/README.md), and the area bound of fixed rectangles is a constant. Leaving a constraint out only weakens the relaxation.
*/
predicate fzn_diffn_nonstrict(
    array[int] of var int: x,
    array[int] of var int: y,
    array[int] of var int: dx,
    array[int] of var int: dy,
) = true;
