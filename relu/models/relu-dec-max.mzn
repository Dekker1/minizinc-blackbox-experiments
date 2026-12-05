% Neuron-by-neuron decomposition, ReLU as max(0, z): the pre-activation z is
% a variable (domain z_lo .. z_hi), r = max(0, z), and h = floor(r / 2^s).
% The encoding of prototype 07, with preprocessing.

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
        var zl .. zh: z = sum (i in index_set(w)) (w[i] * xs[i]) + b;
    } in
    floor_q([1], [max(0, z)], 0, s, 0, max(0, zh));
