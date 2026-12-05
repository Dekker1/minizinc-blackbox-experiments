% Neuron-by-neuron decomposition, ReLU after the division: since
% floor(max(0, z) / 2^s) = max(0, floor(z / 2^s)), the neuron is
% q = floor(z / 2^s) (two linear inequalities on the sum, no z variable) and
% h = max(0, q). Every introduced variable is 2^s times narrower than z.

include "relu-neurons.mzn";

function var int: relu_neuron(
    array[int] of int: w,
    array[int] of var int: xs,
    int: b,
    int: s,
    int: zl,
    int: zh,
) = max(0, floor_q(w, xs, b, s, zl, zh));
