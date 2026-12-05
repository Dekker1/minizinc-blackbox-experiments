% Generalised assignment, minimising total cost (OR-Library gapa to gapd).
include "gap.mzn";

constraint :: "Instance is a minimisation"
assert(not maximise, "gap-min.mzn: the instance's objective_sense is not min; use gap-max.mzn");

solve :: gap_search minimize total_value;
