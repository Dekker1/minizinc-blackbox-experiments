% Single vehicle (or machine) with time windows and FIFO time-dependent
% transition times, in TD-TSPTW form: shared part.
%
% The vehicle leaves the depot, serves every customer once inside its start
% window and returns. Going from node i to node j when i ends at time t
% arrives at arr_ij(t), a nondecreasing (FIFO) integer function; waiting is
% allowed. The objective is the return time at the depot.
%
% The tour is circuit(succ) over the customers and the depot. Each allowed
% ordered pair gets one constraint time_dependent_transition(i, j, succ[i] =
% j) over leave[i] (end of service, or the departure for the depot) and
% reach[j] (start of service, or the return for the depot). The wrappers
% define it:
%   td-table.mzn     arr_ij tabulated, through element
%   td-pwl.mzn       exact compact piecewise-linear encoding
%   td-bb-pwl.mzn    one blackbox bounds propagator per pair (segments)
%   td-bb-sine.mzn   the same, evaluating the sine formula
% The solve item is in search-*.mzn.
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_customers;
set of int: Customer = 1 .. n_customers;

array[Customer] of int: release;
array[Customer] of int: latest_start;
array[Customer] of int: duration;

int: depot_ready;
% Latest return to the depot.
int: depot_due;
% Leaving the depot later than this cannot reach any customer in time.
int: latest_departure;

int: depot = n_customers + 1;
set of int: Node = 1 .. depot;

% arc_ok[i, j]: the earliest arrival at j from i meets j's latest start
% (preprocessing shared by every model).
array[Node, Node] of bool: arc_ok;
% Smallest transition time arr_ij(t) - t over the departure window of i.
array[Node, Node] of int: min_transition;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Enough customers"
assert(n_customers >= 2, "at least two customers are needed");

constraint :: "Valid windows"
assert(
    forall (i in Customer) (
        duration[i] >= 0 /\ release[i] <= latest_start[i]
    ),
    "every window must be non-empty and every duration non-negative",
);

constraint :: "Valid depot window"
assert(depot_ready <= latest_departure, "the depot must open before the last useful departure");

constraint :: "No self arcs"
assert(
    forall (i in Node) (
        not arc_ok[i, i]
    ),
    "arc_ok must exclude self arcs",
);

constraint :: "Non-negative transitions"
assert(
    forall (i, j in Node where arc_ok[i, j]) (
        min_transition[i, j] >= 0
    ),
    "transition times must be non-negative",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Departure window of node i: the domain of leave[i].
function int: depart_lo(Node: i) =
    if i = depot then
        depot_ready
    else
        release[i] + duration[i]
    endif;

function int: depart_hi(Node: i) =
    if i = depot then
        latest_departure
    else
        latest_start[i] + duration[i]
    endif;

% Shortest possible gap after customer i before the next customer starts.
function int: min_out_customer(Customer: i) =
    duration[i] + min([min_transition[i, j] | j in Customer where arc_ok[i, j]] ++ [0]);

% Shortest possible gap after customer i before the return.
function int: min_out(Customer: i) = duration[i] + min([min_transition[i, j] | j in Node where arc_ok[i, j]]);

function int: min_in(Customer: j) = min([min_transition[i, j] | i in Node where arc_ok[i, j]]);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

array[Customer] of var int: start :: output = [
    let {
        var release[i] .. latest_start[i]: s;
    } in
    s
  | i in Customer
];

var depot_ready .. latest_departure: depart :: output;

var depot_ready .. depot_due: objective :: output;

array[Node] of var Node: succ :: output = [
    let {
        var {j | j in Node where arc_ok[i, j]}: s;
    } in
    s
  | i in Node
];

% leave[i] has domain depart_lo(i) .. depart_hi(i), the index set of the
% tables in td-table.mzn.
array[Node] of var int: leave = [start[i] + duration[i] | i in Customer] ++ [depart];
array[Node] of var int: reach = start ++ [objective];

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "One tour through the depot and all customers"
circuit(succ);

constraint :: "Transition between consecutive nodes"
forall (i, j in Node where arc_ok[i, j]) (
    time_dependent_transition(i, j, succ[i] = j)
);

% Each customer is followed by another customer at least min_out_customer
% later, or by nobody, so these intervals never overlap. Every duration is
% positive, so the non-strict disjunctive is exact here. It is used because
% Chuffed 0.14.0's disjunctive_strict reports feasible instances of this model
% unsatisfiable (README.md, "Correctness").
constraint :: "Customers do not overlap"
implied_constraint(disjunctive(start, [min_out_customer(i) | i in Customer]));

constraint :: "Return after every customer"
implied_constraint(
    forall (i in Customer) (
        objective >= start[i] + min_out(i)
    ),
);

constraint :: "Every customer after the departure"
implied_constraint(
    forall (j in Customer) (
        start[j] >= depart + min_in(j)
    ),
);
