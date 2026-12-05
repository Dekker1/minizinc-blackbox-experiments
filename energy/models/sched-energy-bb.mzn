% The energetic-reasoning blackbox on the resource, shared part. Included by
% sched-bb-exact.mzn and sched-bb-weak.mzn. See energy-bb.mzn: the same
% library, with the moldable tasks and their work contents.
include "experimental/blackbox.mzn";

array[int] of int: moldable_tasks = [i | i in Moldable];
int: n_moldable = length(moldable_tasks);

% Library arguments: number of tasks and their energies (a function because
% of libminizinc #1123).
function list of string: energy_blackbox_args() =
    [
        show(n_moldable),
        join(",", [show(work[i]) | i in moldable_tasks]),
    ];

constraint :: "Energy (blackbox)"
implied_constraint(
    energy_resource(
        [capacity] ++ [
            v
          | i in moldable_tasks,
            v in [start[i], finish[i], duration[i], height[i]]
        ],
    ),
);

% Dense reason blueprint: every output bound cites every task bound and
% ub(capacity).
int: n_energy_vars = 1 + 4 * n_moldable;
list of tuple(int, PropBnd): energy_reason_literals = [(1, PR_UB)] ++ [
    (k, bound)
  | k in 2 .. n_energy_vars,
    bound in PropBnd
];
list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): energy_reason = [
    (k, energy_reason_literals, energy_reason_literals)
  | k in 1 .. n_energy_vars
];
function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): energy_resource_reason(
    list of var int: vs,
) = energy_reason;
