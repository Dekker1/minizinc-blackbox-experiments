% Blackbox: one bounds propagator per allowed arc, evaluating the sine
% transition function directly from its seven coefficients (*-sine.dzn).
% Same rules as td-bb-pwl.mzn; blackboxes/tdsine.cpp evaluates
%   tr(t) = ceil(base + amp1 (1 + sin(2 pi (t + shift1) / period1)) / 2
%                     + amp2 (1 + sin(2 pi (t + shift2) / period2)) / 2)
% in the operation order of tdlib.py. The reason blueprint comes from
% reason-exact.mzn or reason-coarse.mzn.

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "td-base.mzn";

array[Node, Node] of int: tr_base;
array[Node, Node] of int: tr_amp1;
array[Node, Node] of int: tr_period1;
array[Node, Node] of int: tr_shift1;
array[Node, Node] of int: tr_amp2;
array[Node, Node] of int: tr_period2;
array[Node, Node] of int: tr_shift2;

function list of string: arc_args(Node: i, Node: j) =
    [
        show(tr_base[i, j]),
        show(tr_amp1[i, j]),
        show(tr_period1[i, j]),
        show(tr_shift1[i, j]),
        show(tr_amp2[i, j]),
        show(tr_period2[i, j]),
        show(tr_shift2[i, j]),
    ];

% tdsine_lib comes from blackbox_libs.mzn, as in td-bb-pwl.mzn.
function ann: transition_library(list of string: args) = blackbox_dll(tdsine_lib, args);

predicate time_dependent_transition(Node: i, Node: j, var bool: directly_before) =
    blackbox_bounds([bool2int(directly_before), leave[i], reach[j]], [], transition_reason()) :: transition_library(
        arc_args(i, j),
    );
