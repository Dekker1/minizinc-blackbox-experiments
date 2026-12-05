% Pure baseline from the minimizing partridge post: left-bottom search on a
% column-major position with an implied disjunctive over vertical strips. A
% square of size s at position p covers the s column segments
% p + dx * board_height of length s, so the disjunctive prunes occupied
% cells from position directly.
include "packing.mzn";

array[Square] of var int: position = [column_major(i) | i in Square];

constraint :: "Column segments do not overlap"
implied_constraint(
    disjunctive(
        [position[i] + dx * board_height | i in Square, dx in 0 .. size[i] - 1],
        [size[i] | i in Square, dx in 0 .. size[i] - 1],
    ),
);

% The model's search; search-*.mzn turns it into a solve item.
array[int] of ann: model_search = [int_search(position, input_order, indomain_min)];
