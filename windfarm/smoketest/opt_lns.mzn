% The optimisation pattern the paper needs: CP owns feasibility, an external
% blackbox scores complete assignments, and a restart-driven LNS + simulated
% annealing loop does the searching (a value propagator gives no bound on the
% objective before a leaf, so plain branch-and-bound cannot prune).
include "experimental/blackbox.mzn";
include "experimental/on_restart.mzn";
include "globals.mzn";

int: n = 12;
int: cap = 40;

array[1..n] of var 0..9: x;

% feasibility is entirely CP's: a knapsack bound and an ordering symmetry break
constraint sum(x) <= cap;
constraint x[1] <= x[n];

function list of int: score(list of int: xs) = [0];
function list of var int: score(list of var int: xs)
  ::minizinc_value_propagator
  ::blackbox_exec("python3", ["bb_quad.py"]);

% NOTE: `obj` must be a *declared* variable bound by a constraint. Writing
% `var int: obj = score(x)[1]` makes it a defined variable, which MiniZinc
% reconstructs in the .ozn by calling the *par* overload -- so the reported
% objective would be the par stub's value, not the blackbox's.
array[1..1] of var -2000..0: r;
constraint r = array1d(1..1, score(x));
var -2000..0: obj = r[1];

int: percentage = 70;
float: initTemp = 200.0;
float: coolingRate = 0.05;

predicate simulated_annealing(float: initTemp, float: coolingRate) =
  let {
    var 0.0..initTemp: temp;
    var -2000..0: bound;
    float: y = ln(uniform(0.0, 1.0));
  } in if status() = START then temp = initTemp
       else temp = last_val(temp) * (1.0 - coolingRate)
            /\ bound = sol(obj) + ceil(y * temp)
            /\ obj > bound
       endif;

constraint simulated_annealing(initTemp, coolingRate);

solve
  :: seq_search([
       int_search(x, input_order, indomain_random),
       relax_and_reconstruct(x, percentage),
     ])
  satisfy;

output ["x = \(x), obj = \(obj)\n"];
