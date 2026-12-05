% Generalised assignment, maximising total profit (OR-Library gap1 to gap12).
include "gap.mzn";

constraint :: "Instance is a maximisation"
assert(maximise, "gap-max.mzn: the instance's objective_sense is not max; use gap-min.mzn");

solve :: gap_search maximize total_value;
