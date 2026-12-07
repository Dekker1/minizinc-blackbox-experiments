% Linking case: an alias. assign[i, j] = bool2int(...) flattens to an alias of
% the bool2int result, and the linear constraints use the result. The links
% must follow the alias (GAP lost every link when they did not). The objective
% is a variable of its own, as in GAP: summing assign in the solve item would
% make assign a solve variable and hide the case.
array[1 .. 3, 1 .. 4] of int: weight = [|
      2, 3, 1, 4
    | 3, 1, 2, 2
    | 1, 2, 3, 1
|];
array[1 .. 3, 1 .. 4] of int: profit = [|
      5, 3, 6, 2
    | 4, 6, 3, 5
    | 6, 2, 4, 6
|];
array[1 .. 3] of int: capacity = [5, 4, 4];

array[1 .. 4] of var 1 .. 3: agent;
array[1 .. 3, 1 .. 4] of var 0 .. 1: assign;
var 0 .. 100: total;

constraint :: "Channel"
forall (i in 1 .. 3, j in 1 .. 4) (
    assign[i, j] = bool2int(agent[j] = i)
);
constraint :: "Capacity"
forall (i in 1 .. 3) (
    sum (j in 1 .. 4) (weight[i, j] * assign[i, j]) <= capacity[i]
);

constraint :: "Total"
total = sum (i in 1 .. 3, j in 1 .. 4) (profit[i, j] * assign[i, j]);

solve :: int_search(agent, input_order, indomain_min) maximize total;

output ["agent = \(agent);\n"];
