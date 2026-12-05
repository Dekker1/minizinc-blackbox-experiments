% Gecode large neighbourhood search: the fixed search of search-fixed.mzn,
% restarted (run with --restart luby or constant), and after the first
% solution each restart keeps a random 30 % of the incumbent's successors
% (Gecode's relax_and_reconstruct relaxes 70 %). Gecode only.
include "gecode.mzn";

solve :: relax_and_reconstruct(succ, 70) :: seq_search([
    int_search(succ, first_fail, indomain_min),
    int_search([depart], input_order, indomain_min),
    int_search(start, input_order, indomain_min),
    int_search([objective], input_order, indomain_min),
]) minimize objective;
