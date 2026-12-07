% The plain model: ps-base.mzn with its search.
include "ps-base.mzn";

solve :: ps_search minimize total_cost;
