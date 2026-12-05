% The network neuron by neuron, shared by the relu-dec-*.mzn wrappers. They
% differ only in relu_neuron, the encoding of an unstable neuron.
%
% Preprocessing, the same as the blackbox library's (nn_core.hpp,
% Net::eliminate), from the instance's static pre-activation bounds
% z_lo .. z_hi of each step:
%   * a neuron whose activation is constant on the step's input box (dead,
%     z_hi < 2^s, or saturated) is that constant, with no variable;
%   * a stably active neuron (z_lo >= 0) is h = floor(z / 2^s), two linear
%     inequalities, no ReLU;
%   * every other neuron is relu_neuron, with the static bounds as domains.
% Pre-activations are not variables: each linear sum appears directly in the
% inequalities of floor_q. The floor division by 2^s is exact on integers:
% 2^s q <= z <= 2^s q + 2^s - 1. Bounds propagation through these
% constraints is interval arithmetic forwards, plus whatever the linear
% propagators push backwards.

include "relu.mzn";

% q = floor((w . xs + b) / 2^s), given z_lo <= w . xs + b <= z_hi.
function var int: floor_q(
    array[int] of int: w,
    array[int] of var int: xs,
    int: b,
    int: s,
    int: zl,
    int: zh,
) =
    let {
        int: scale = pow(2, s);
        var floor_shift(zl, s) .. floor_shift(zh, s): q;
        constraint :: "Floor division, lower side"
        scale * q <= sum (i in index_set(w)) (w[i] * xs[i]) + b;
        % Written differently from the lower side, so that common
        % subexpression elimination does not introduce the sum as a wide
        % pre-activation variable.
        constraint :: "Floor division, upper side"
        scale * q + sum (i in index_set(w)) (-w[i] * xs[i]) >= b - scale + 1;
    } in
    q;

% h = floor(max(0, w . xs + b) / 2^s), after preprocessing.
function var int: neuron(
    array[int] of int: w,
    array[int] of var int: xs,
    int: b,
    int: s,
    int: zl,
    int: zh,
) =
    if activation(zl, s) = activation(zh, s) then
        activation(zl, s)
    elseif zl >= 0 then
        floor_q(w, xs, b, s, zl, zh)
    else
        relu_neuron(w, xs, b, s, zl, zh)
    endif;

function array[Neuron] of var int: decomposed_from(
    Step: t,
    int: k,
    array[Neuron] of var int: h,
) =
    if k > n_layers then
        h
    else
        decomposed_from(
            t,
            k + 1,
            [
                neuron(
                    [w_hidden[k, j, i] | i in Neuron],
                    h,
                    bias[k, j],
                    shift[k],
                    z_lo[t, k, j],
                    z_hi[t, k, j],
                )
              | j in Neuron
            ],
        )
    endif;

predicate thermal_step(
    Step: t,
    var int: theta_now,
    var int: level_now,
    var int: fan_now,
    var int: activity_now,
    var int: theta_next,
) =
    let {
        array[int] of var int: x = [theta_now, level_now, fan_now, activity_now];
        array[Neuron] of var int: h1 = [
            neuron(
                [w_input[j, i] | i in Input where i != Ambient],
                x,
                step_bias(t, 1, j),
                shift[1],
                z_lo[t, 1, j],
                z_hi[t, 1, j],
            )
          | j in Neuron
        ];
        array[Neuron] of var int: hl = decomposed_from(t, 2, h1);
        int: scale = pow(2, s_out);
    } in
    % theta_next - theta_now = floor((w_out . hl + b_out) / 2^s_out)
    scale * (theta_next - theta_now) <= sum (j in Neuron) (w_out[j] * hl[j]) + b_out /\
    scale * theta_next - scale * theta_now + sum (j in Neuron) (-w_out[j] * hl[j]) >= b_out - scale + 1;
