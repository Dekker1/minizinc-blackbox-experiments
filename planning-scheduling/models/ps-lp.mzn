include "../../lp-relaxation/models/lp_bb.mzn";
% The LP blackbox on top of the plain model (ps-base.mzn), with the same
% search. The LP is the relaxation the plain model states as implied
% constraints: one assignment row per job and Hooker's energy rows. Solving
% it at every node bounds the cost by all rows at once and, with
% reduced-cost fixing, removes assignments that cannot beat the incumbent.
%
% -D fixing=false: the LP bound only, without reduced-cost fixing.
% -D basis="cold": solve every LP from scratch instead of the root basis.
% variants/bound.dzn and variants/cold.dzn set these for bench.py.
%
% lp_relaxation is lp-relaxation's generic predicate, unchanged; its library
% path comes from lp-relaxation/models/blackbox_libs.mzn, which
% software/install.sh writes on each machine.
include "ps-base.mzn";

opt bool: fixing;
opt string: basis;
bool: lp_rcf = fixing default true;
string: lp_start = basis default "warm";

% Columns: assign[m, j] in row-major order (facility m, job j).
int: n_lp_columns = n_machines * n_jobs;

% Rows: one equality per job, then one energy row per window.
array[int, int] of int: lp_matrix = array2d(
    1 .. n_jobs + length(energy_windows),
    1 .. n_lp_columns,
    [
        if r <= n_jobs then
            bool2int(j = r)
        else
            let {
                tuple(Machine, int, int): w = energy_windows[r - n_jobs];
            } in
            if m = w.1 /\ j in window_jobs[r - n_jobs] /\ fits(m, j) then
                energy(m, j)
            else
                0
            endif
        endif
      | r in 1 .. n_jobs + length(energy_windows),
        m in Machine,
        j in Job
    ],
);

constraint :: "LP relaxation (blackbox)"
implied_constraint(
    lp_relaxation(
        total_cost,
        [assign[m, j] | m in Machine, j in Job],
        false,
        [cost[m, j] | m in Machine, j in Job],
        ["E" | j in Job] ++ ["L" | w in energy_windows],
        [1 | j in Job] ++ [capacity[w.1] * (w.3 - w.2) | w in energy_windows],
        lp_matrix,
        lp_rcf,
        lp_start,
    ),
);

solve :: ps_search minimize total_cost;
