% x * y <= k as plain quadratic constraints: the reference for prodle.mzn.
int: k;
int: n;
array[1 .. n] of var 0 .. 7: x;
array[1 .. n] of var 0 .. 7: y;
constraint :: "products at most k"
forall (i in 1 .. n) (
    x[i] * y[i] <= k
);
constraint :: "x budget"
sum (i in 1 .. n) (x[i]) <= 3 * n + 4;
constraint :: "y budget"
sum (i in 1 .. n) (y[i]) <= 4 * n + 3;
solve maximize sum (i in 1 .. n) ((4 + i mod 3) * x[i] + (3 + i mod 2) * y[i]);
output ["obj = \(_objective);\nx = \(x);\ny = \(y);\n"];
