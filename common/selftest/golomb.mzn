% Golomb ruler: m marks at distinct integer positions, all pairwise distances
% distinct, shortest ruler. The harness self-test runs it; small m solve in a
% blink, and m = 11 does not finish within the self-test's limit.
include "globals.mzn";

% Data

int: m;

% Validation

constraint :: "At least two marks"
assert(m >= 2, "a ruler needs at least two marks, m = \(m)");

% Derived data

% No optimal ruler is longer than m*m, which is a safe upper bound.
int: max_length = m * m;
set of int: Mark = 1 .. m;

% Decision variables

array[Mark] of var 0 .. max_length: mark;

% The distance between every ordered pair of marks.
array[int] of var 1 .. max_length: distance = [mark[j] - mark[i] | i, j in Mark where i < j];

% Constraints

% The first mark is the origin, and the marks are in order.
constraint :: "Ruler starts at zero"
mark[1] = 0;
constraint :: "Marks in order"
strictly_increasing(mark);

% A Golomb ruler measures every distance at most once.
constraint :: "Distances distinct"
all_different(distance) :: domain_propagation;

% A ruler and its mirror image are both optimal; keep the one whose first gap
% is shorter than its last.
constraint :: "Mirror symmetry"
symmetry_breaking_constraint(mark[2] - mark[1] < mark[m] - mark[m - 1]);

% Objective

solve :: int_search(mark, input_order, indomain_min) minimize mark[m];

output ["mark = \(mark);\n"];
