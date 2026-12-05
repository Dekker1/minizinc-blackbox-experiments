% One blackbox value propagator per step (pattern C): the library computes
% the exact next temperature once the step's inputs are fixed. Nothing
% propagates before that, so the step search simulates forward and checks
% the limit. The same per-step network text as the bounds propagators.
% The library path comes from blackbox_libs.mzn, which software/install.sh
% writes on each machine (absolute paths, so not in git).

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "relu.mzn";

function ann: network_library(list of string: args) = blackbox_dll(nn_bb_lib, args);

predicate thermal_step(
    Step: t,
    var int: theta_now,
    var int: level_now,
    var int: fan_now,
    var int: activity_now,
    var int: theta_next,
) =
    blackbox([theta_now, level_now, fan_now, activity_now], [], [theta_next], []) :: network_library(
        ["value", step_network_text(t)],
    );
