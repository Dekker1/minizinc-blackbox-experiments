% y = scramble(x) through a value blackbox; maximise a linear objective.
% testbb_lib comes from blackbox_libs.mzn, which software/install.sh generates.
include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";

int: n;
array[1 .. n] of var 0 .. 10: x;

function list of int: scramble(list of int: xs) = [(7 * v + 3) mod 11 | v in xs];
function list of var int: scramble(list of var int: xs) :: minizinc_value_propagator :: blackbox_dll(
    testbb_lib,
    ["scramble"],
);

array[1 .. n] of var 0 .. 10: y = scramble(x);
constraint :: "x budget"
sum(x) <= 2 * n;
solve maximize sum (i in 1 .. n) (y[i] * i) - sum(x);
output ["obj = \(_objective);\nx = \(x);\ny = \(y);\n"];
