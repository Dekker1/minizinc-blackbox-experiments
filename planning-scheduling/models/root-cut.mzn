% The root cut: the root LP relaxation as one implied linear constraint, the
% strongest plain way to give a CP solver the LP's bound. Add this file to
% ps.mzn or ps-lp.mzn on the command line, with the instance's
% instances/published/rootcut/<name>.dzn (written by instances/hooker.py
% prepare from the committed root duals in instances/root_duals.csv).
%
% With integer duals Y_j for the job rows (free) and Y_w <= 0 for energy
% rows (any facility and window), every schedule satisfies
%   S * total_cost >= sum_j Y_j + sum_w Y_w * C_m (b - a) + sum D[m, j] assign[m, j],
% where D[m, j] = S cost[m, j] - Y_j - sum of Y_w * energy(m, j) over the
% windows of facility m that contain job j: weak duality, exact in integers.
% Bounds propagation on it caps the cost by the root LP and does
% reduced-cost fixing with the root duals against the incumbent.

int: root_dual_scale;
array[Job] of int: root_dual_job;
array[int] of Machine: root_window_machine;
array[int] of int: root_window_from;
array[int] of int: root_window_to;
array[int] of int: root_dual_window;

set of int: RootWindow = index_set(root_window_machine);

% The cut is valid only for duals of the right sign on non-empty windows.
constraint :: "Valid root duals"
assert(
    root_dual_scale >= 1 /\
    index_set(root_window_from) = RootWindow /\
    index_set(root_window_to) = RootWindow /\
    index_set(root_dual_window) = RootWindow /\
    forall (w in RootWindow) (
        root_dual_window[w] <= 0 /\ root_window_from[w] < root_window_to[w]
    ),
    "root duals: scale >= 1, one dual <= 0 per non-empty window",
);

array[Machine, Job] of int: root_reduced_cost = array2d(
    Machine,
    Job,
    [
        root_dual_scale * cost[m, j] - root_dual_job[j] - sum (
            w in RootWindow
                where root_window_machine[w] = m /\
                j in inside(root_window_from[w], root_window_to[w]),
        ) (
            root_dual_window[w] * energy(m, j)
        )
      | m in Machine,
        j in Job
    ],
);

int: root_cut_rhs = sum(root_dual_job) + sum (w in RootWindow) (
    root_dual_window[w] * capacity[root_window_machine[w]] * (root_window_to[w] - root_window_from[w])
);

constraint :: "Root cut"
implied_constraint(
    root_dual_scale * total_cost >= root_cut_rhs + sum (m in Machine, j in Job) (root_reduced_cost[m, j] * assign[
        m,
        j,
    ]),
);
