% Neuron-by-neuron decomposition, big-M ReLU with a phase boolean (the MIP
% formulation, Fischetti and Jo 2018; Tjeng et al. 2019), on
% q = floor(z / 2^s) with the static bounds as M:
%   h >= q, h >= 0, h <= q - lb(q) (1 - a), h <= ub(q) a.
% The phase is not branched on.

include "relu-neurons.mzn";

function var int: relu_neuron(
    array[int] of int: w,
    array[int] of var int: xs,
    int: b,
    int: s,
    int: zl,
    int: zh,
) =
    let {
        var int: q = floor_q(w, xs, b, s, zl, zh);
        int: q_lo = floor_shift(zl, s);
        int: q_hi = floor_shift(zh, s);
        var bool: active;
        var 0 .. max(0, q_hi): h;
        constraint :: "ReLU above its input"
        h >= q;
        constraint :: "ReLU equals q when active"
        h <= q - q_lo * (1 - bool2int(active));
        constraint :: "ReLU is zero when inactive"
        h <= q_hi * bool2int(active);
    } in
    h;
