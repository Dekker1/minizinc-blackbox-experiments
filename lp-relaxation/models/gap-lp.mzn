% The LP blackbox for generalised assignment, added to gap-max.mzn or
% gap-min.mzn as a further model file, so that both run the same search:
%
%   minizinc models/gap-max.mzn models/gap-lp.mzn instance.dzn
%
% -D fixing=false (or variants/bound.dzn): the LP bound only, without
% reduced-cost fixing. -D basis="cold" (or variants/cold.dzn): solve every
% LP from scratch instead of from the root basis.
include "lp_bb.mzn";

opt bool: fixing;
opt string: basis;
bool: lp_rcf = fixing default true;
string: lp_start = basis default "warm";

% Columns: assign[i, j] in row-major order (agent i, job j).
int: n_lp_columns = n_agents * n_jobs;
function int: lp_column(Agent: i, Job: j) = (i - 1) * n_jobs + j;

% Rows: one equality per job (exactly one agent), then one capacity row per
% agent.
array[int, int] of int: lp_matrix = array2d(
    1 .. n_jobs + n_agents,
    1 .. n_lp_columns,
    [
        if r <= n_jobs then
            bool2int(c mod n_jobs = r mod n_jobs)
        elseif (c - 1) div n_jobs + 1 = r - n_jobs then
            resource[r - n_jobs, (c - 1) mod n_jobs + 1]
        else
            0
        endif
      | r in 1 .. n_jobs + n_agents,
        c in 1 .. n_lp_columns
    ],
);
constraint :: "LP columns in row-major order"
assert(forall (i in Agent, j in Job) (
    lp_matrix[n_jobs + i, lp_column(i, j)] = resource[i, j]
), "gap-lp.mzn: the LP matrix does not match the column order");

% The LP relaxation of the assignment and capacity rows over assign. It adds
% no solution and removes none, so it is an implied constraint.
constraint :: "LP relaxation (blackbox)"
implied_constraint(
    lp_relaxation(
        total_value,
        [assign[i, j] | i in Agent, j in Job],
        maximise,
        [value[i, j] | i in Agent, j in Job],
        ["E" | j in Job] ++ ["L" | i in Agent],
        [1 | j in Job] ++ capacity,
        lp_matrix,
        lp_rcf,
        lp_start,
    ),
);
