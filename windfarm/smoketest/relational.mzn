include "experimental/blackbox.mzn";

int: n = 4;
array[1..n] of var 1..3: x;

predicate even_sum(list of var int: xs)
  ::minizinc_value_propagator
  ::blackbox_exec("python3", ["bb_sum.py", "relational"]);

constraint even_sum(x);
constraint x[1] = 1 /\ x[2] = 2;

solve satisfy;
output ["x = \(x)\n"];
