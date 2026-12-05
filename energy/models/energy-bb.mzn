% One blackbox energetic-reasoning propagator per cumulative relaxation,
% shared part. Included by bb-exact.mzn and bb-weak.mzn, which declare
% energy_resource with the library and its mode.
%
% The propagator (blackboxes/energy_bb.cpp) knows the exact area of every
% rectangle. For time windows built from the task bounds it computes the
% least area each rectangle must place inside the window, over every shape
% still possible, fails on overload, raises the capacity lower bound, and
% prunes start, end, width and height bounds. It is added on top of the
% model's own relaxations.
include "experimental/blackbox.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Propagator
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The library gets the number of tasks and their energies (the areas). It is
% a function rather than a parameter because MiniZinc 2.11.0 copies the
% defining expression of a parameter named in a blackbox annotation into the
% FlatZinc without evaluating it (libminizinc #1123).
function list of string: energy_blackbox_args() = [show(n_rects), join(",", [show(area[i]) | i in Rect])];

% The variable list of one resource: the capacity, then start, end,
% duration and usage of each task.
function list of var int: energy_tasks(
    var int: capacity,
    array[Rect] of var int: start,
    array[Rect] of var int: finish,
    array[Rect] of var int: duration,
    array[Rect] of var int: usage,
) =
    [capacity] ++ [
        v
      | i in Rect,
        v in [start[i], finish[i], duration[i], usage[i]]
    ];

% Rectangles stacked over y use the strip width; side by side over x they
% use the strip height.
constraint :: "Energy over y (blackbox)"
implied_constraint(energy_resource(energy_tasks(strip_width, y, top, height, width)));
constraint :: "Energy over x (blackbox)"
implied_constraint(energy_resource(energy_tasks(strip_height, x, right, width, height)));

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Reason blueprint
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Every output bound may depend on every task bound and on ub(capacity):
% one overload or one pruned start involves the energies of all tasks in a
% window, and the static blueprint cannot say which. lb(capacity) is never
% read. Chuffed explains each change with all 8 n + 1 literals; Gecode
% subscribes to every bound.
int: n_energy_vars = 1 + 4 * n_rects;
list of tuple(int, PropBnd): energy_reason_literals = [(1, PR_UB)] ++ [
    (k, bound)
  | k in 2 .. n_energy_vars,
    bound in PropBnd
];

% One comprehension over the variable indices returning a parameter: tuple
% literals with arrays inside crash MiniZinc 2.11.0 (libminizinc #1122).
list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): energy_reason = [
    (k, energy_reason_literals, energy_reason_literals)
  | k in 1 .. n_energy_vars
];

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): energy_resource_reason(
    list of var int: vs,
) = energy_reason;
