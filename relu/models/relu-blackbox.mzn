% The network as one blackbox bounds propagator per control step, shared
% part. The wrappers relu-bb-{interval,linear,linear-back}.mzn define
% bb_method (the library method) and network_reason (the blueprint).
%
% The propagator sees the bounds of [theta_next, theta, level, fan, activity]
% and returns tightened bounds (blackboxes/nn_core.hpp). Each step passes its
% own network text: ambient folded into the layer-1 bias, and the step's
% static neuron bounds, from which the library removes constant neurons
% exactly as relu-neurons.mzn does. The output comes first: Chuffed builds
% each explanation from the current bounds of the blueprint variables while
% it applies the changes in index order, so a bound may only be computed from
% bounds of variables at lower indices that are already updated, or from the
% given bounds of the others.
%
% blackbox_bounds is called directly, because the annotation of a bodyless
% minizinc_bounds_propagator predicate cannot refer to the predicate's
% parameters (here the step), and the library path is resolved as the
% compiler would.
%
% The library path comes from blackbox_libs.mzn, which software/install.sh
% writes on each machine (absolute paths, so not in git).

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "relu.mzn";

function ann: network_library(list of string: args) = blackbox_dll(nn_bb_lib, args);

% Positions in the propagator's variable list.
int: output_index = 1;
set of int: InputIndex = 2 .. 5; % theta, level, fan, activity

predicate thermal_step(
    Step: t,
    var int: theta_now,
    var int: level_now,
    var int: fan_now,
    var int: activity_now,
    var int: theta_next,
) =
    blackbox_bounds(
        [theta_next, theta_now, level_now, fan_now, activity_now],
        [],
        network_reason(),
    ) :: network_library([bb_method(), step_network_text(t)]);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Reason blueprints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% * The output bounds depend on both bounds of every input. A ReLU network
%   is not monotone, so no bound can be left out.
% * With the backward pass, a new input bound depends on both output bounds
%   and on both bounds of every input, its own included.
% The blueprints are functions, not parameters: in MiniZinc 2.11.0 a
% parameter of this type takes the index set of each inner list from the
% first element, and tuple literals containing lists crash the compiler
% (libminizinc #1122).

function list of tuple(int, PropBnd): all_input_bounds() = [(i, bound) | i in InputIndex, bound in PropBnd];

function list of tuple(int, PropBnd): output_only_literals(int: k) =
    if k = output_index then
        all_input_bounds()
    else
        []
    endif;

function list of tuple(int, PropBnd): backward_literals(int: k) =
    if k = output_index then
        all_input_bounds()
    else
        [(output_index, bound) | bound in PropBnd] ++ all_input_bounds()
    endif;

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): output_only_reason() =
    [(k, output_only_literals(k), output_only_literals(k)) | k in 1 .. 5];

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): backward_reason() =
    [(k, backward_literals(k), backward_literals(k)) | k in 1 .. 5];
