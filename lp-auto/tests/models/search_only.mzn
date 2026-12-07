% Linking case: a variable that only a search annotation uses besides its
% definition. The plain compilation keeps it, so it must be linked.
array[1 .. 5] of int: w = [3, 4, 2, 5, 1];
array[1 .. 5] of var 0 .. 1: x;
var 0 .. 15: load;

constraint :: "Capacity"
sum (i in 1 .. 5) (w[i] * x[i]) <= 9;
constraint :: "Load"
load = sum (i in 1 .. 5) (w[i] * x[i]);

solve :: seq_search([int_search([load], input_order, indomain_max), int_search(x, input_order, indomain_max)]) maximize
    sum (i in 1 .. 5) (i * x[i]);

output ["x = \(x);\n"];
