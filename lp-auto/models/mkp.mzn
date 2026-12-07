% Multidimensional 0/1 knapsack, lp-relaxation/models/mkp.mzn with the
% annotations of the automatic LP relaxation. Without --lp-relax the
% annotations have no effect, and the FlatZinc is that of the original
% (tests/test_models.py checks it).
%
% With --lp-relax-options default=exclude the LP holds the objective and the
% capacity rows, the LP of lp-relaxation/models/mkp-lp.mzn ("auto-matched").
% With the default, default=include, it also holds the cardinality bound,
% the dominance rows and, when enabled, the root cut ("auto-full").
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_items;
int: n_dims;
set of int: Item = 1 .. n_items;
set of int: Dim = 1 .. n_dims;
array[Item] of int: profit;
array[Dim, Item] of int: weight;
array[Dim] of int: capacity;
% For validation only, never read by the model: the proved optimum (0 if
% unknown) and the best value known from the literature.
int: known_optimum;
int: best_known;
% Root LP duals for the root cut, written by instances/published.py.
int: root_dual_scale;
array[Dim] of int: root_dual;

% Implied constraints and the search, chosen by the variant study.
% Each switch is an optional parameter, so -D can set it; unset, it takes
% the default after `default`.
opt bool: cardinality;
opt bool: dominance;
opt bool: root_cut;
bool: use_cardinality = cardinality default true;
bool: use_dominance = dominance default true;
bool: use_root_cut = root_cut default false;
% "efficiency": items by decreasing profit per normalised weight, take first;
% "input": items in file order, take first; "wdeg": dom/wdeg, take first.
opt string: search;
string: search_order = search default "efficiency";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Valid sizes"
assert(n_items >= 1 /\ n_dims >= 1, "mkp: need at least one item and one dimension");
constraint :: "Valid profits"
assert(forall (j in Item) (
    profit[j] >= 0
), "mkp: profits must be non-negative");
constraint :: "Valid weights"
assert(
    forall (d in Dim, j in Item) (
        weight[d, j] >= 0
    ) /\
    forall (d in Dim) (
        capacity[d] >= 0
    ),
    "mkp: weights and capacities must be non-negative",
);
constraint :: "Profit within 32 bits"
assert(sum(profit) < 2 ^ 30, "mkp: total profit must stay within 32 bits");
constraint :: "Valid search"
assert(
    search_order = "efficiency" \/ search_order = "input" \/ search_order = "wdeg",
    "mkp: search_order must be efficiency, input or wdeg",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Items that fit on their own; the others are fixed to 0.
set of int: Fits = {j | j in Item where forall (d in Dim) (
    weight[d, j] <= capacity[d]
)};

% Pseudo-utility of Senju and Toyoda: profit per unit of weight, each
% dimension normalised by its capacity.
array[Item] of float: efficiency = [
    profit[j] / max(1.0e-9, sum (d in Dim) (weight[d, j] / max(1, capacity[d])))
  | j in Item
];
array[int] of Item: by_efficiency = reverse(arg_sort(efficiency));

% Most items any packing can hold: in each dimension, the longest run of the
% lightest items that fits.
function int: max_items_in(Dim: d) =
    let {
        array[int] of int: sorted_w = sort([weight[d, j] | j in Item]);
    } in
    max([0] ++ [k | k in Item where sum (r in 1 .. k) (sorted_w[r]) <= capacity[d]]);
int: max_items = min([max_items_in(d) | d in Dim]);

% Item i dominates item j when it is worth at least as much and weighs no
% more in every dimension; ties between identical items go to the lower
% index. This is a strict partial order, and exchanging a dominated item
% for a dominating one never loses, so some optimum takes every item that
% dominates a taken item.
predicate dominates(Item: i, Item: j) =
    let {
        bool: no_worse = profit[i] >= profit[j] /\
        forall (d in Dim) (
            weight[d, i] <= weight[d, j]
        );
        bool: identical = profit[i] = profit[j] /\
        forall (d in Dim) (
            weight[d, i] = weight[d, j]
        );
    } in
    i != j /\ no_worse /\ (not identical \/ i < j);

% Root cut: with the integer duals Y >= 0 and the scale S of the data file,
% D_j = S p_j - sum_d Y_d w_dj are scaled reduced costs, and for every
% packing S p.x = Y.Wx + D.x <= Y.c + D.x (weak duality). Bounds propagation
% on S z - D.x <= Y.c is reduced-cost fixing with the root duals.
array[Item] of int: root_reduced_cost = [
    root_dual_scale * profit[j] - sum (d in Dim) (root_dual[d] * weight[d, j])
  | j in Item
];
int: root_cut_rhs = sum (d in Dim) (root_dual[d] * capacity[d]);
constraint :: "Valid root duals"
assert(
    forall (d in Dim) (
        root_dual[d] >= 0
    ) /\
    root_dual_scale >= 1,
    "mkp: root duals must be non-negative and the scale positive",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% 0/1 integers rather than Booleans: the LP blackbox takes integer columns.
array[Item] of var 0 .. 1: take;
var 0 .. sum (j in Fits) (profit[j]): total_profit;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The objective is the profit of the packed items.
constraint :: "Total profit"
(total_profit = sum (j in Item) (profit[j] * take[j])) :: lp_include;

% Each dimension's capacity bounds the weight packed.
constraint :: "Capacity"
forall (d in Dim) (
    sum (j in Item) (weight[d, j] * take[j]) <= capacity[d]
) :: lp_include;

% An item heavier than a capacity on its own cannot be packed.
constraint :: "Oversized items"
forall (j in Item diff Fits) (
    take[j] = 0
);

% No packing holds more than max_items items.
constraint :: "Cardinality bound"
if use_cardinality then
    implied_constraint(sum(take) <= max_items)
endif;

% Take a dominating item before the item it dominates.
constraint :: "Dominance"
if use_dominance then
    forall (i, j in Item where dominates(i, j)) (
        symmetry_breaking_constraint(take[j] <= take[i])
    )
endif;

% Reduced-cost fixing with the root LP duals, as one linear constraint.
constraint :: "Root LP cut"
if use_root_cut then
    implied_constraint(
        root_dual_scale * total_profit - sum (j in Item) (root_reduced_cost[j] * take[j]) <= root_cut_rhs,
    )
endif;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Search and objective
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

ann: mkp_search = if search_order = "efficiency" then
    int_search([take[j] | j in by_efficiency], input_order, indomain_max)
elseif search_order = "input" then
    int_search(take, input_order, indomain_max)
else
    int_search(take, dom_w_deg, indomain_max)
endif;

solve :: mkp_search maximize total_profit;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

output ["{\"objective\": \(total_profit), \"take\": \(take)}\n"];
