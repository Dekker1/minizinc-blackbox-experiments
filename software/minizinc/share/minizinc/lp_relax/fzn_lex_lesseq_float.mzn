/** @group lp_relax
  Left out of the LP relaxation: a lexicographic order (mostly symmetry breaking), whose linearisation added many rows but no bound in the challenge sweep (lp-auto/README.md). Leaving a constraint out only weakens the relaxation.
*/
predicate fzn_lex_lesseq_float(array[int] of var float: xs, array[int] of var float: ys) = true;
