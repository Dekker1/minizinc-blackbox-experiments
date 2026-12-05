% Blackbox bounds propagator per step, linear relaxation plus one backward
% pass: with L(x) <= y <= U(x) the linear forms of the output bounds,
% L(x) <= ub(y) and U(x) >= lb(y) tighten the inputs.

include "relu-blackbox.mzn";

function string: bb_method() = "linear-back";

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): network_reason() =
    backward_reason();
