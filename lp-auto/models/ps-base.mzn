% Minimum-cost planning and scheduling, planning-scheduling/models/ps-base.mzn
% with the annotations of the automatic LP relaxation. With default=exclude,
% the LP holds the rows of ps-lp.mzn over assign: the channel to machine
% (whose linearisation has one assignment row per job), the excluded unfit
% assignments, the energy rows and the objective. Without --lp-relax the
% annotations have no effect, and the FlatZinc is that of the original
% (tests/test_models.py checks it).
%
% The original header follows.
%
% Minimum-cost planning and scheduling (Hooker, CP 2004; Operations
% Research 55, 2007): assign every job to one facility at a cost, and
% schedule each facility's jobs within their release times and deadlines
% under the facility's resource capacity.
%
% The shared formulation for every model variant; ps.mzn (plain) and
% ps-lp.mzn (LP blackbox) add the solve item. Options, as -D assignments:
%   formulation = "shared" (default): one start_time per job, and per facility a
%       cumulative over all jobs whose demand is zero unless assigned there;
%     "optional": a start_time per job and facility, absent unless the job is
%       assigned there, and per facility a cumulative over optional tasks;
%     "cumulatives": one cumulatives constraint over all jobs, with the
%       facility, duration and demand of each job as variables;
%   search = "assign" (default): every assignment, cheapest first, then the
%       schedule; "jobs": job by job in deadline order, its cheapest facility
%       first and then its earliest start;
%   energy_rows = true (default): Hooker's relaxation of the subproblem as
%       implied linear constraints (an energy bound per facility and window).
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_jobs;
int: n_machines;
set of int: Job = 1 .. n_jobs;
set of int: Machine = 1 .. n_machines;

% Processing time, resource use and cost of each job on each facility.
array[Machine, Job] of int: duration;
array[Machine, Job] of int: demand;
array[Machine, Job] of int: cost;
array[Machine] of int: capacity;
array[Job] of int: release;
% A job must finish by its deadline.
array[Job] of int: deadline;

opt string: formulation;
opt bool: energy_rows;
opt string: search;
string: form = formulation default "shared";
string: search_order = search default "assign";
bool: use_energy_rows = energy_rows default true;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Instance is non-empty"
assert(n_jobs >= 1 /\ n_machines >= 1, "need at least one job and one facility");
constraint :: "Known formulation"
assert(
    form in ["shared", "optional", "cumulatives"],
    "formulation is \"shared\", \"optional\" or \"cumulatives\"",
);
constraint :: "Known search"
assert(search_order in ["assign", "jobs"], "search is \"assign\" or \"jobs\"");
constraint :: "Data signs"
assert(
    forall (m in Machine, j in Job) (
        duration[m, j] >= 1 /\ demand[m, j] >= 0 /\ cost[m, j] >= 0
    ),
    "durations are positive, demands and costs non-negative",
);
constraint :: "Positive capacities"
assert(forall (m in Machine) (
    capacity[m] >= 1
), "capacities are positive");
constraint :: "Windows are non-empty"
assert(forall (j in Job) (
    0 <= release[j] /\ release[j] < deadline[j]
), "release < deadline");

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Job j can run on facility m: it fits its window and the capacity.
function bool: fits(Machine: m, Job: j) = duration[m, j] <= deadline[j] - release[j] /\ demand[m, j] <= capacity[m];

function int: energy(Machine: m, Job: j) = duration[m, j] * demand[m, j];

% Hooker's relaxation of facility m's scheduling problem: for every window
% [a, b] between a release time and a later deadline, the jobs on m whose
% windows lie inside it use at most capacity * (b - a) energy. Only rows
% that can bind are kept: their jobs' total energy exceeds the right-hand
% side.
set of int: Releases = {release[j] | j in Job};
set of int: Deadlines = {deadline[j] | j in Job};

function set of int: inside(int: a, int: b) = {j | j in Job where release[j] >= a /\ deadline[j] <= b};

array[int] of tuple(Machine, int, int): energy_windows = [
    (m, a, b)
  | m in Machine,
    a in Releases,
    b in Deadlines
        where a < b /\ sum (j in inside(a, b) where fits(m, j)) (energy(m, j)) > capacity[m] * (b - a)
];

% The jobs whose windows lie inside each energy window.
array[int] of set of int: window_jobs = [inside(w.2, w.3) | w in energy_windows];

int: horizon = max(deadline);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% assign[m, j] = 1 when job j runs on facility m (the LP's columns).
array[Machine, Job] of var 0 .. 1: assign;
array[Job] of var Machine: machine;
array[Job] of var 0 .. horizon: start_time;

var 0 .. sum (j in Job) (max (m in Machine) (cost[m, j])): total_cost;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% A job cannot go to a facility where it does not fit.
constraint :: "Unfit assignments are excluded"
forall (m in Machine, j in Job where not fits(m, j)) (
    assign[m, j] = 0
) :: lp_include;

% The 0/1 assignment and the facility choice describe the same decision.
constraint :: "Assignment channels to machine"
forall (j in Job, m in Machine) (
    assign[m, j] = bool2int(machine[j] = m)
) :: lp_include;

% Every job runs within its window on its facility.
constraint :: "Release time"
forall (j in Job) (
    start_time[j] >= release[j]
);
constraint :: "Deadline"
forall (j in Job) (
    start_time[j] + duration[machine[j], j] <= deadline[j]
);

% Each facility runs its jobs within its resource capacity.
constraint :: "Facility capacity (shared starts)"
forall (m in Machine where form = "shared") (
    cumulative(
        [start_time[j] | j in Job where fits(m, j)],
        [duration[m, j] | j in Job where fits(m, j)],
        [demand[m, j] * assign[m, j] | j in Job where fits(m, j)],
        capacity[m],
    )
);

% The optional formulation: job j's task on facility m is present exactly
% when j is assigned to m, and then starts with the job.
array[Machine, Job] of var opt 0 .. horizon: start_on = array2d(
    Machine,
    Job,
    [
        if form = "optional" /\ fits(m, j) then
            if assign[m, j] = 1 then
                start_time[j]
            else
                <>
            endif
        else
            <>
        endif
      | m in Machine,
        j in Job
    ],
);

constraint :: "Facility capacity (optional tasks)"
forall (m in Machine where form = "optional") (
    cumulative(
        [start_on[m, j] | j in Job where fits(m, j)],
        [duration[m, j] | j in Job where fits(m, j)],
        [demand[m, j] | j in Job where fits(m, j)],
        capacity[m],
    )
);

% The cumulatives formulation: one constraint over every facility, each job
% running on its chosen facility with that facility's duration and demand.
constraint :: "Facility capacity (cumulatives)"
if form = "cumulatives" then
    cumulatives(
        start_time,
        [duration[machine[j], j] | j in Job],
        [demand[machine[j], j] | j in Job],
        machine,
        upper_bound: capacity,
    )
endif;

% Hooker's subproblem relaxation, as implied linear constraints.
constraint :: "Energy per facility and window"
forall (w in index_set(energy_windows) where use_energy_rows) (
    let {
        Machine: m = energy_windows[w].1;
        int: a = energy_windows[w].2;
        int: b = energy_windows[w].3;
    } in
    implied_constraint(
        sum (j in window_jobs[w] where fits(m, j)) (energy(m, j) * assign[m, j]) <=
            capacity[m] * (b - a),
    ) :: lp_include
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Objective and search
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Total cost"
(total_cost = sum (m in Machine, j in Job) (cost[m, j] * assign[m, j])) :: lp_include;

% "assign": every (facility, job) pair by increasing cost, assigning it
% when possible, then the schedule, earliest start first. "jobs": job by job
% in deadline order, its facilities by increasing cost, then its start.
array[int] of tuple(Machine, Job): by_cost = sort_by(
    [(m, j) | m in Machine, j in Job where fits(m, j)],
    [cost[m, j] | m in Machine, j in Job where fits(m, j)],
);

array[int] of Job: by_deadline = sort_by(Job, [deadline[j] | j in Job]);

function array[int] of Machine: facilities_by_cost(Job: j) =
    sort_by([m | m in Machine where fits(m, j)], [cost[m, j] | m in Machine where fits(m, j)]);

ann: ps_search = if search_order = "assign" then
    seq_search([
        int_search([assign[p.1, p.2] | p in by_cost], input_order, indomain_max),
        int_search(start_time, smallest, indomain_min),
    ])
else
    seq_search([
        seq_search([
            int_search([assign[m, j] | m in facilities_by_cost(j)], input_order, indomain_max),
            int_search([start_time[j]], input_order, indomain_min),
        ])
      | j in by_deadline
    ])
endif;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

output [
    "{\"objective\": \(total_cost), \"machine\": \(machine), \"start\": \(start_time)}\n",
];
