include "experimental/blackbox.mzn";

int: n = 4;
int: limit = 10;
array[1..n] of var 1..8: x;

predicate sum_le(list of var int: xs)
  ::minizinc_bounds_propagator
  ::blackbox_exec("python3", ["bb_sum.py", "bounds", "10"]);

% x_i's upper bound is explained by the *lower* bounds of all the other x_j;
% its lower bound is never tightened, so nothing explains it.
function list of tuple(int,
                       list of tuple(int, PropBnd),
                       list of tuple(int, PropBnd)):
    sum_le_reason(list of var int: xs) =
    [ (i, [], [(j, PR_LB) | j in index_set(xs) where j != i])
    | i in index_set(xs) ];

constraint sum_le(x);

solve maximize sum(x);
output ["x = \(x), sum = \(sum(x))\n"];
