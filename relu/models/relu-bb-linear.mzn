% Blackbox bounds propagator per step, output bounds by linear relaxation
% with back-substitution (DeepPoly / CROWN), intersected with interval
% arithmetic. Inputs are not tightened.

include "relu-blackbox.mzn";

function string: bb_method() = "linear";

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): network_reason() =
    output_only_reason();
