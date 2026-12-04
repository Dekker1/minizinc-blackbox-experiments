% Regression test for FINDINGS.md #1: the objective must come from the
% blackbox, not from the par overload used to size its output.
%
% With x pinned to all-zeroes, bb_quad.py returns -(1+4+9+16) = -30.
% Writing `var int: obj = score(x)[1]` instead reports 0, silently.
include "experimental/blackbox.mzn";

array[1..4] of var 0..5: x;

function list of int: score(list of int: xs) = [0];
function list of var int: score(list of var int: xs)
  ::minizinc_value_propagator
  ::blackbox_exec("python3", ["bb_quad.py"]);

array[1..1] of var -1000..0: r;
constraint r = array1d(1..1, score(x));

constraint x = [0, 0, 0, 0];

solve satisfy;
output ["obj=\(r[1])\n"];
