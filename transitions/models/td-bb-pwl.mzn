% Blackbox: one bounds propagator per allowed arc, evaluating the
% piecewise-linear arrival function (the segments of td-pwl.mzn).
%
% blackboxes/tdpwl.cpp receives the arc's segments as arguments and sets, over
% (before, leave[i], reach[j]),
%   lb(reach[j]) := arr(lb leave[i])                          if before = 1
%   ub(leave[i]) := max { t : arr(t) <= ub reach[j] }         if before = 1
%   ub(before)   := 0           if arr(lb leave[i]) > ub reach[j]
% which is bounds consistent for the single relation. The reason blueprint
% comes from reason-exact.mzn or reason-coarse.mzn.

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "td-base.mzn";

array[Node, Node] of int: seg_first;
array[Node, Node] of int: seg_count;
array[int] of int: seg_start;
array[int] of int: seg_p;
array[int] of int: seg_q;
array[int] of int: seg_r;

% The segments of one arc, in the order fzn_init expects: the count, then
% (start, P, Q, R) per segment.
function list of string: arc_args(Node: i, Node: j) =
    [show(seg_count[i, j])] ++ [
        show(v)
      | s in seg_first[i, j] .. seg_first[i, j] + seg_count[i, j] - 1,
        v in [seg_start[s], seg_p[s], seg_q[s], seg_r[s]]
    ];

% The source annotation goes on the blackbox_bounds call itself, so that each
% arc carries its own arguments (the annotation of a bodyless
% minizinc_bounds_propagator predicate cannot refer to the predicate's
% parameters). tdpwl_lib is the library's absolute path, from
% blackbox_libs.mzn, which software/install.sh writes on each machine.
function ann: transition_library(list of string: args) = blackbox_dll(tdpwl_lib, args);

predicate time_dependent_transition(Node: i, Node: j, var bool: directly_before) =
    blackbox_bounds([bool2int(directly_before), leave[i], reach[j]], [], transition_reason()) :: transition_library(
        arc_args(i, j),
    );
