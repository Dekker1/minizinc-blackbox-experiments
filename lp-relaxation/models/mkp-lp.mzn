% The LP blackbox for the multidimensional knapsack, added to the plain model
% as a second model file, so that both run the same search:
%
%   minizinc models/mkp.mzn models/mkp-lp.mzn instance.dzn
%
% -D fixing=false (or variants/bound.dzn): the LP bound only, without
% reduced-cost fixing. -D basis="cold" (or variants/cold.dzn): solve every
% LP from scratch instead of from the root basis.
include "lp_bb.mzn";

opt bool: fixing;
opt string: basis;
bool: lp_rcf = fixing default true;
string: lp_start = basis default "warm";

% The LP relaxation of the capacity rows over the take columns. It adds no
% solution and removes none, so it is an implied constraint.
constraint :: "LP relaxation (blackbox)"
implied_constraint(
    lp_relaxation(total_profit, take, true, profit, ["L" | d in Dim], capacity, weight, lp_rcf, lp_start),
);
