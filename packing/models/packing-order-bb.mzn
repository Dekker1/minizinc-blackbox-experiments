% Blackbox order propagator over a 1D position per square, shared part.
%
% A wrapper sets order_mode to ColumnMajor or Chebyshev and includes this
% file. Each square gets a position, the cell number of its lower-left
% corner in that order. One blackbox constraint (blackboxes/packing_bb.cpp)
% channels position to (x, y) and raises the lower bound of each unplaced
% square's position to the next cell, in the order, where the square fits
% next to the placed squares (and lowers the upper bound likewise). Search
% assigns positions largest square first, smallest value first: a
% bottom-left (or corner-out) greedy with backtracking.

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "packing.mzn";

% The cell order of the position variables.
enum OrderMode = {ColumnMajor, Chebyshev};
OrderMode: order_mode;

% The mode name the library expects.
function string: library_mode(OrderMode: m) = [ColumnMajor: "colmajor", Chebyshev: "chebyshev"][m];

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Positions
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_positions = if order_mode = Chebyshev then
    max_side * max_side
else
    board_width * board_height
endif;

set of int: Position = 0 .. n_positions - 1;

array[Square] of var Position: position;

% Column-major numbering is linear, so it is also stated exactly.
constraint :: "Column-major position"
implied_constraint(
    if order_mode = ColumnMajor then
        forall (i in Square) (
            position[i] = column_major(i)
        )
    else
        true
    endif,
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Blackbox constraint
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The library gets the mode, the board and the sizes. A function, not a
% parameter: MiniZinc 2.11.0 copies the unevaluated definition of a
% parameter named in a blackbox annotation into the FlatZinc (#1123).
function list of string: order_args() =
    [
        library_mode(order_mode),
        show(board_width),
        show(board_height),
        join(",", [show(s) | s in size]),
    ];

% The variables, in the library's layout.
array[int] of var int: order_vars = position ++ x ++ y ++ [side];

% The channel is part of the blackbox, so it defines position; the next
% free position rule is implied.
constraint :: "Position order (blackbox)"
order_bounds(order_vars);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Reason blueprint
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% 1-based indices: position[i] = i, x[i] = P + i, y[i] = 2 P + i,
% side = 3 P + 1.
%
% * A position bound depends on which squares are placed and where (both
%   bounds of every position and coordinate), on its own coordinate box,
%   and on ub(side). This is the dense reason of pattern A.
% * A coordinate bound comes from the channel and depends only on the
%   square's position bounds.
% * side is never changed.
int: order_side_index = 3 * n_squares + 1;

function list of tuple(int, PropBnd): order_reason_literals(int: k) =
    if k <= n_squares then
        [(v, b) | v in 1 .. 3 * n_squares, b in PropBnd] ++ [(order_side_index, PR_UB)]
    elseif k < order_side_index then
        [((k - 1) mod n_squares + 1, b) | b in PropBnd]
    else
        []
    endif;

% One comprehension over the variable indices; a separate tuple literal for
% the side entry crashes MiniZinc 2.11.0 (#1122).
list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): order_reason = [
    (k, order_reason_literals(k), order_reason_literals(k))
  | k in 1 .. order_side_index
];

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): order_bounds_reason(
    list of var int: vs,
) = order_reason;

predicate order_bounds(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    packing_bb_lib,
    order_args(),
);

% The model's search; search-*.mzn turns it into a solve item.
array[int] of ann: model_search = [int_search(position, input_order, indomain_min)];
