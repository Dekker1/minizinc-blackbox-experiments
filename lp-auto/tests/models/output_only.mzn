% Linking case: a variable that only the output item uses besides its
% definition. The plain compilation keeps it as an output, so it must be linked.
array[1 .. 5] of int: w = [3, 4, 2, 5, 1];
array[1 .. 5] of var 0 .. 1: x;
var 0 .. 15: load;

constraint :: "Capacity"
sum (i in 1 .. 5) (w[i] * x[i]) <= 9;
constraint :: "Load"
load = sum (i in 1 .. 5) (w[i] * x[i]);

solve :: int_search(x, input_order, indomain_max) maximize sum (i in 1 .. 5) (i * x[i]);

output ["x = \(x);\nload = \(load);\n"];
