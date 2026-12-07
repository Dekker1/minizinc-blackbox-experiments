% Linking case (project-planning): top-level Booleans with a defining
% expression, used only in the output. The compiler defers their definitions,
% and the plain compilation computes them in the output model, so linking them
% would flatten their definitions into the CP model. They must be skipped.
array[1 .. 4] of var 0 .. 5: x;
var bool: big1 = x[1] >= 3 /\ x[2] <= 2;
var bool: big2 = x[3] >= 3 /\ x[4] <= 2;

constraint :: "Total"
sum(x) >= 10;

solve maximize sum (i in 1 .. 4) (i * x[i]);

output ["x = \(x);\nbig = \([big1, big2]);\n"];
