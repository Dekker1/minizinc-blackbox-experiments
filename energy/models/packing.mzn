% Free rectangle packing into a strip, shared part.
%
% Every rectangle has a fixed area, but its width and height are free as long
% as their product is that area (Yang, Schutt and Stuckey 2019, "free
% rectangle packing"). All rectangles go into a strip of fixed width without
% overlapping, and the strip height is minimised.
%
% This file holds the data, the variables and the constraints that every
% variant shares: corners, diffn, the area lower bound on the objective and
% symmetry breaking. It does not link the shape to the area and posts no
% cumulative relaxation; the files included by each wrapper (pack-*.mzn) do.
% The solve item is in search-*.mzn, given on the command line.
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_rects;
set of int: Rect = 1 .. n_rects;
array[Rect] of int: area;
int: strip_width;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Rectangles given"
assert(n_rects >= 1, "n_rects must be positive");
constraint :: "Strip width positive"
assert(strip_width >= 1, "strip_width must be positive");
constraint :: "Areas in range"
assert(
    forall (i in Rect) (
        area[i] >= 1 /\ area[i] <= 10000
    ),
    "each area must be in 1..10000",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The widths rectangle i can take: divisors of its area that fit the strip.
% Width 1 always fits, so the set is never empty.
function set of int: shape_widths(Rect: i) =
    {
        w |
        w in 1 .. min(area[i], strip_width)
            where area[i] mod w = 0,
    };

% The lowest height rectangle i can take.
function int: min_height(Rect: i) = area[i] div max(shape_widths(i));

% Stacking every rectangle at its lowest height is always feasible.
int: max_strip_height = sum (i in Rect) (min_height(i));

% No packing is lower than the tallest rectangle or the area bound.
int: min_strip_height = max(
    max (i in Rect) (min_height(i)),
    (sum (i in Rect) (area[i]) + strip_width - 1) div strip_width,
);

% The shape options, one per divisor pair that fits the strip, listed by
% rectangle and then by width.
array[int] of tuple(Rect, int, int): shape_options = [
    (i, w, area[i] div w)
  | i in Rect,
    w in shape_widths(i)
];
set of int: ShapeOption = index_set(shape_options);

% Areas that only one rectangle has.
set of int: UniqueArea = {
    area[i] |
    i in Rect
        where sum (j in Rect) (bool2int(area[j] = area[i])) = 1,
};

% The rectangle with the largest unique area, or 0 if there is none. Its
% corner is restricted by the reflection symmetry below.
int: reflected_rect = if card(UniqueArea) = 0 then
    0
else
    min([i | i in Rect where area[i] = max(UniqueArea)])
endif;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Lower-left corner, shape, and upper-right corner of each rectangle. The
% shape domains are plain ranges: removing the non-divisors is the job of the
% area link.
array[Rect] of var 0 .. strip_width - 1: x;
array[Rect] of var 0 .. max_strip_height - 1: y;
array[Rect] of var 1 .. strip_width: width;
array[Rect] of var 1 .. max_strip_height: height;
array[Rect] of var 1 .. strip_width: right;
array[Rect] of var 1 .. max_strip_height: top;

% The area bound is the lower bound of the objective's domain.
var min_strip_height .. max_strip_height: strip_height;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Neither side of a rectangle can exceed its area.
constraint :: "Sides bounded by area"
forall (i in Rect) (
    width[i] <= area[i] /\ height[i] <= area[i]
);

% The far corner of each rectangle, inside the strip.
constraint :: "Corners"
forall (i in Rect) (
    right[i] = x[i] + width[i] /\ top[i] = y[i] + height[i] /\ top[i] <= strip_height
);

% Rectangles do not overlap.
constraint :: "No overlap"
diffn(x, y, width, height);

% Rectangles of equal area are interchangeable: order their corners.
constraint :: "Equal areas ordered"
symmetry_breaking_constraint(
    forall (i, j in Rect where i < j /\ area[i] = area[j] /\ not exists (k in i + 1 .. j - 1) (area[k] = area[i]))
    (
        lex_lesseq([y[i], x[i]], [y[j], x[j]])
    ),
);

% Mirroring a packing left-right or top-bottom gives a packing of the same
% height. The rectangle with the largest unique area has its centre in the
% lower-left quarter. Its area is unique, so the ordering of equal areas
% above never moves it, and the two symmetry breakings are compatible.
constraint :: "Reflections"
symmetry_breaking_constraint(
    if reflected_rect > 0 then
        2 * x[reflected_rect] + width[reflected_rect] <= strip_width /\
        2 * y[reflected_rect] + height[reflected_rect] <= strip_height
    endif,
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

output [
    "{\"strip_height\": \(strip_height), \"x\": \(x), \"y\": \(y), \"width\": \(width), \"height\": \(height)}\n",
];
