% y = scramble(x) as a table: the reference for scramble.mzn.
include "table.mzn";
int: n;
array[1 .. n] of var 0 .. 10: x;
array[1 .. n] of var 0 .. 10: y;
constraint :: "y is scramble(x)"
forall (i in 1 .. n) (
    table(
        [x[i], y[i]],
        array2d(1 .. 11, 1 .. 2, [if j == 1 then v else (7 * v + 3) mod 11 endif | v in 0 .. 10, j in 1 .. 2]),
    )
);
constraint :: "x budget"
sum(x) <= 2 * n;
solve maximize sum (i in 1 .. n) (y[i] * i) - sum(x);
output ["obj = \(_objective);\nx = \(x);\ny = \(y);\n"];
