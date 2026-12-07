% The relaxation library's energy rows (software/minizinc/share/minizinc/lp_relax): a small
% satisfaction problem over one resource, whose solutions are counted with and without the LP
% (test_compiler.py). A row that cut off a solution would lose it from the count.
%
% `kind` (given with -D) picks the global: "cumulative" (variable demands and capacity),
% "optional" (cumulative over optional tasks) or "disjunctive" (variable durations).

include "globals.mzn";

string: kind;

constraint :: "Known kind"
assert(kind in ["cumulative", "optional", "disjunctive"], "unknown kind \(kind)");

int: n_tasks = 3;
set of int: Task = 1 .. n_tasks;

array[Task] of var 0 .. 4: start;
array[Task] of var 1 .. 2: duration;
array[Task] of var 1 .. 2: demand;
array[Task] of var bool: present;
var 1 .. 2: capacity;

% Each task has its own window, so the energy rows come in several windows
constraint :: "Windows"
forall (i in Task) (
    start[i] in i - 1 .. i
);

% A row is tight only where the energies are exact: at most one of presence, duration and demand
% is variable per task (lp_relax_task_energy)
constraint :: "Fixed parts"
if kind = "cumulative" then
    duration = [2, 1, 2]
elseif kind = "optional" then
    duration = [2, 1, 2] /\ demand = [1, 1, 1]
else
    true
endif;

constraint :: "Resource"
if kind = "cumulative" then
    cumulative(start, duration, demand, capacity)
elseif kind = "optional" then
    cumulative(
        [if present[i] then start[i] else <> endif | i in Task],
        duration,
        demand,
        capacity,
    )
else
    disjunctive(start, duration)
endif;

solve satisfy;
