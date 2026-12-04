include "experimental/blackbox.mzn";

int: n = 4;
array[1..n] of var 1..5: x;

% par overload: only its *length* is used, to size the output
function list of int: agg(list of int: xs) = [sum(xs), max(xs)];

function list of var int: agg(list of var int: xs)
  ::minizinc_value_propagator
  ::blackbox_exec("python3", ["bb_sum.py", "functional"]);

array[1..2] of var int: r = array1d(1..2, agg(x));

constraint r[1] = 12;
constraint r[2] = 5;

solve satisfy;
output ["x = \(x), r = \(r)\n"];
