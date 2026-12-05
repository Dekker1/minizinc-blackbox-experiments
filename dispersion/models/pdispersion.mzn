% p-dispersion with distance constraints (pDD), shared base model.
%
% Select n_selected distinct candidate sites so that the smallest distance
% between two selected sites is as large as possible. Each pair of selected
% positions (i, j) must also be at least requirement[i, j] apart.
%
% Positions are labelled: requirement[i, j] belongs to positions i and j, not
% to the sites they choose. This is the p-dispersion problem with distance
% constraints of Ploskas, Stergiou, and Tsouros (CP 2023), in the indexed form
% of Lagerkvist (ModRef 2026).
%
% This file holds the data, validation, decision variables, search, and
% objective. It deliberately says nothing about how min_distance is linked to
% the selected sites. Each pdisp-*.mzn wrapper includes this file and adds one
% formulation of that link.

include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_sites;
int: n_selected;

set of int: Site = 1 .. n_sites;
set of int: Position = 1 .. n_selected;

% Symmetric site distances with a zero diagonal.
array[Site, Site] of int: distance;

% Inclusive lower bounds on the distance between two selected positions.
% The published instance files store strict bounds; instances/published.py
% adds one.
array[Position, Position] of int: requirement;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Reject malformed instances before any formulation relies on them.

constraint :: "Enough positions"
assert(
    n_selected >= 2,
    "n_selected must be at least 2, got \(n_selected)",
);
constraint :: "Enough sites"
assert(
    n_selected <= n_sites,
    "cannot select \(n_selected) distinct sites out of \(n_sites)",
);

constraint :: "Nonnegative distances"
assert(
    forall (a, b in Site) (
        distance[a, b] >= 0
    ),
    "distances must be nonnegative",
);
constraint :: "Zero distance diagonal"
assert(
    forall (a in Site) (
        distance[a, a] = 0
    ),
    "the distance matrix must have a zero diagonal",
);
constraint :: "Symmetric distances"
assert(
    forall (a, b in Site where a < b) (
        distance[a, b] = distance[b, a]
    ),
    "the distance matrix must be symmetric",
);

constraint :: "Nonnegative requirements"
assert(
    forall (i, j in Position) (
        requirement[i, j] >= 0
    ),
    "requirements must be nonnegative",
);
constraint :: "Zero requirement diagonal"
assert(
    forall (i in Position) (
        requirement[i, i] = 0
    ),
    "the requirement matrix must have a zero diagonal",
);
constraint :: "Symmetric requirements"
assert(
    forall (i, j in Position where i < j) (
        requirement[i, j] = requirement[j, i]
    ),
    "the requirement matrix must be symmetric",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Each unordered pair of distinct positions once, as pair_first < pair_second.
set of int: Pair = 1 .. (n_selected * (n_selected - 1)) div 2;
array[Pair] of Position: pair_first = [i | i, j in Position where i < j];
array[Pair] of Position: pair_second = [j | i, j in Position where i < j];

int: max_distance = max(distance);

% Every solution meets every requirement, so the smallest requirement is a
% valid lower bound on the objective.
int: min_requirement = min([requirement[i, j] | i, j in Position where i < j]);

% The same requirement for every pair makes positions interchangeable.
bool: homogeneous_requirements = forall (i, j in Position where i < j) (
    requirement[i, j] = min_requirement
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The site chosen for each selected position.
array[Position] of var Site: site;

% The smallest distance between two selected sites. The formulation in the
% including wrapper links it to site.
var min_requirement .. max_distance: min_distance;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints shared by all formulations
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% A facility occupies one site. With positive requirements this already
% follows from the zero diagonal, but zero requirements are permitted.
constraint :: "Selected sites are distinct"
all_different(site);

% With homogeneous requirements any permutation of a solution is a solution,
% so the positions can be ordered. Heterogeneous requirements label the
% positions and must not be ordered (as in the ModRef 2026 executable).
constraint :: "Order interchangeable positions"
symmetry_breaking_constraint(
    if homogeneous_requirements then
        strictly_increasing(site)
    else
        true
    endif,
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Search and objective
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Close to the ModRef "paper-afc" search: in Gecode, dom_w_deg selects the
% variable with the largest accumulated failure count divided by domain size,
% and the smallest site comes first. The objective is branched last, from
% its largest value, so that a solution reports its actual minimum distance
% even in formulations that only bound min_distance from above.
solve :: seq_search([
    int_search(site, dom_w_deg, indomain_min),
    int_search([min_distance], input_order, indomain_max),
]) maximize min_distance;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% One JSON object per solution. Sites are 1-based, as in the model.
output ["{\"objective\": \(min_distance), \"sites\": \(site)}\n"];
