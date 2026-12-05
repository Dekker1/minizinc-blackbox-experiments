% Wasted-space bounds as blackbox constraints. Include this file next to a
% search wrapper and set waste_mode in the including wrapper.
%
% * Area2D (Korf 2003; Huang and Korf 2013): from the placed squares (both
%   coordinates fixed), every empty cell gets a capacity, the shorter of its
%   maximal vertical and horizontal empty runs within the board; only
%   squares up to that size can cover it. For each h, the unplaced squares
%   of size >= h need at least their area in cells of capacity >= h.
% * Strip1D: the same Hall test on columns (rows) as bins, from the squares
%   whose x (y) is fixed, whatever the other coordinate. A column can serve
%   squares of size >= h only within a run of >= h columns with room >= h.
%   It prunes during an x-first search, where Area2D has nothing placed.
% * Both: the two constraints.
%
% Each library raises lb(side) to the smallest side that passes, and fails
% when ub(side) does not. For FixedRectangle, side is fixed, so the test
% only fails or passes.

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";

enum WasteMode = {Area2D, Strip1D, Both};
WasteMode: waste_mode;

function list of string: waste_args(string: mode) =
    [
        mode,
        show(board_width),
        show(board_height),
        join(",", [show(s) | s in size]),
    ];

constraint :: "Wasted space, 2D (blackbox)"
implied_constraint(
    if waste_mode in {Area2D, Both} then
        waste_bounds(x ++ y ++ [side])
    else
        true
    endif,
);

constraint :: "Wasted space, strips (blackbox)"
implied_constraint(
    if waste_mode in {Strip1D, Both} then
        strip_bounds(x ++ y ++ [side])
    else
        true
    endif,
);

% 1-based indices: x[i] = i, y[i] = P + i, side = 2 P + 1. Only lb(side)
% changes, and it depends on every coordinate bound and on both side bounds.
int: waste_side_index = 2 * n_squares + 1;

function list of tuple(int, PropBnd): waste_reason_literals(int: k) =
    if k = waste_side_index then
        [(v, b) | v in 1 .. waste_side_index, b in PropBnd]
    else
        []
    endif;

list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): waste_reason = [
    (k, waste_reason_literals(k), [])
  | k in 1 .. waste_side_index
];

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): waste_bounds_reason(
    list of var int: vs,
) = waste_reason;

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): strip_bounds_reason(
    list of var int: vs,
) = waste_reason;

predicate waste_bounds(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    packing_bb_lib,
    waste_args("waste"),
);

predicate strip_bounds(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    packing_bb_lib,
    waste_args("strip"),
);
