% Shared part of the float models (Gecode only).

include "queue.mzn";

% Segment ratios r_i.
array[Point] of float: ratio = [i: segment_ratio(arrival_rate, service_rate, i) | i in Point];

% Slack on the domain of every float table lookup.
%
% MiniZinc 2.11 writes FlatZinc floats with 16 significant digits
% (libminizinc include/minizinc/values.hh uses digits10 + 1), and a double
% needs 17 to round-trip. A domain bound that MiniZinc derives from a table
% entry, such as lb(r^d * x) for r^d = 71 / 70 and a fixed x, can then be
% printed just above the value that the printed coefficients produce, and
% Gecode's interval propagation removes that solution. On instance q-s012-2
% both float models proved a worse policy optimal this way.
%
% A lookup written table[index] gets the exact table hull as its domain,
% whatever domain is declared. Posting the FlatZinc element predicate
% directly keeps the declared domain, which is widened by this relative
% slack, so every bound derived from it carries the slack. Once the index
% is fixed, the value is the table entry exactly.
float: table_slack = 1.0e-12;

% table[index], with the table's hull widened by table_slack as domain.
function var float: bounded_element(array[int] of float: table, var int: index) =
    let {
        float: delta = table_slack * max(1.0, max([abs(v) | v in table]));
        var min(table) - delta .. max(table) + delta: value;
        constraint :: "Table lookup"
        array_float_element(index, table, value);
    } in
    value;
