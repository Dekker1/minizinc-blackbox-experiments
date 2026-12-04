include "experimental/blackbox.mzn";

int: n = 4;
int: limit = 10;
array[1..n] of var 1..8: x;

predicate sum_le(list of var int: xs)
  ::minizinc_bounds_propagator
  ::blackbox_exec("python3", ["bb_sum.py", "bounds", "10"]);

constraint sum_le(x);

solve maximize sum(x);
output ["x = \(x), sum = \(sum(x))\n"];
