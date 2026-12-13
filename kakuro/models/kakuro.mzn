% kakuro.mzn
% Ralph Becket <rafe@csse.unimelb.edu.au>
% Tue Dec  4 16:34:41 EST 2007
%
% Model for kakuro puzzles. A kakuro is a kind of crossword where each "word"
% is a permutation of a subset of {1, 2, 3, ..., 9} summing to a given value.
%
% With bb_enable=true, each word also gets the Kakuro bounds propagator
% (../blackboxes/kakuro_lb.mzn), which the paper's Kakuro case study describes.

include "all_different.mzn";
include "experimental/blackbox.mzn";
include "blackbox_libs.mzn";

opt bool: bb_enable;
bool: bb_enable_ = bb_enable default false;

% 0 indicates "blacked out" and it cannot be used, 1 means that is must be used.
array [int, int] of 0..1: grid_data;
set of int: Row = index_set_1of2(grid_data);
set of int: Col = index_set_2of2(grid_data);

% The puzzle grid, absent indicates blacked out.
array [Row, Col] of var opt 1..9: grid;
type Clue = record(int: row, int: col, int: len, int: sum);
% Horizontal clue cells (which are blacked out), with target word length and sum.
list of Clue: h_clue;
% Vertical clue cells (which are blacked out), with target word length and sum.
list of Clue: v_clue;

% We use a separate grid_data parameter so that we can write out the value
% for grid as MiniZinc data in the solution. We cannot feed that solution
% back into the original model if the data files refer to grid directly.
constraint forall (r in Row, c in Col) (
	grid_data[r, c] = 0 <-> absent(grid[r, c])
);

% Each word must be composed of distinct digits and sum to its target value.
predicate kakuro(list of var int: x, int: s) =
	all_different(x) /\ sum(x) = s /\ if bb_enable_ then kakuro_prop(x, s) endif;

% The bounds propagator. The lower bound of x_i depends on the upper bounds of
% the other variables, and its upper bound on their lower bounds. s is a
% constant, so its bounds never change and need no reason.
predicate kakuro_prop(list of var int: x, int: s) =
	let {
		int: n = length(x);
	} in blackbox_bounds(
		x ++ [s],
		[],
		[
			(i, [(j, PR_UB) | j in 1..n where j != i], [(j, PR_LB) | j in 1..n where j != i])
		| i in 1..n
		] ++ [(n + 1, [], [])],
	) ::blackbox_dll(kakuro_bb_lib);

constraint forall (clue in h_clue) (
	let {
		constraint forall (j in 1..clue.len) (
			assert(grid_data[clue.row, clue.col + j] = 1, "horizontal clue \(clue) uses a blacked-out cell")
		);
		any: word = deopt([grid[clue.row, clue.col + j] | j in 1..clue.len]);
	} in kakuro(word, clue.sum)
);

constraint forall (clue in v_clue) (
	let {
		constraint forall (j in 1..clue.len) (
			assert(grid_data[clue.row + j, clue.col] = 1, "vertical clue \(clue) uses a blacked-out cell")
		);
		any: word = deopt([grid[clue.row + j, clue.col] | j in 1..clue.len]);
	} in kakuro(word, clue.sum)
);
