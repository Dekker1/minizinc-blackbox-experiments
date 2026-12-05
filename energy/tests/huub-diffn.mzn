% Minimal reproduction of the Huub 100.1.0 diffn bug behind an invalid
% rand-n24-s2 run in the showcase study (README, "A Huub bug").
%
% Six rectangles of total area 11 go into a 2 x 5 strip, which has area 10,
% so the instance is infeasible. Huub 100.1.0 reports a solution in which
% rectangles 5 and 6 overlap; Gecode and Huub with upstream's commit 18dd4f4
% ("fix: target and source optimization in no_overlap for non-fixed sizes"),
% which software/huub carries, report UNSATISFIABLE. The bug needs variable
% sizes: with the sizes fixed, Huub 100.1.0 also reports UNSATISFIABLE.
% test_energy.py checks that the installed Huub reports UNSATISFIABLE.
%
%     minizinc --solver solutions.huub.blackbox-poc energy/tests/huub-diffn.mzn
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

set of int: Rect = 1 .. 6;
array[Rect] of int: area = [1, 1, 1, 1, 3, 4];
int: strip_width = 2;
int: strip_height = 5;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

array[Rect] of var 0 .. strip_width - 1: x;
array[Rect] of var 0 .. strip_height - 1: y;
array[Rect] of var 1 .. strip_width: width;
array[Rect] of var 1 .. strip_height: height;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Each rectangle has its area and lies inside the strip.
constraint :: "Area and strip"
forall (i in Rect) (
    width[i] * height[i] = area[i] /\
    x[i] + width[i] <= strip_width /\
    y[i] + height[i] <= strip_height
);

% Rectangles do not overlap.
constraint :: "No overlap"
diffn(x, y, width, height);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Search
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The search of the energy experiment's packing models (search-positions.mzn).
solve :: seq_search([
    int_search(y, smallest, indomain_min),
    int_search(x, smallest, indomain_min),
    int_search(width, input_order, indomain_min),
]) satisfy;

output [
    "x = \(x);\ny = \(y);\nwidth = \(width);\nheight = \(height);\n",
];
