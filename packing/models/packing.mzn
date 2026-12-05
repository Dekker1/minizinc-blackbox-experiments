% Square packing, shared base model of the packing experiment.
%
% Two problems:
%
% * SmallestSquare: pack the squares into the smallest enclosing square
%   (consecutive squares 1..N, OEIS A005842; minimizing partridge packing).
%   The board is a max_side x max_side square and `side` is the objective.
% * FixedRectangle: pack the squares into a fixed W x H rectangle, the
%   decision problem that optimal rectangle packing solvers (Korf 2003;
%   Simonis and O'Sullivan 2008; Huang and Korf 2013) solve for each
%   candidate enclosing rectangle. `side` is then fixed to max(W, H), and
%   the objective is constant.
%
% Coordinates are 0-based: a square of size s at (x, y) covers
% [x, x + s) x [y, y + s). The wrappers add a search order, and optionally
% blackbox propagators (packing-order-bb.mzn, packing-waste-bb.mzn).
% Derived from the showcase prototype 02-packing-orderings, which follows
% the minimizing partridge model of Lagerkvist and Carlsson (MIT licence).

include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

enum Problem = {SmallestSquare, FixedRectangle};
Problem: problem;

int: n_squares;
set of int: Square = 1 .. n_squares;

% Square sizes, largest first.
array[Square] of int: size;

% The board. For SmallestSquare it is a square whose side is an upper bound
% on the optimum; for FixedRectangle it is the rectangle itself.
int: board_width;
int: board_height;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Validate square count"
assert(n_squares >= 1, "packing: need at least one square");
constraint :: "Validate sizes"
assert(forall (i in Square) (
    size[i] >= 1
), "packing: sizes must be positive");
constraint :: "Validate size order"
assert(
    forall (i in Square where i > 1) (
        size[i - 1] >= size[i]
    ),
    "packing: sizes must be listed largest first",
);
constraint :: "Validate board"
assert(
    size[1] <= min(board_width, board_height),
    "packing: the board must hold the largest square",
);
constraint :: "Validate square board"
assert(
    problem = FixedRectangle \/ board_width = board_height,
    "packing: SmallestSquare needs a square board",
);
constraint :: "Validate 32-bit positions"
assert(
    max(board_width, board_height) <= 4096,
    "packing: positions must stay within 32 bits",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: total_area = sum (i in Square) (size[i] * size[i]);

int: max_side = max(board_width, board_height);

% The smallest side whose square holds the total area.
int: area_side = min({s | s in size[1] .. max_side + 1 where s * s >= total_area});

% The two largest squares overlap in both projections in any square smaller
% than the sum of their sizes.
int: pair_side = if n_squares >= 2 then
    size[1] + size[2]
else
    size[1]
endif;

int: min_side = if problem = SmallestSquare then
    max(area_side, pair_side)
else
    max_side
endif;

constraint :: "Validate lower bound"
assert(
    min_side <= max_side,
    "packing: max_side is below the lower bound \(min_side)",
);

% Whether a perfect packing (no empty cell) is possible: at side area_side
% for SmallestSquare, and only when the rectangle area equals the total
% area for FixedRectangle.
bool: perfect_possible = if problem = SmallestSquare then
    area_side * area_side = total_area /\ pair_side <= area_side
else
    board_width * board_height = total_area
endif;

% The board extents of a perfect packing.
int: perfect_width = if problem = SmallestSquare then
    area_side
else
    board_width
endif;
int: perfect_height = if problem = SmallestSquare then
    area_side
else
    board_height
endif;

% All sizes differ (consecutive squares), so no square is interchangeable
% with another and the board's reflections can be broken on square 1.
bool: distinct_sizes = forall (i in Square where i > 1) (
    size[i] < size[i - 1]
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Lower-left corner of each square.
array[Square] of var int: x :: output = [
    let {
        var 0 .. board_width - size[i]: v;
    } in
    v
  | i in Square
];
array[Square] of var int: y :: output = [
    let {
        var 0 .. board_height - size[i]: v;
    } in
    v
  | i in Square
];

% Side of the enclosing square, the objective (fixed for FixedRectangle).
var min_side .. max_side: side;

% The extents the squares must stay within along each axis.
var int: extent_x = if problem = SmallestSquare then
    side
else
    board_width
endif;
var int: extent_y = if problem = SmallestSquare then
    side
else
    board_height
endif;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Every square lies inside the enclosing square (a no-op for rectangles,
% whose bounds are in the domains).
constraint :: "Squares inside the side"
forall (i in Square) (
    x[i] + size[i] <= extent_x /\ y[i] + size[i] <= extent_y
);

% Squares do not overlap (Gecode: native nooverlap).
constraint :: "No overlap"
diffn(x, y, size, size);

% Every vertical (horizontal) line crosses squares of total size at most
% the extent of the other axis: the cumulative relaxation of diffn along
% each axis (Simonis and O'Sullivan 2008).
%
% "notone" (Simonis and O'Sullivan 2008, Sec. 4.2): with distinct sizes, the
% 1x1 square is left out of the profiles. It still takes part in diffn, and
% fits into any empty cell, which the area bound on side guarantees.
set of int: ProfileSquare = {i | i in Square where not (distinct_sizes /\ size[i] = 1)};

constraint :: "Profile along x"
implied_constraint(
    cumulative([x[i] | i in ProfileSquare], [size[i] | i in ProfileSquare], [size[i] | i in ProfileSquare], extent_y),
);
constraint :: "Profile along y"
implied_constraint(
    cumulative([y[i] | i in ProfileSquare], [size[i] | i in ProfileSquare], [size[i] | i in ProfileSquare], extent_x),
);

% In a perfect packing, the strip between a square of size s and an edge at
% distance d (0 < d < s) has area d * s and can only be filled by squares of
% size at most d. If those squares have less area, the distance is
% impossible. This generalises the edge-placement limits of the partridge
% model (Beldiceanu and Carlsson).
function int: area_up_to(int: d) = sum (i in Square where size[i] <= d) (size[i] * size[i]);

function set of int: forbidden_offsets(int: s) =
    {
        d |
        d in 1 .. s - 1
            where d * s > area_up_to(d),
    };

constraint :: "Edge-placement limits"
implied_constraint(
    if perfect_possible then
        side = min_side -> forall (i in Square, d in forbidden_offsets(size[i])) (
            x[i] != d /\ x[i] != perfect_width - size[i] - d /\ y[i] != d /\ y[i] != perfect_height - size[i] - d
        )
    else
        true
    endif,
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Symmetry breaking
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Squares of equal size are interchangeable: order them by column-major
% cell number. Distinct squares never share a corner, so the order is strict.
constraint :: "Equal squares in column-major order"
symmetry_breaking_constraint(
    forall (i in Square where i > 1 /\ size[i - 1] = size[i]) (
        column_major(i - 1) < column_major(i)
    ),
);

% Reflections of the board: the largest square has its centre in the
% lower-left quadrant and, on a square board, on or above the diagonal
% (x <= y). Every packing has a reflection with this property. Posted only
% when all sizes differ: combining it with the order on equal squares above
% would not be sound in general.
constraint :: "Largest square in the lower-left quadrant"
symmetry_breaking_constraint(
    if distinct_sizes then
        2 * x[1] + size[1] <= extent_x /\ 2 * y[1] + size[1] <= extent_y /\ (problem = FixedRectangle \/ x[1] <= y[1])
    else
        true
    endif,
);

% Empty-strip dominance, the "domain" rule of Simonis and O'Sullivan 2008
% (Sec. 4.1, Table 1; the same table as Korf 2003, Table 1). A square of
% size k at a distance d <= max_forbidden_gap(k) from an edge leaves a k x d
% strip that the squares fitting into it could fill just as well on the
% other side, so the square may be pushed to the edge. Stated for squares
% of distinct sizes (consecutive squares); sizes 2 and 3 use the specific
% values for consecutive squares. Pushing the square to the near edge leaves
% the whole slack (extent - k) on the far side, so the rule is only sound on
% an axis where that slack is itself allowed, i.e. larger than the maximal
% forbidden gap; otherwise (e.g. the 4 x 4 square in a 12 x 5 box) every
% position would be forbidden.
function int: max_forbidden_gap(int: k) =
    if k <= 1 then
        0
    elseif k <= 3 then
        k
    elseif k = 4 then
        2
    elseif k <= 8 then
        3
    elseif k <= 11 then
        4
    elseif k <= 17 then
        5
    elseif k <= 21 then
        6
    elseif k <= 29 then
        7
    elseif k <= 34 then
        8
    elseif k <= 44 then
        9
    else
        10
    endif;

% No gap of 1..g(k) between a square of size k at coordinate c and either
% edge of an axis of length extent, provided the slack extent - k exceeds
% g(k). The condition is decided at compile time when it holds for every
% possible extent (always for a fixed rectangle and for all but tiny
% instances of the square problem).
predicate no_edge_gap(var int: c, int: k, var int: extent) =
    forall (d in 1 .. max_forbidden_gap(k)) (
        c != d /\ c + k + d != extent
    );

predicate gap_rule(var int: c, int: k, var int: extent) =
    if lb(extent) - k > max_forbidden_gap(k) then
        no_edge_gap(c, k, extent)
    elseif ub(extent) - k <= max_forbidden_gap(k) then
        true
    else
        extent - k > max_forbidden_gap(k) -> no_edge_gap(c, k, extent)
    endif;

constraint :: "Empty-strip dominance"
symmetry_breaking_constraint(
    if distinct_sizes then
        forall (i in Square where max_forbidden_gap(size[i]) > 0) (
            gap_rule(x[i], size[i], extent_x) /\ gap_rule(y[i], size[i], extent_y)
        )
    else
        true
    endif,
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Helpers for the wrappers
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Column-major (left-bottom) cell number on the board.
function var int: column_major(Square: i) = x[i] * board_height + y[i];

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

output ["{\"side\": \(side), \"x\": \(x), \"y\": \(y)}"];
