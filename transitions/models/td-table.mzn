% Baseline: the arrival function tabulated as data.
%
% arrival_table (*-table.dzn) holds arr_ij(t) for every allowed arc (i, j)
% and every departure time t of i; table_offset[i, j] is the position before
% the block of arc (i, j). The table grows with the number of arcs times the
% window length, which grows with the time resolution.

include "td-base.mzn";

array[int] of int: arrival_table;
array[Node, Node] of int: table_offset;

constraint :: "Table holds every block"
assert(
    forall (i, j in Node where arc_ok[i, j]) (
        table_offset[i, j] >= 0 /\ table_offset[i, j] + depart_hi(i) - depart_lo(i) + 1 <= length(arrival_table)
    ),
    "table_offset must point at complete blocks",
);

% The arrival function of arc (i, j), indexed by the departure time of i.
function array[int] of int: arrival(Node: i, Node: j) =
    array1d(
        depart_lo(i) .. depart_hi(i),
        [arrival_table[table_offset[i, j] + k] | k in 1 .. depart_hi(i) - depart_lo(i) + 1],
    );

% The domain of leave[i] equals the index set, so the element is total and
% posted unconditionally; only the inequality is reified.
predicate time_dependent_transition(Node: i, Node: j, var bool: directly_before) =
    directly_before -> reach[j] >= arrival(i, j)[leave[i]];
