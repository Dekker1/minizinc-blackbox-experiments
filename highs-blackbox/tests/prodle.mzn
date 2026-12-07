% x * y <= k through a bounds blackbox; maximise a linear objective.
% testbb_lib comes from blackbox_libs.mzn, which software/install.sh generates.
include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";

int: k;
int: n;
array[1 .. n] of var 0 .. 7: x;
array[1 .. n] of var 0 .. 7: y;

predicate prodle(list of var int: xy) :: minizinc_bounds_propagator :: blackbox_dll(testbb_lib, ["prodle", "\(k)"]);

constraint :: "products at most k"
forall (i in 1 .. n) (
    prodle([x[i], y[i]])
);
constraint :: "x budget"
sum (i in 1 .. n) (x[i]) <= 3 * n + 4;
constraint :: "y budget"
sum (i in 1 .. n) (y[i]) <= 4 * n + 3;

solve maximize sum (i in 1 .. n) ((4 + i mod 3) * x[i] + (3 + i mod 2) * y[i]);
output ["obj = \(_objective);\nx = \(x);\ny = \(y);\n"];
