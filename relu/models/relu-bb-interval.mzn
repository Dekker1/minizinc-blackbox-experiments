% Blackbox bounds propagator per step, interval arithmetic (IBP) with the
% static neuron bounds: the forward reasoning of the decomposition in one
% call, without its backward propagation.

include "relu-blackbox.mzn";

function string: bb_method() = "interval";

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): network_reason() =
    output_only_reason();
