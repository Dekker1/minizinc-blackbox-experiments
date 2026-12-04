include "experimental/blackbox.mzn";
int: n = 12;
int: cap = 40;
array[1..n] of var 0..9: x;
constraint sum(x) <= cap;
constraint x[1] <= x[n];
function list of int: score(list of int: xs) = [0];
function list of var int: score(list of var int: xs)
  ::minizinc_value_propagator ::blackbox_exec("python3", ["bb_quad.py"]);
array[1..1] of var -2000..0: r;
constraint r = array1d(1..1, score(x));
var -2000..0: obj = r[1];
solve maximize obj;
output ["x = \(x), obj = \(obj)\n"];
