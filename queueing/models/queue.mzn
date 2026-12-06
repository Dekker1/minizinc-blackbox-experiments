% Queueing control problem P1 (Berman, Wang and Sapna 2005), as solved with
% constraint programming by Terekhov and Beck (JAIR 2008). Shared part.
%
% A front room holds at most `capacity` customers (S). Customers arrive at
% rate `arrival_rate` (lambda, Poisson) and are served at rate `service_rate`
% (mu, exponential) by each worker in the front room. A policy is a sequence
% of switching points k_0 < k_1 < ... < k_{N-1} < k_N = S: there are i
% workers in the front room while the number of customers j satisfies
% k_{i-1} < j <= k_i. Minimise the expected waiting time Wq subject to the
% expected number of back-room workers B being at least `back_room_min`.
%
% Wq and B are expected values of a birth-death chain, nonlinear in the
% switching points. Every formulation states them as scaled integers,
% wq = ceil(scale * Wq) and b = floor(scale * B), so that all formulations
% optimise the same objective (precision 1 / scale). The wrappers define
% queue_policy(k, wq): wq is the scaled waiting time of policy k, and the
% policy meets the back-room requirement.

include "globals.mzn";
include "queue-eval.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Front-room capacity S.
int: capacity;
% Number of workers N, all cross-trained.
int: workers;
% Arrival rate lambda and service rate mu (customers per time unit).
int: arrival_rate;
int: service_rate;
% Required expected number of workers in the back room, Bl.
int: back_room_min;
% Scale of the integer Wq and B.
int: scale;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Valid sizes"
assert(
    workers >= 1 /\ capacity >= workers,
    "need at least one worker and capacity >= workers",
);
constraint :: "Valid rates"
assert(
    arrival_rate >= 1 /\ service_rate >= 1 /\ scale >= 1,
    "rates and scale must be positive",
);
constraint :: "Valid back-room requirement"
assert(
    back_room_min >= 1 /\ back_room_min < workers,
    "back_room_min must be in 1 .. workers - 1",
);
% The scaled values must fit in 32 bits (Chuffed); policy_value of the
% largest policy bounds both.
constraint :: "32-bit scaled values"
assert(
    wq_max < pow(2, 31) - 1 /\ scale * workers < pow(2, 31) - 1,
    "scaled Wq or B exceeds 32 bits; lower the scale",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

set of int: Point = 0 .. workers - 1;

% Scaled value of a policy at flattening time.
function tuple(int, int): value_of(array[int] of int: k) =
    policy_value(
        capacity,
        arrival_rate,
        service_rate,
        scale,
        k,
    );

% Wq and B are non-decreasing in every switching point (Berman et al.,
% Theorem 1), so the smallest policy (0, 1, ..., N - 1) and the largest
% (S - N, ..., S - 1) bound them.
tuple(int, int): smallest_value = value_of([i | i in Point]);
tuple(int, int): largest_value = value_of([capacity - workers + i | i in Point]);
int: wq_min = smallest_value.1;
int: wq_max = largest_value.1;
int: b_min = smallest_value.2;
int: b_max = largest_value.2;
% The back-room requirement, scaled. Exact: floor(scale B) >= scale Bl
% holds exactly when B >= Bl, as Bl is an integer.
int: b_required = scale * back_room_min;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Switching points; k_i in i .. S - N + i as in the paper. The array is
% built from local variables, so it needs :: output to appear in JSON
% output, which is what mzn-bench records.
array[Point] of var int: switching :: output = [ i:
    let {
        var i .. capacity - workers + i: k;
    } in
    k
  | i in Point
];

% Scaled expected waiting time, ceil(scale * Wq).
var wq_min .. wq_max: waiting;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% One more worker enters the front room at each switching point.
constraint :: "Switching points increase"
strictly_increasing(switching);

constraint :: "Policy value"
queue_policy(switching, waiting);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Objective
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The paper's search: switching points in index order, smallest value first.
% Free search (-f) replaces it for the learning solvers.
solve :: int_search(switching, input_order, indomain_min) minimize waiting;

output [
    "switching = \(switching);\n",
    "waiting = \(waiting);\n",
];
