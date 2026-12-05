% Scheduling with fixed work content, shared part.
%
% Each task has a work content W (a fixed energy) and may run with any
% integer shape (duration d, height h) with d * h = W and h in a given range;
% tasks without work keep a fixed duration and use no resource. All tasks
% share one renewable resource of fixed capacity, precedences must hold, and
% the makespan is minimised. The instances are derived from PSPLIB j30
% (instances/sched/generate.py). This is the discrete time/resource
% trade-off problem with exact work content.
%
% This file holds the data, the variables, the precedences, the area link
% (a table of the allowed shapes) and the energy bound on the makespan. The
% resource constraint is in the files included by each wrapper (sched-*.mzn),
% and the solve item in search-sched-*.mzn.
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_tasks;
set of int: Task = 1 .. n_tasks;
int: capacity;
array[Task] of int: work;
array[Task] of int: fixed_duration;
array[Task] of int: min_height;
array[Task] of int: max_height;
array[Task] of set of int: successors;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Tasks that use the resource.
set of int: Moldable = {i | i in Task where work[i] > 0};

% The durations task i can take.
function set of int: durations(Task: i) =
    if work[i] > 0 then
        {
            d |
            d in 1 .. work[i]
                where work[i] mod d = 0 /\ work[i] div d >= min_height[i] /\ work[i] div d <= max_height[i],
        }
    else
        {fixed_duration[i]}
    endif;

% Running every task alone at its longest duration is always feasible.
int: horizon = sum (i in Task) (max(durations(i)));

% The shape options, one per allowed (duration, height) pair.
array[int] of tuple(Task, int, int): shape_options = [
    (i, d, work[i] div d)
  | i in Moldable,
    d in durations(i)
];
set of int: ShapeOption = index_set(shape_options);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Capacity positive"
assert(capacity >= 1, "capacity must be positive");
constraint :: "Work and durations non-negative"
assert(
    forall (i in Task) (
        work[i] >= 0 /\ fixed_duration[i] >= 0
    ),
    "work and fixed durations must be non-negative",
);
constraint :: "Height range within capacity"
assert(
    forall (i in Moldable) (
        1 <= min_height[i] /\ min_height[i] <= max_height[i] /\ max_height[i] <= capacity
    ),
    "the height range of a task with work must be within 1..capacity",
);
constraint :: "Every task has a shape"
assert(
    forall (i in Task) (
        card(durations(i)) > 0
    ),
    "every task needs at least one allowed shape",
);
constraint :: "Successors are tasks"
assert(
    forall (i in Task) (
        successors[i] subset Task
    ),
    "successors must be task numbers",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

array[Task] of var 0 .. horizon: start;
array[Task] of var 0 .. horizon: duration;
array[Task] of var 0 .. capacity: height;
array[Task] of var 0 .. horizon: finish;

% The energy bound is the lower bound of the objective's domain.
var (sum (i in Task) (work[i]) + capacity - 1) div capacity .. horizon: makespan;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The shape of a task with work is one of its allowed pairs; a task without
% work has its fixed duration and no height.
constraint :: "Shapes (table)"
forall (i in Task) (
    if work[i] > 0 then
        table(
            [duration[i], height[i]],
            array2d(
                1 .. card(durations(i)),
                1 .. 2,
                [
                    v
                  | d in durations(i),
                    v in [d, work[i] div d]
                ],
            ),
        )
    else
        duration[i] = fixed_duration[i] /\ height[i] = 0
    endif
);

constraint :: "Finish times"
forall (i in Task) (
    finish[i] = start[i] + duration[i] /\ finish[i] <= makespan
);

constraint :: "Precedences"
forall (i in Task, j in successors[i]) (
    finish[i] <= start[j]
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

output [
    "{\"makespan\": \(makespan), \"start\": \(start), \"duration\": \(duration), \"height\": \(height)}\n",
];
